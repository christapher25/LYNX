"""R23-1a (SEC-DATA part 1): personal-data register, AES-256-GCM field encryption, rotation, blind index, master-key custody, log scrubber.
Authority: docs/security/SECURITY_STANDARD.md (owner-approved 2026-12-09), DATA-1..6 and DATA-9. Temp keys and temp folders only; no real key, no
database, nothing under data/. Every git call (none here) would drop GIT_*."""
import base64
import hashlib
import hmac
import inspect
import io
import json
import re
import sys
from pathlib import Path

import pytest
from loguru import logger
from pydantic import BaseModel

import config
from api.privacy import crypto, records, register, scrubber

ROOT = Path(__file__).resolve().parents[1]
LAUNCH = {"email", "payment_reference", "device_label"}
FAST = dict(scrypt_n=2 ** 12)                       # the real default is pinned separately; tests use a cheap cost


@pytest.fixture
def master():
    return crypto.generate_master_key()


@pytest.fixture
def vault(tmp_path, master):
    return crypto.Vault.create(tmp_path / "keys" / "keystore.json", master)


# ---------------------------------------------------------------------------------------------------------------- DATA-1 register
def _all_models():
    import pkgutil
    import api
    out = []
    for m in pkgutil.walk_packages(api.__path__, "api."):
        if m.name.startswith("api.privacy"):
            continue
        try:
            mod = __import__(m.name, fromlist=["x"])
        except Exception:                                   # a module that cannot import here has no models we can read
            continue
        out += [c for _, c in inspect.getmembers(mod, inspect.isclass) if issubclass(c, BaseModel) and c is not BaseModel
                and c.__module__ == mod.__name__]
    return out


def test_every_personal_field_is_registered():
    assert register.unregistered_personal_fields(_all_models()) == []

    class Leaky(BaseModel):
        email: str
        phone: str                                          # not a launch field
        card_number: str
    assert sorted(register.unregistered_personal_fields([Leaky])) == ["Leaky.card_number", "Leaky.phone"]


def test_register_holds_only_the_launch_fields():
    assert set(register.PERSONAL_FIELDS) == LAUNCH
    for name, spec in register.PERSONAL_FIELDS.items():
        assert spec.purpose.strip() and spec.retention.strip(), name
    assert "30 days" in register.PERSONAL_FIELDS["email"].retention
    assert "30 days" in register.PERSONAL_FIELDS["device_label"].retention
    assert "statutory accounting period" in register.PERSONAL_FIELDS["payment_reference"].retention


def test_the_markdown_register_and_the_code_register_agree():
    doc = register.parse_register_doc(ROOT / "docs" / "security" / "PERSONAL_DATA.md")
    assert set(doc) == LAUNCH
    for name, (purpose, retention) in doc.items():
        assert purpose == register.PERSONAL_FIELDS[name].purpose and retention == register.PERSONAL_FIELDS[name].retention, name


# ---------------------------------------------------------------------------------------------------------------- DATA-2 encryption
def test_ciphertext_round_trip(vault):
    for field, value in (("email", "Asha.Rao@example.com"), ("payment_reference", "pay_Q123abc"), ("device_label", "Asha's phone ✓")):
        stored = vault.encrypt(field, value)
        assert vault.decrypt(field, stored) == value
        assert stored.startswith("v1.") and vault.key_id_of(stored) == vault.active_key_id


def test_a_value_moved_to_another_field_fails(vault):
    stored = vault.encrypt("email", "a@b.com")
    with pytest.raises(crypto.DecryptionError):
        vault.decrypt("device_label", stored)


def test_an_unregistered_field_is_refused(vault):
    with pytest.raises(crypto.UnregisteredField):
        vault.encrypt("phone", "9999999999")


def test_tampered_ciphertext_is_refused(vault):
    stored = vault.encrypt("email", "a@b.com")
    v, kid, nonce, ct = stored.split(".")
    raw = bytearray(base64.urlsafe_b64decode(ct + "=="))
    raw[0] ^= 1
    bad = ".".join([v, kid, nonce, base64.urlsafe_b64encode(bytes(raw)).decode().rstrip("=")])
    with pytest.raises(crypto.DecryptionError):
        vault.decrypt("email", bad)
    other_nonce = ".".join([v, kid, base64.urlsafe_b64encode(b"\x00" * 12).decode().rstrip("="), ct])
    with pytest.raises(crypto.DecryptionError):
        vault.decrypt("email", other_nonce)
    with pytest.raises(crypto.DecryptionError):
        vault.decrypt("email", "garbage")
    with pytest.raises(crypto.DecryptionError):
        vault.decrypt("email", ".".join([v, "k99", nonce, ct]))          # an unknown key id


def test_nonce_never_repeats(vault):
    nonces, cts = set(), set()
    for _ in range(4000):
        _, _, nonce, ct = vault.encrypt("email", "same@value.com").split(".")
        assert len(base64.urlsafe_b64decode(nonce + "==")) == 12            # 96 bits
        nonces.add(nonce)
        cts.add(ct)
    assert len(nonces) == 4000 and len(cts) == 4000


def test_the_associated_data_binds_the_field_and_the_key_id(vault, master):
    """Without associated data a value moved across fields would decrypt; checked from outside with the raw data key."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    stored = vault.encrypt("email", "a@b.com")
    _, kid, nonce, ct = stored.split(".")
    key = vault._data_keys[kid]
    assert len(key) == 32
    pad = lambda s: s + "=" * (-len(s) % 4)
    n, c = base64.urlsafe_b64decode(pad(nonce)), base64.urlsafe_b64decode(pad(ct))
    with pytest.raises(Exception):
        AESGCM(key).decrypt(n, c, None)
    with pytest.raises(Exception):
        AESGCM(key).decrypt(n, c, b"device_label")


def test_db_column_holds_no_plaintext(tmp_path, vault):
    path = tmp_path / "rows.json"
    rec = records.EncryptedRecords(vault, path)
    rec.put("u1", email="Asha.Rao@example.com", payment_reference="pay_Q123abc", device_label="Asha-Pixel-8")
    rec.put("u2", email="  Bo@Example.org ")
    blobs = [path.read_bytes(), json.dumps(rec.rows).encode()]
    for secret in ("Asha.Rao@example.com", "asha.rao@example.com", "pay_Q123abc", "Asha-Pixel-8", "Bo@Example.org", "bo@example.org"):
        for blob in blobs:
            assert secret.encode() not in blob and base64.b64encode(secret.encode())[:12] not in blob, secret
    assert rec.get("u1") == {"email": "Asha.Rao@example.com", "payment_reference": "pay_Q123abc", "device_label": "Asha-Pixel-8"}
    keystore = (tmp_path / "keys" / "keystore.json").read_bytes()
    assert b"example.com" not in keystore


# ---------------------------------------------------------------------------------------------------------------- DATA-3 rotation
def _filled(vault, tmp_path, n=6):
    rec = records.EncryptedRecords(vault, tmp_path / "rows.json")
    for i in range(n):
        rec.put(f"u{i}", email=f"user{i}@example.com", payment_reference=f"pay_{i}", device_label=f"device {i}")
    return rec


def test_rotation_rewrites_every_value_and_old_key_can_be_retired(vault, tmp_path):
    rec = _filled(vault, tmp_path)
    old = vault.active_key_id
    before = {k: dict(v) for k, v in rec.rows.items()}
    with pytest.raises(crypto.KeyInUse):
        vault.retire(old, rec.stored_values())                              # values still use it
    new = vault.new_key_version()
    assert new != old and vault.active_key_id == new
    assert rec.get("u0")["email"] == "user0@example.com"                    # old values stay readable until rotated
    n = rec.rotate()
    assert n == 18 and rec.key_ids_in_use() == {new}                        # every value of every row
    assert rec.rotate() == 0 and rec.rows != before                         # idempotent
    for i in range(6):
        assert rec.get(f"u{i}") == {"email": f"user{i}@example.com", "payment_reference": f"pay_{i}", "device_label": f"device {i}"}
    vault.retire(old, rec.stored_values())
    assert old not in vault.key_ids()
    reopened = crypto.Vault.open(vault.path, vault.master_key)
    assert old not in reopened.key_ids() and records.EncryptedRecords(reopened, rec.path).get("u3")["email"] == "user3@example.com"


def test_retiring_the_active_key_is_refused(vault):
    with pytest.raises(crypto.KeyInUse):
        vault.retire(vault.active_key_id, [])


def test_a_retired_value_can_no_longer_be_read(vault):
    stored = vault.encrypt("email", "a@b.com")
    old = vault.active_key_id
    vault.new_key_version()
    vault.retire(old, [])
    with pytest.raises(crypto.DecryptionError):
        vault.decrypt("email", stored)


def test_rotation_drill_restores_from_backup_and_reads_every_value(tmp_path, master):
    keyfile = tmp_path / "live" / "master.key"
    crypto.write_master_key_file(keyfile, master)
    vault = crypto.Vault.create(tmp_path / "store" / "keystore.json", crypto.load_master_key(file=keyfile))
    rec = _filled(vault, tmp_path)
    blob = crypto.backup_master_key(master, "correct horse battery staple")           # 1 back up (the real cost: restore refuses less)
    (tmp_path / "offline").mkdir()
    (tmp_path / "offline" / "master.backup").write_bytes(blob)
    old = vault.active_key_id
    vault.new_key_version()                                                                    # 2 rotate
    assert rec.rotate() == 18
    keyfile.unlink()                                                                           # 3 remove the live key
    with pytest.raises(crypto.KeyCustodyError):
        crypto.load_master_key(file=keyfile)
    fresh = tmp_path / "fresh" / "master.key"                                                  # 4 restore from the backup
    key = crypto.restore_master_key((tmp_path / "offline" / "master.backup").read_bytes(), "correct horse battery staple")
    crypto.write_master_key_file(fresh, key)
    reopened = crypto.Vault.open(tmp_path / "store" / "keystore.json", crypto.load_master_key(file=fresh))
    rec2 = records.EncryptedRecords(reopened, rec.path)
    for i in range(6):                                                                         # 5 read every value
        assert rec2.get(f"u{i}")["email"] == f"user{i}@example.com" and rec2.get(f"u{i}")["payment_reference"] == f"pay_{i}"
    reopened.retire(old, rec2.stored_values())                                                 # 6 retire the old key
    assert old not in reopened.key_ids()


# ---------------------------------------------------------------------------------------------------------------- DATA-9 custody
def test_key_backup_is_encrypted(master):
    blob = crypto.backup_master_key(master, "pass phrase one")
    assert crypto.SCRYPT_N >= 2 ** 17 and crypto.SCRYPT_R == 8                                  # OWASP scrypt cost for the real default
    for needle in (master, master.hex().encode(), base64.b64encode(master), base64.urlsafe_b64encode(master), b"pass phrase one"):
        assert needle not in blob
    assert crypto.restore_master_key(blob, "pass phrase one") == master
    with pytest.raises(crypto.KeyCustodyError):
        crypto.restore_master_key(blob, "pass phrase two")
    assert crypto.backup_master_key(master, "pass phrase one", **FAST) != blob                  # a fresh salt and nonce each time
    data = json.loads(blob)
    assert data["kdf"] == "scrypt" and data["cipher"] == "AES-256-GCM"
    damaged = bytearray(blob)
    damaged[-8] ^= 1
    with pytest.raises(crypto.KeyCustodyError):
        crypto.restore_master_key(bytes(damaged), "pass phrase one")
    with pytest.raises(crypto.KeyCustodyError):
        crypto.backup_master_key(master, "short", **FAST)                                        # a weak passphrase is refused


def test_recovery_doc_names_every_step():
    text = (ROOT / "docs" / "security" / "KEY_RECOVERY.md").read_text(encoding="utf-8")
    for step in crypto.RECOVERY_STEPS:
        assert step in text, step
    for phrase in ("off the laptop", "apart from any database backup", "passphrase", "fresh store", "read every value", "retire"):
        assert phrase in text.lower(), phrase


def test_master_key_never_in_db_or_repo(tmp_path, master, monkeypatch):
    vault = crypto.Vault.create(tmp_path / "keystore.json", master)
    blob = (tmp_path / "keystore.json").read_bytes()
    for needle in (master, master.hex().encode(), base64.b64encode(master), base64.urlsafe_b64encode(master)):
        assert needle not in blob
    assert vault.master_key == master
    cfg = (ROOT / "config.py").read_text(encoding="utf-8")
    assert not re.search(r"[A-Za-z0-9+/=_-]{43,}", cfg.split("MASTER_KEY")[1] if "MASTER_KEY" in cfg else "")
    assert config.MASTER_KEY_FILE is None or Path(config.MASTER_KEY_FILE).is_absolute()
    inside = ROOT / "tmp_master_for_test.key"
    with pytest.raises(crypto.KeyCustodyError, match="repository"):
        crypto.write_master_key_file(inside, master)
    assert not inside.exists()
    keyfile = tmp_path / "m.key"
    crypto.write_master_key_file(keyfile, master)
    assert crypto.load_master_key(file=keyfile) == master
    monkeypatch.setenv("LYNX_MASTER_KEY", base64.b64encode(master).decode())
    assert crypto.load_master_key(file=None, env="LYNX_MASTER_KEY") == master
    monkeypatch.delenv("LYNX_MASTER_KEY")
    with pytest.raises(crypto.KeyCustodyError):
        crypto.load_master_key(file=None, env="LYNX_MASTER_KEY")
    keyfile.write_text("c2hvcnQ=", encoding="utf-8")
    with pytest.raises(crypto.KeyCustodyError, match="32"):
        crypto.load_master_key(file=keyfile)
    gi = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "*.key" in gi


def test_the_wrapped_data_keys_need_the_master_key(tmp_path, master):
    crypto.Vault.create(tmp_path / "keystore.json", master)
    with pytest.raises(crypto.KeyCustodyError):
        crypto.Vault.open(tmp_path / "keystore.json", crypto.generate_master_key())


# ---------------------------------------------------------------------------------------------------------------- DATA-4 blind index
def test_lookup_by_email_uses_blind_index(vault, tmp_path, monkeypatch):
    rec = records.EncryptedRecords(vault, tmp_path / "rows.json")
    rec.put("u1", email="Asha.Rao@Example.com")
    rec.put("u2", email="bo@example.org")
    monkeypatch.setattr(vault, "decrypt", lambda *a, **k: (_ for _ in ()).throw(AssertionError("the lookup decrypted a value")))
    assert rec.find_by_email("  asha.rao@example.COM ") == "u1"
    assert rec.find_by_email("bo@example.org") == "u2" and rec.find_by_email("nobody@example.org") is None
    idx = rec.rows["u1"]["email_idx"]
    assert idx == vault.blind_index("asha.rao@example.com") and re.fullmatch(r"[0-9a-f]{64}", idx)
    assert idx == hmac.new(vault._index_key, b"asha.rao@example.com", hashlib.sha256).hexdigest()
    assert vault.blind_index("a@b.com") != vault.blind_index("c@d.com")
    assert "device_label_idx" not in rec.rows["u1"]                                      # only the email is indexed


def test_blind_index_key_differs_from_data_key(vault):
    assert len(vault._index_key) == 32 and vault._index_key not in vault._data_keys.values() and vault._index_key != vault.master_key
    value = "a@b.com"
    for key in vault._data_keys.values():
        assert vault.blind_index(value) != hmac.new(key, value.encode(), hashlib.sha256).hexdigest()
    vault.new_key_version()
    assert len({*vault._data_keys.values(), vault._index_key}) == len(vault._data_keys) + 1
    before = vault.blind_index(value)
    vault.new_key_version()
    assert vault.blind_index(value) == before                                            # rotation never moves the index


def test_normalisation_trims_and_lowercases_the_whole_address():
    assert crypto.normalise_email("  Asha.Rao@Example.COM\t") == "asha.rao@example.com"


# ---------------------------------------------------------------------------------------------------------------- DATA-6 scrubber
CARD = "4111 1111 1111 1111"                    # passes Luhn
NOT_CARD = "4111 1111 1111 1112"               # fails Luhn
HASH64 = "a" * 63 + "b"
SECRETS = ["asha.rao@example.com", "+91 98765 43210", "Bearer abc123.def-456_ghi", HASH64, CARD, "pay_Q123abc", "Asha-Pixel-8"]


def test_scrub_function_redacts_each_kind():
    assert "asha.rao@example.com" not in scrubber.scrub("user asha.rao@example.com logged in")
    assert "98765" not in scrubber.scrub("call +91 98765 43210 now") and "98765" not in scrubber.scrub("call 9876543210 now")
    assert "abc123" not in scrubber.scrub("Authorization: Bearer abc123.def-456_ghi")
    assert HASH64 not in scrubber.scrub(f"hash {HASH64}") and "REDACTED" in scrubber.scrub(f"hash {HASH64}")
    assert "4111" not in scrubber.scrub(f"card {CARD}") and "4111111111111111" not in scrubber.scrub("card 4111111111111111")
    assert scrubber.scrub(f"order {NOT_CARD}") == f"order {NOT_CARD}"                    # a digit run that fails Luhn is not a card
    for text in ("email=pay@x.io", "payment_reference=pay_Q123abc", "device_label: Asha-Pixel-8", '"device_label": "Asha-Pixel-8"'):
        out = scrubber.scrub(text)
        assert "pay_Q123abc" not in out and "Asha-Pixel-8" not in out and "pay@x.io" not in out, text
    plain = "week 2027-01-08 scored 1234 rows, p=0.0123, 60 days, 52 weeks"
    assert scrubber.scrub(plain) == plain                                                # ordinary numbers survive


@pytest.fixture
def sinks():
    ids, bag = [], {}
    yield ids, bag
    for i in ids:
        try:
            logger.remove(i)
        except ValueError:
            pass
    scrubber.uninstall()


def test_log_scrubber_redacts_personal_data(tmp_path, sinks):
    ids, bag = sinks
    stream, calls, path = io.StringIO(), [], tmp_path / "app.log"
    ids.append(logger.add(stream, format="{message} {extra}", level="DEBUG"))                     # a stream sink added BEFORE install
    scrubber.install()
    ids.append(logger.add(calls.append, format="{message} {extra}", level="DEBUG"))               # a callable sink added AFTER install
    ids.append(logger.add(path, format="{message} {extra}", level="DEBUG", serialize=True))       # a serialised file sink
    ids.append(logger.add(sys.stderr, format="{message}", level="CRITICAL"))
    log = logger.bind(user_email="asha.rao@example.com", email="asha.rao@example.com", payment_reference="pay_Q123abc",
                      device_label="Asha-Pixel-8", note=f"card {CARD}")
    log.info("login asha.rao@example.com from +91 98765 43210 with Bearer abc123.def-456_ghi hash {} card {} ref pay_Q123abc", HASH64, CARD)
    log.warning("device_label=Asha-Pixel-8 email=asha.rao@example.com")
    try:
        raise ValueError("bad email asha.rao@example.com and card " + CARD)
    except ValueError:
        log.exception("failure for pay_Q123abc")
    logger.complete()
    outputs = {"stream": stream.getvalue(), "callable": "".join(str(c) for c in calls), "file": path.read_text(encoding="utf-8")}
    assert all(outputs.values())
    for sink, text in outputs.items():
        for secret in ("asha.rao@example.com", "98765 43210", "abc123.def-456_ghi", HASH64, CARD, "4111", "pay_Q123abc", "Asha-Pixel-8"):
            found = re.search(r"(?<![\d.])4111(?![\d])", text) if secret == "4111" else (secret in text)           # a timestamp can contain 4111 (flake fixed in round 4)
            assert not found, (sink, secret)
        assert "REDACTED" in text


def test_the_scrubber_keeps_the_message_readable_and_the_level(sinks):
    ids, bag = sinks
    stream = io.StringIO()
    ids.append(logger.add(stream, format="{level} {message}"))
    scrubber.install()
    logger.error("job nightly failed after {} rows", 1234)
    assert stream.getvalue().strip() == "ERROR job nightly failed after 1234 rows"


# ---------------------------------------------------------------------------------------------------------------- DATA-5 / CLI
def test_no_password_field_in_any_model():
    names = []
    for model in _all_models():
        names += [f"{model.__name__}.{f}" for f in model.model_fields if re.search(r"pass(word|wd)|secret_?key|pwd", f, re.I)]
    assert names == []
    src = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "api").rglob("*.py") if "privacy" not in p.parts)
    assert not re.search(r"^\s*(password|passwd|pwd)\s*:", src, re.M | re.I)

    class Bad(BaseModel):
        password: str
    assert [f for f in Bad.model_fields if "pass" in f] == ["password"]


def test_cli_init_backup_rotate_restore_cycle(tmp_path, monkeypatch, capsys):
    from api.privacy import __main__ as cli
    keyfile, store, rows, backup = tmp_path / "keys" / "m.key", tmp_path / "store" / "ks.json", tmp_path / "rows.json", tmp_path / "off" / "m.backup"
    monkeypatch.setenv("LYNX_BACKUP_PASSPHRASE", "a long passphrase for the test")
    base = ["--master-key-file", str(keyfile), "--key-store", str(store)]
    assert cli.main([*base, "init"]) == 0 and keyfile.exists() and store.exists()
    vault = crypto.Vault.open(store, crypto.load_master_key(file=keyfile))
    rec = records.EncryptedRecords(vault, rows)
    rec.put("u1", email="a@b.com", payment_reference="p1", device_label="d1")
    assert cli.main([*base, "backup", "--out", str(backup)]) == 0 and backup.exists()
    assert cli.main([*base, "rotate", "--new-key", "--records", str(rows)]) == 0
    assert records.EncryptedRecords(crypto.Vault.open(store, crypto.load_master_key(file=keyfile)), rows).key_ids_in_use() == {"k2"}
    assert cli.main([*base, "rotate", "--records", str(rows)]) == 0                                # idempotent: nothing more to rewrite
    assert cli.main([*base, "retire", "k1", "--records", str(rows)]) == 0
    keyfile.unlink()
    assert cli.main([*base, "status"]) != 0                                                         # no live key: refuses
    assert cli.main([*base, "restore", "--backup", str(backup), "--out", str(keyfile)]) == 0
    assert cli.main([*base, "verify", "--records", str(rows)]) == 0
    out = capsys.readouterr().out
    assert "a@b.com" not in out and base64.b64encode(keyfile.read_bytes()[:6]) not in out.encode()
    monkeypatch.delenv("LYNX_BACKUP_PASSPHRASE")
    assert cli.main([*base, "backup", "--out", str(tmp_path / "x")]) != 0                           # no passphrase: refuses
