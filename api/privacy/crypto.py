"""DATA-2, DATA-3, DATA-4 and DATA-9 on the `cryptography` package only (owner's order: no other crypto library).

Stored value:  v1.<key id>.<nonce b64url>.<ciphertext b64url>   (AES-256-GCM, a fresh random 96-bit nonce per value; the associated data binds
the field name and the key id, so a value moved to another field or relabelled to another key fails).
Envelope: every key version has its own random 256-bit data key, kept in the key store only WRAPPED by the master key (AES-256-GCM, the key id
as associated data). The blind-index key is a separate random key, wrapped the same way, and never rotates with the data keys.
The master key is never in the key store, the database or git: it comes from a file or an environment variable named in config.py.
The backup of the master key is passphrase-encrypted (scrypt, then AES-256-GCM) for offline storage off the laptop."""
from __future__ import annotations

import base64
import unicodedata
import hashlib
import hmac
import contextlib
import json
import os
import time
import uuid
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from api.privacy.register import PERSONAL_FIELDS

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2 ** 17, 8, 1                  # OWASP scrypt minimum (128 MiB)
MAX_SCRYPT_N, MAX_SCRYPT_P = 2 ** 18, 1                         # what restore accepts from a backup file (a hostile file cannot exhaust memory)
MIN_PASSPHRASE = 12
LOCK_TIMEOUT = 10.0                                              # seconds a key-store change waits for another process's lock
LOCK_STALE = 60.0                                               # a lock file older than this is a crashed process's and is broken
# The steps docs/security/KEY_RECOVERY.md must name (a test checks each appears there).
RECOVERY_STEPS = ("python -m api.privacy init", "python -m api.privacy backup", "python -m api.privacy restore", "python -m api.privacy status",
                  "python -m api.privacy verify", "python -m api.privacy rotate", "python -m api.privacy retire")


class DecryptionError(Exception):
    """The value is tampered, belongs to another field, uses an unknown or retired key, or is not a stored value."""


class UnregisteredField(Exception):
    """Only the registered personal fields can be encrypted."""


class KeyInUse(Exception):
    """A key cannot be retired while a value uses it, or while it is the active key."""


class KeyCustodyError(Exception):
    """The master key is missing, malformed, wrong or somewhere it must not be."""


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode("ascii").rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def generate_master_key() -> bytes:
    return os.urandom(32)


def normalise_email(email: str) -> str:
    """NFC-normalise, trim and lowercase the whole address (DATA-4), so two spellings of one character give one blind index."""
    return unicodedata.normalize("NFC", email).strip().lower()


# ------------------------------------------------------------------------------------------------------------------ master-key custody
def _inside_repo(path: Path) -> bool:
    """True when the path is inside this repository or inside ANY git checkout (a parent with a `.git` file or folder, a worktree's included)."""
    p = Path(path).resolve()
    try:
        p.relative_to(REPO_ROOT)
        return True
    except ValueError:
        pass
    return any((q / ".git").exists() for q in (p, *p.parents))


def write_master_key_file(path, key: bytes) -> None:
    """Writes the master key (base64 text) for a fresh store. Refuses a path inside the repository and never overwrites a file."""
    path = Path(path)
    if _inside_repo(path):
        raise KeyCustodyError(f"{path} is inside the repository; the master key must live outside git")
    if len(key) != 32:
        raise KeyCustodyError("the master key must be 32 bytes")
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(path, "xb") as fh:
            fh.write(base64.b64encode(key) + b"\n")
    except FileExistsError as exc:
        raise KeyCustodyError(f"{path} already exists; it is never overwritten") from exc
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def load_master_key(*, file=None, env: str | None = None, environ=None) -> bytes:
    """The master key from the file (config.MASTER_KEY_FILE) or else from the environment variable named in config (MASTER_KEY_ENV)."""
    environ = os.environ if environ is None else environ
    if file:
        path = Path(file)
        if _inside_repo(path):
            raise KeyCustodyError(f"{path} is inside the repository; the master key must live outside git")
        if not path.is_file():
            raise KeyCustodyError(f"the master key file {path} does not exist")
        raw = path.read_text(encoding="utf-8").strip()
    elif env and environ.get(env):
        raw = environ[env].strip()
    else:
        raise KeyCustodyError("no master key: set the key file or the environment variable named in config.py")
    try:
        key = base64.b64decode(raw, validate=True)
    except ValueError as exc:
        raise KeyCustodyError("the master key is not valid base64") from exc
    if len(key) != 32:
        raise KeyCustodyError(f"the master key must be 32 bytes, found {len(key)}")
    return key


def backup_master_key(key: bytes, passphrase: str, *, scrypt_n: int = SCRYPT_N) -> bytes:
    """A passphrase-encrypted copy of the master key for offline storage off the laptop and apart from any database backup."""
    if len(passphrase) < MIN_PASSPHRASE:
        raise KeyCustodyError(f"the backup passphrase must be at least {MIN_PASSPHRASE} characters")
    passphrase = unicodedata.normalize("NFC", passphrase)
    salt, nonce = os.urandom(16), os.urandom(12)
    kek = Scrypt(salt=salt, length=32, n=scrypt_n, r=SCRYPT_R, p=SCRYPT_P).derive(passphrase.encode("utf-8"))
    ct = AESGCM(kek).encrypt(nonce, key, b"lynx-master-key-backup-v1")
    return json.dumps(dict(v=1, kdf="scrypt", n=scrypt_n, r=SCRYPT_R, p=SCRYPT_P, salt=_b64(salt), cipher="AES-256-GCM", nonce=_b64(nonce),
                           ct=_b64(ct)), sort_keys=True).encode("utf-8")


def _whole(x) -> int:
    """A JSON number that is a whole, finite int; anything else (inf, nan, a float with a fraction, a string, a bool) is refused."""
    if isinstance(x, bool) or not isinstance(x, (int, float)) or (isinstance(x, float) and (x != x or x in (float("inf"), float("-inf")) or x != int(x))):
        raise ValueError("not a whole finite number")
    return int(x)


def restore_master_key(blob: bytes, passphrase: str) -> bytes:
    try:
        d = json.loads(blob)
        n, r, p = (_whole(d["n"]), _whole(d["r"]), _whole(d["p"]))
    except (ValueError, KeyError, TypeError, OverflowError) as exc:
        raise KeyCustodyError("the backup cannot be opened: wrong passphrase or a damaged file") from exc
    if not (SCRYPT_N <= n <= MAX_SCRYPT_N and r == SCRYPT_R and p == MAX_SCRYPT_P):         # before any derivation
        raise KeyCustodyError(f"the backup's scrypt cost (n={n}, r={r}, p={p}) is outside the accepted range; refusing to derive")
    try:
        kek = Scrypt(salt=_unb64(d["salt"]), length=32, n=n, r=r, p=p).derive(unicodedata.normalize("NFC", passphrase).encode("utf-8"))
        key = AESGCM(kek).decrypt(_unb64(d["nonce"]), _unb64(d["ct"]), b"lynx-master-key-backup-v1")
    except (InvalidTag, ValueError, KeyError, TypeError) as exc:
        raise KeyCustodyError("the backup cannot be opened: wrong passphrase or a damaged file") from exc
    if len(key) != 32:
        raise KeyCustodyError("the backup does not hold a 32-byte key")
    return key


# ------------------------------------------------------------------------------------------------------------------ the vault
def _digest(raw: bytes):
    return (len(raw), hashlib.blake2b(raw, digest_size=16).digest())


def _stamp(path: Path):
    """(size, content digest) of the key-store file: what a handle compares to see that another process changed the store. NOT the modification time:
    on Windows two replacements within one clock tick (about 15 ms) carry the same mtime_ns, and a rotate then a retire can give the same size, so a
    stale handle would go on encrypting under a retired key. The file is a few KB; reading it is cheap."""
    try:
        return _digest(Path(path).read_bytes())
    except OSError:
        return None


def _read_doc_stamped(path: Path):
    """(the key store document, its stamp), both from ONE read. A reader can meet the atomic replace of a writer (Windows refuses the read for a
    moment), so a refused read is retried."""
    last = None
    for _ in range(100):
        try:
            raw = Path(path).read_bytes()
            return json.loads(raw.decode("utf-8")), _digest(raw)
        except FileNotFoundError:
            raise
        except (OSError, ValueError) as exc:
            last = exc
            time.sleep(0.01)
    raise KeyCustodyError("the key store cannot be read") from last


def _read_doc(path: Path) -> dict:
    return _read_doc_stamped(path)[0]


class Vault:
    """Key versions, the blind-index key and the encrypt / decrypt of registered fields. The key store file holds only wrapped keys."""

    def __init__(self, path: Path, master_key: bytes, doc: dict):
        if len(master_key) != 32:
            raise KeyCustodyError("the master key must be 32 bytes")
        self.path = Path(path)
        self.master_key = master_key
        self._load(doc)

    def _load(self, doc: dict) -> None:
        """Replaces the in-memory keys with those of `doc` (used at open and again under the lock before every change)."""
        self._doc = doc
        try:
            self._data_keys = {kid: self._unwrap(kid, w) for kid, w in doc["keys"].items()}
            self._index_key = self._unwrap("index", doc["index"])
            self._user_keys = {u: self._unwrap(f"user:{u}", w) for u, w in doc.get("users", {}).items()}      # R23-1b: optional, absent in older stores
        except InvalidTag as exc:
            raise KeyCustodyError("the master key does not open this key store") from exc
        self.active_key_id = doc["active"]
        if self.active_key_id not in self._data_keys:
            raise KeyCustodyError(f"the key store's active key {self.active_key_id} is not among its keys")
        self._highest = int(doc.get("highest", max(int(k[1:]) for k in self._data_keys)))      # key ids are never reused, even after a retire
        self._wrapped = {**doc["keys"], "index": doc["index"], **{f"user:{u}": w for u, w in doc.get("users", {}).items()}}   # unchanged keys are not re-wrapped

    # ---- construction
    @classmethod
    def create(cls, path, master_key: bytes) -> "Vault":
        path = Path(path)
        if _inside_repo(path):
            raise KeyCustodyError(f"{path} is inside the repository; the key store must live outside git")
        if path.exists():
            raise KeyCustodyError(f"{path} already exists; a key store is never recreated")
        v = cls.__new__(cls)
        v.path, v.master_key = path, master_key
        if len(master_key) != 32:
            raise KeyCustodyError("the master key must be 32 bytes")
        v._data_keys = {"k1": os.urandom(32)}
        v._index_key = os.urandom(32)
        v._user_keys, v._wrapped = {}, {}
        v.active_key_id, v._highest = "k1", 1
        v._save()
        return v

    @classmethod
    def open(cls, path, master_key: bytes) -> "Vault":
        if _inside_repo(Path(path)):
            raise KeyCustodyError(f"{path} is inside the repository; the key store must live outside git")
        doc, stamp = _read_doc_stamped(Path(path))                                          # document and stamp from one read: they cannot disagree
        v = cls(Path(path), master_key, doc)
        v._stamp = stamp
        return v

    def _wrap(self, name: str, key: bytes) -> str:
        nonce = os.urandom(12)
        return _b64(nonce + AESGCM(self.master_key).encrypt(nonce, key, f"lynx-wrap:{name}".encode()))

    def _unwrap(self, name: str, wrapped: str) -> bytes:
        raw = _unb64(wrapped)
        return AESGCM(self.master_key).decrypt(raw[:12], raw[12:], f"lynx-wrap:{name}".encode())

    def _wrapped_for(self, name: str, key: bytes) -> str:
        """The wrapped form of a key: the stored one when it is already there (a re-save of an unchanged store is byte-identical), else a new wrap."""
        if name not in self._wrapped:
            self._wrapped[name] = self._wrap(name, key)
        return self._wrapped[name]

    def _save(self) -> None:
        self._doc = dict(v=1, active=self.active_key_id, highest=self._highest,
                         keys={k: self._wrapped_for(k, key) for k, key in self._data_keys.items()}, index=self._wrapped_for("index", self._index_key))
        if self._user_keys:                                                                   # R23-1b: written only when a user key exists
            self._doc["users"] = {u: self._wrapped_for(f"user:{u}", key) for u, key in self._user_keys.items()}
        self._wrapped = {**self._doc["keys"], "index": self._doc["index"], **{f"user:{u}": w for u, w in self._doc.get("users", {}).items()}}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        payload = json.dumps(self._doc, sort_keys=True)
        tmp.write_text(payload, encoding="utf-8")
        for attempt in range(50):                                                              # Windows refuses the replace while a reader has the file open
            try:
                os.replace(tmp, self.path)
                break
            except PermissionError:
                if attempt == 49:
                    raise
                time.sleep(0.01)
        self._stamp = _digest(payload.encode("utf-8"))

    # ---- several handles on one key store (the API process and the purge job): every change is made under a lock on the CURRENT file
    def _reload(self) -> None:
        doc, stamp = _read_doc_stamped(self.path)
        self._load(doc)
        self._stamp = stamp

    def _refresh_if_changed(self) -> None:
        """A long-running handle (the API) keeps the keys it loaded; another process may have rotated or retired since. Cheap: one small read."""
        if _stamp(self.path) != getattr(self, "_stamp", None):
            self._reload()

    @contextlib.contextmanager
    def _locked(self):
        lock = self.path.with_suffix(self.path.suffix + ".lock")
        lock.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + LOCK_TIMEOUT
        while True:
            try:
                os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
                break
            except (FileExistsError, PermissionError) as busy:                                   # PermissionError: Windows, a lock file that is being deleted
                try:
                    if isinstance(busy, FileExistsError) and time.time() - lock.stat().st_mtime > LOCK_STALE:                      # a crashed process's lock
                        lock.unlink()
                        continue
                except FileNotFoundError:
                    continue
                except OSError:
                    pass
                if time.monotonic() > deadline:
                    raise KeyCustodyError("the key store is locked by another process; try again") from None
                time.sleep(0.02)
        try:
            yield
        finally:
            with contextlib.suppress(OSError):
                lock.unlink()

    def _mutate(self, change) -> None:
        """Lock, re-read the file, apply ONE change to what is on disk now, save atomically, unlock. A stale handle can never write back a key store
        that lacks another process's new key."""
        with self._locked():
            self._reload()
            change()
            self._save()

    def key_ids(self) -> list[str]:
        return sorted(self._data_keys)

    # ---- encryption
    @staticmethod
    def _aad(field: str, key_id: str) -> bytes:
        return f"lynx-field:{field}|{key_id}".encode("utf-8")

    def encrypt(self, field: str, plaintext: str) -> str:
        if field not in PERSONAL_FIELDS:
            raise UnregisteredField(f"{field!r} is not a registered personal field")
        self._refresh_if_changed()                               # the active key may have been rotated by another process
        nonce = os.urandom(12)                                   # 96 bits, fresh for every value
        kid = self.active_key_id
        ct = AESGCM(self._data_keys[kid]).encrypt(nonce, plaintext.encode("utf-8"), self._aad(field, kid))
        return f"v1.{kid}.{_b64(nonce)}.{_b64(ct)}"

    @staticmethod
    def key_id_of(stored: str) -> str:
        parts = stored.split(".")
        if len(parts) != 4 or parts[0] != "v1":
            raise DecryptionError("not a stored value")
        return parts[1]

    def decrypt(self, field: str, stored: str) -> str:
        if field not in PERSONAL_FIELDS:
            raise UnregisteredField(f"{field!r} is not a registered personal field")
        kid = self.key_id_of(stored)
        key = self._data_keys.get(kid)
        if key is None:
            self._reload()                                       # another process may have rotated: look once in the file
            key = self._data_keys.get(kid)
        if key is None:
            raise DecryptionError(f"key {kid} is unknown or retired")
        try:
            _, _, nonce, ct = stored.split(".")
            if _b64(_unb64(nonce)) != nonce or _b64(_unb64(ct)) != ct:          # a non-canonical encoding (spare trailing bits changed) is not the stored value
                raise ValueError("not the canonical encoding")
            return AESGCM(key).decrypt(_unb64(nonce), _unb64(ct), self._aad(field, kid)).decode("utf-8")
        except (InvalidTag, ValueError) as exc:
            raise DecryptionError("the value is tampered or belongs to another field") from exc

    # ---- blind index
    def blind_index(self, email: str) -> str:
        """HMAC-SHA256(index key, normalised email), hex. The index key is separate from every data key and never rotates with them."""
        return hmac.new(self._index_key, normalise_email(email).encode("utf-8"), hashlib.sha256).hexdigest()

    # ---- rotation
    def new_key_version(self) -> str:
        made = []

        def change():
            kid = f"k{self._highest + 1}"
            if kid in self._data_keys:
                raise KeyCustodyError(f"{kid} already exists; a key is never overwritten (the key counter is damaged)")
            self._highest += 1
            self._data_keys[kid] = os.urandom(32)
            self.active_key_id = kid
            made.append(kid)
        self._mutate(change)
        return made[0]

    # ---- one data key per user (R23-1b): wrapped by the master key like every other key, never in a database; deleting it shreds the user's values
    @staticmethod
    def _user_kid(user_id: str) -> str:
        try:
            canonical = str(uuid.UUID(str(user_id)))
        except ValueError:
            canonical = None
        if canonical != user_id:
            raise KeyCustodyError("a user key belongs to a canonical lower-case UUID")
        return "u" + user_id.replace("-", "")

    def user_ids(self) -> list[str]:
        self._reload()                                                                        # the file, not this handle's memory
        return sorted(self._user_keys)

    def _user_key(self, user_id: str):
        """The user's key, from the file as it is NOW: another process may have shredded it (the purge job) or created it. One small read."""
        self._refresh_if_changed()
        key = self._user_keys.get(user_id)
        if key is None:
            self._reload()
            key = self._user_keys.get(user_id)
        return key

    def has_user_key(self, user_id: str) -> bool:
        return self._user_key(user_id) is not None

    def create_user_key(self, user_id: str) -> None:
        self._user_kid(user_id)

        def change():
            if user_id in self._user_keys:
                raise KeyCustodyError("this user already has a key; a key is never overwritten")
            self._user_keys[user_id] = os.urandom(32)
        self._mutate(change)

    def delete_user_key(self, user_id: str) -> bool:
        """Removes the user's key and saves the store (atomically); every value of that user becomes unreadable. False when there was none."""
        self._user_kid(user_id)
        gone = []

        def change():
            if user_id in self._user_keys:
                del self._user_keys[user_id]
                self._wrapped.pop(f"user:{user_id}", None)
                gone.append(True)
        self._mutate(change)
        return bool(gone)

    def encrypt_for(self, user_id: str, field: str, plaintext: str) -> str:
        kid = self._user_kid(user_id)
        if field not in PERSONAL_FIELDS:
            raise UnregisteredField(f"{field!r} is not a registered personal field")
        key = self._user_key(user_id)
        if key is None:
            raise KeyCustodyError("this user has no key")
        nonce = os.urandom(12)
        ct = AESGCM(key).encrypt(nonce, plaintext.encode("utf-8"), self._aad(field, kid))
        return f"v1.{kid}.{_b64(nonce)}.{_b64(ct)}"

    def decrypt_for(self, user_id: str, field: str, stored: str) -> str:
        kid = self._user_kid(user_id)
        if field not in PERSONAL_FIELDS:
            raise UnregisteredField(f"{field!r} is not a registered personal field")
        if self.key_id_of(stored) != kid:
            raise DecryptionError("the value does not belong to this user")
        key = self._user_key(user_id)
        if key is None:
            raise DecryptionError("this user's key is gone")
        try:
            _, _, nonce, ct = stored.split(".")
            if _b64(_unb64(nonce)) != nonce or _b64(_unb64(ct)) != ct:
                raise ValueError("not the canonical encoding")
            return AESGCM(key).decrypt(_unb64(nonce), _unb64(ct), self._aad(field, kid)).decode("utf-8")
        except (InvalidTag, ValueError) as exc:
            raise DecryptionError("the value is tampered or belongs to another field") from exc

    def retire(self, key_id: str, stored_values) -> None:
        """Removes a key version (its wrapped key is dropped, so values under it are unreadable): only when no value uses it."""
        values = list(stored_values)

        def change():
            if key_id not in self._data_keys:
                raise KeyInUse(f"{key_id} is not a key of this store")
            if key_id == self.active_key_id:
                raise KeyInUse(f"{key_id} is the active key")
            if any(self.key_id_of(v) == key_id for v in values):
                raise KeyInUse(f"a value still uses {key_id}; rotate first")
            del self._data_keys[key_id]
        self._mutate(change)
