"""TESTER edge cases for R23-1a (api/privacy: field encryption, key store, master-key custody, blind index, log scrubber). Temp keys only, tmp dirs,
no real key, no database. Tests marked KNOWN_GAP pin TODAY's behaviour reported as a finding. Three tests derive an scrypt key at the real cost
(2**17, about 128 MiB each, one at a time)."""
import base64
import io
import json
import os
import random
import subprocess
import unicodedata
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from loguru import logger

from api.privacy import crypto, scrubber
from api.privacy.crypto import DecryptionError, KeyCustodyError, KeyInUse, Vault

PASS = "correct horse battery staple"


@pytest.fixture
def vault(tmp_path):
    return Vault.create(tmp_path / "store" / "keys.json", crypto.generate_master_key())


# ---------------------------------------------------------------------------------------------------------------- encryption
def test_a_value_relabelled_to_another_existing_key_id_fails(vault):
    vault.new_key_version()
    old = vault.encrypt("email", "a@example.com")                                   # under k2
    stored = old.replace(".k2.", ".k1.", 1)
    with pytest.raises(DecryptionError):
        vault.decrypt("email", stored)


def test_every_single_byte_change_of_a_stored_value_is_a_decryption_error_not_another_exception(vault):
    stored = vault.encrypt("device_label", "Alice's phone")
    rnd = random.Random(0)
    seen = set()
    for _ in range(400):
        chars = list(stored)
        i = rnd.randrange(len(chars))
        chars[i] = rnd.choice("abcXYZ019-_.=")
        mutated = "".join(chars)
        if mutated == stored:
            continue
        try:
            vault.decrypt("device_label", mutated)
        except DecryptionError:
            continue
        except Exception as exc:                                                    # noqa: BLE001
            seen.add(type(exc).__name__)
        else:
            pytest.fail(f"a changed value decrypted: {mutated}")
    assert not seen, seen


@pytest.mark.parametrize("bad", ["", "v1", "v1.k1", "v1.k1.a", "v1.k1.a.b.c", "v2.k1.a.b", "v1.k1..", "v1.k1.!!!.@@@", "garbage"])
def test_malformed_stored_values_are_decryption_errors(vault, bad):
    with pytest.raises(DecryptionError):
        vault.decrypt("email", bad)


def test_a_shortened_or_extended_ciphertext_and_a_swapped_nonce_are_refused(vault):
    a, b = vault.encrypt("email", "x@example.com"), vault.encrypt("email", "y@example.com")
    _, kid, na, ca = a.split(".")
    _, _, nb, cb = b.split(".")
    for bad in (f"v1.{kid}.{na}.{ca[:-4]}", f"v1.{kid}.{na}.{ca}AAAA", f"v1.{kid}.{nb}.{ca}", f"v1.{kid}.{na}.{cb}"):
        with pytest.raises(DecryptionError):
            vault.decrypt("email", bad)


def test_the_stored_form_never_contains_the_plaintext_in_any_encoding(vault):
    plain = "Alice.Example+tag@Example.COM"
    stored = vault.encrypt("email", plain)
    for needle in (plain, plain.lower(), base64.b64encode(plain.encode()).decode(), base64.urlsafe_b64encode(plain.encode()).decode().rstrip("="),
                   plain.encode().hex(), "example.com"):
        assert needle not in stored


def test_the_same_value_gives_different_stored_forms_and_nonces_over_many_encryptions(vault):
    nonces = {vault.encrypt("email", "same@example.com").split(".")[2] for _ in range(5000)}
    assert len(nonces) == 5000


def test_empty_and_very_long_and_unicode_values_round_trip(vault):
    for text in ("", "x" * 100_000, "नमस्ते 🙂 café ñ"):
        assert vault.decrypt("device_label", vault.encrypt("device_label", text)) == text


def test_only_registered_fields_encrypt_or_decrypt(vault):
    from api.privacy.crypto import UnregisteredField
    for field in ("password", "Email", "email ", "", "device_id"):
        with pytest.raises(UnregisteredField):
            vault.encrypt(field, "x")
    with pytest.raises(UnregisteredField):
        vault.decrypt("password", vault.encrypt("email", "x"))


# ---------------------------------------------------------------------------------------------------------------- key store
def _doc(v):
    return json.loads(v.path.read_text(encoding="utf-8"))


def test_swapping_two_wrapped_keys_inside_the_key_store_is_refused_on_open(vault):
    vault.new_key_version()
    doc = _doc(vault)
    doc["keys"]["k1"], doc["keys"]["k2"] = doc["keys"]["k2"], doc["keys"]["k1"]
    vault.path.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(KeyCustodyError):
        Vault.open(vault.path, vault.master_key)


def test_a_wrong_master_key_or_a_wrapped_index_key_swapped_for_a_data_key_is_refused(vault):
    with pytest.raises(KeyCustodyError):
        Vault.open(vault.path, crypto.generate_master_key())
    doc = _doc(vault)
    doc["index"] = doc["keys"]["k1"]
    vault.path.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(KeyCustodyError):
        Vault.open(vault.path, vault.master_key)


def test_a_key_store_with_the_metadata_edited_to_hide_a_key_still_opens_only_with_valid_wraps(vault):
    vault.new_key_version()
    doc = _doc(vault)
    del doc["keys"]["k1"]
    vault.path.write_text(json.dumps(doc), encoding="utf-8")
    reopened = Vault.open(vault.path, vault.master_key)
    assert reopened.key_ids() == ["k2"]


def test_an_active_key_id_that_names_no_key_is_refused_on_open(vault):                 # round 3: was KNOWN_GAP (accepted on open)
    """LOW. `active` and `highest` are plain JSON, not covered by the wraps. `active` naming no key opens fine, and the first encrypt raises a raw
    KeyError instead of a custody error. (Needs write access to the key store; fails closed.)"""
    doc = _doc(vault)
    doc["active"] = "k9"
    vault.path.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(KeyCustodyError):
        Vault.open(vault.path, vault.master_key)


def test_a_lowered_highest_never_makes_the_next_key_version_overwrite_an_existing_key(vault):          # round 3: was KNOWN_GAP
    """LOW. `new_key_version` does not check that the new id is free: with `highest` edited down (or lost), it silently replaces an existing data
    key, and every value under that key becomes unreadable for good. Fix: refuse when the id exists (and bound `highest` by the keys present)."""
    vault.new_key_version()                                                         # k2 active
    stored_k2 = vault.encrypt("email", "keep@example.com")
    doc = _doc(vault)
    doc["highest"] = 1
    vault.path.write_text(json.dumps(doc), encoding="utf-8")
    reopened = Vault.open(vault.path, vault.master_key)
    assert reopened._highest == 1
    with pytest.raises(KeyCustodyError):
        reopened.new_key_version()                                                  # would have created "k2" again: refused
    assert reopened.decrypt("email", stored_k2) == "keep@example.com"


def test_a_retired_key_id_is_never_reused_and_values_under_it_are_refused(vault):
    vault.new_key_version()
    old = vault.encrypt("email", "a@example.com")
    vault.new_key_version()
    vault.retire("k2", [])
    assert vault.new_key_version() == "k4"
    with pytest.raises(DecryptionError):
        vault.decrypt("email", old)


def test_retire_refuses_the_active_key_an_unknown_key_and_a_key_still_in_use(vault):
    old = vault.encrypt("email", "a@example.com")
    with pytest.raises(KeyInUse):
        vault.retire("k1", [])                                                      # active
    vault.new_key_version()
    with pytest.raises(KeyInUse):
        vault.retire("k1", [old])
    with pytest.raises(KeyInUse):
        vault.retire("k9", [])
    vault.retire("k1", [vault.encrypt("email", "b@example.com")])                   # no value left under k1
    assert vault.key_ids() == ["k2"]


def test_the_key_store_is_replaced_atomically_and_leaves_no_temp_file(vault):
    for _ in range(3):
        vault.new_key_version()
    assert sorted(p.name for p in vault.path.parent.iterdir()) == ["keys.json"]


def test_a_key_store_or_master_key_inside_the_repository_is_refused_everywhere(tmp_path):
    import uuid
    inside = crypto.REPO_ROOT / "tests" / f"_tester_never_written_{uuid.uuid4().hex[:8]}" / "keys.json"      # unique: a failing run cannot poison the next
    with pytest.raises(KeyCustodyError):
        Vault.create(inside, crypto.generate_master_key())
    with pytest.raises(KeyCustodyError):
        crypto.write_master_key_file(inside.with_name("master.key"), crypto.generate_master_key())
    with pytest.raises(KeyCustodyError):
        crypto.load_master_key(file=inside)
    assert not inside.parent.exists()


def test_a_key_store_in_another_checkout_of_the_same_repository_is_inside_a_checkout(tmp_path, monkeypatch):          # round 3: was KNOWN_GAP
    """LOW. `_inside_repo` compares with the folder of THIS checkout (`parents[2]` of crypto.py). A second worktree or clone of the same repository
    (the owner has several) is 'outside', so a key store put in the main checkout, next to the sources git can see, is accepted."""
    def git(cwd, *args):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, env=env, check=True)
    main, wt = tmp_path / "main", tmp_path / "worktree"
    main.mkdir()
    git(main, "init", "-q")
    git(main, "config", "user.email", "t@example.com")
    git(main, "config", "user.name", "t")
    (main / "f.txt").write_text("x", encoding="utf-8")
    git(main, "add", "f.txt")
    git(main, "commit", "-q", "-m", "init")
    git(main, "worktree", "add", "-q", str(wt))
    monkeypatch.setattr(crypto, "REPO_ROOT", wt)
    assert crypto._inside_repo(wt / "keys.json") is True
    assert crypto._inside_repo(main / "keys.json") is True                          # any parent with .git counts: the same repository, another copy


def test_the_master_key_file_is_never_overwritten_and_a_bad_key_is_refused(tmp_path):
    key = crypto.generate_master_key()
    path = tmp_path / "k" / "master.key"
    crypto.write_master_key_file(path, key)
    with pytest.raises(KeyCustodyError):
        crypto.write_master_key_file(path, crypto.generate_master_key())
    assert crypto.load_master_key(file=path) == key
    for bad in (b"", b"x" * 31, b"x" * 33):
        with pytest.raises(KeyCustodyError):
            crypto.write_master_key_file(tmp_path / "other.key", bad)


def test_load_master_key_edge_cases(tmp_path):
    key = crypto.generate_master_key()
    b64 = base64.b64encode(key).decode()
    good = tmp_path / "good.key"
    good.write_text(f"\n  {b64}  \r\n", encoding="utf-8")
    assert crypto.load_master_key(file=good) == key                                  # whitespace and CRLF are fine
    bom = tmp_path / "bom.key"
    bom.write_bytes(b"\xef\xbb\xbf" + b64.encode())                                  # a key file saved by Notepad
    with pytest.raises(KeyCustodyError):
        crypto.load_master_key(file=bom)
    for bad in (f'"{b64}"', b64[:-4], base64.urlsafe_b64encode(key).decode().replace("+", "-") + "!", "not base64 at all", ""):
        with pytest.raises(KeyCustodyError):
            crypto.load_master_key(env="K", environ={"K": bad})
    assert crypto.load_master_key(env="K", environ={"K": b64}) == key
    with pytest.raises(KeyCustodyError):                                             # a named file that is missing never falls back to the env
        crypto.load_master_key(file=tmp_path / "missing.key", env="K", environ={"K": b64})
    with pytest.raises(KeyCustodyError):
        crypto.load_master_key(file=tmp_path)                                        # a directory


# ---------------------------------------------------------------------------------------------------------------- backup and restore
class FakeScrypt:
    """A fast stand-in that records the parameters it was given: no 128 MiB derivation."""
    calls = []

    def __init__(self, salt, length, n, r, p):
        if n < 2 or n & (n - 1):
            raise ValueError("n must be a power of 2")
        FakeScrypt.calls.append((n, r, p))
        self.salt, self.length, self.cost = salt, length, f"{n},{r},{p}".encode()

    def derive(self, pw):
        import hashlib
        return hashlib.sha256(self.salt + pw + self.cost).digest()


@pytest.fixture
def fast_scrypt(monkeypatch):
    FakeScrypt.calls = []
    monkeypatch.setattr(crypto, "Scrypt", FakeScrypt)
    return FakeScrypt


def test_restore_accepts_only_the_declared_range_before_deriving(fast_scrypt):
    key = crypto.generate_master_key()
    blob = json.loads(crypto.backup_master_key(key, PASS))
    for n, r, p, ok in ((2 ** 17, 8, 1, True), (2 ** 18, 8, 1, True), (2 ** 20, 8, 4, False), (2 ** 19, 8, 1, False), (2 ** 17, 8, 2, False), (2 ** 21, 8, 1, False), (2 ** 16, 8, 1, False), (2 ** 17, 1, 1, False),
                        (2 ** 17, 8, 0, False), (2 ** 17, 8, 4, False), (2 ** 17, 8, 5, False), (2 ** 17 + 1, 8, 1, False), (-1, 8, 1, False), (0, 8, 1, False)):
        fast_scrypt.calls.clear()
        d = {**blob, "n": n, "r": r, "p": p}
        if ok and (n, r, p) == (2 ** 17, 8, 1):
            assert crypto.restore_master_key(json.dumps(d).encode(), PASS) == key
            assert fast_scrypt.calls == [(n, r, p)]
        elif ok:
            with pytest.raises(KeyCustodyError):                                      # in range: it derives, and the key from other parameters does not open it
                crypto.restore_master_key(json.dumps(d).encode(), PASS)
            assert fast_scrypt.calls == [(n, r, p)]
        else:
            with pytest.raises(KeyCustodyError):
                crypto.restore_master_key(json.dumps(d).encode(), PASS)
            assert fast_scrypt.calls == [] or (n, r, p) not in fast_scrypt.calls or n == 2 ** 17 + 1


def test_restore_refuses_a_cost_of_one_gibibyte_and_four_times_the_time_before_deriving(fast_scrypt):          # round 3: was KNOWN_GAP
    """LOW. The upper bound n = 2**20 with r = 8 needs 128 * n * r = 1 GiB of memory, and p = 4 multiplies the time: 'a hostile file cannot
    exhaust memory' holds only on a machine with more than a gibibyte free (this laptop often has 2). 2**18 (256 MiB) would still be twice the
    minimum."""
    blob = json.loads(crypto.backup_master_key(crypto.generate_master_key(), PASS))
    blob.update(n=2 ** 20, p=4)
    fast_scrypt.calls.clear()
    with pytest.raises(KeyCustodyError):
        crypto.restore_master_key(json.dumps(blob).encode(), PASS)
    assert fast_scrypt.calls == []                                                    # refused before any derivation
    assert 128 * 2 ** 20 * 8 == 2 ** 30


@pytest.mark.parametrize("blob", [b"", b"{", b"[]", b"null", b'{"n": "x"}', b'{"n": 131072}', b'{"n": 131072, "r": 8, "p": 1}',
                                  b'{"n": 131072, "r": 8, "p": 1, "salt": 5, "nonce": 6, "ct": 7}', b"\xff\xfe\x00garbage", b'{"n": null, "r": 8, "p": 1}',
                                  b'{"n": true, "r": 8, "p": 1}', b'{"n": NaN, "r": 8, "p": 1}', b'{"n": "9" , "r": 8, "p": 1}'])
def test_a_damaged_backup_is_a_custody_error_never_another_exception(fast_scrypt, blob):
    with pytest.raises(KeyCustodyError):
        crypto.restore_master_key(blob, PASS)


def test_a_backup_with_an_infinite_cost_raises_a_custody_error(fast_scrypt):                   # round 3: was KNOWN_GAP (OverflowError)
    """LOW. `json.loads` accepts 1e400 as infinity and `int(inf)` raises OverflowError, which `restore_master_key` does not catch (it catches
    ValueError, KeyError and TypeError). Nothing is derived and nothing leaks, but the caller gets a raw exception instead of KeyCustodyError."""
    with pytest.raises(KeyCustodyError):
        crypto.restore_master_key(b'{"n": 1e400, "r": 8, "p": 1}', PASS)


def test_every_byte_changed_in_a_backup_is_refused_or_ignored_never_a_wrong_key(fast_scrypt):
    key = crypto.generate_master_key()
    blob = crypto.backup_master_key(key, PASS)
    rnd = random.Random(1)
    for _ in range(300):
        b = bytearray(blob)
        b[rnd.randrange(len(b))] ^= 1 << rnd.randrange(8)
        try:
            got = crypto.restore_master_key(bytes(b), PASS)
        except KeyCustodyError:
            continue
        assert got == key                                                            # a flipped bit in an ignored field (v, kdf, cipher): still the right key


def test_a_short_passphrase_and_the_wrong_passphrase_are_refused(fast_scrypt):
    key = crypto.generate_master_key()
    with pytest.raises(KeyCustodyError):
        crypto.backup_master_key(key, "short")
    with pytest.raises(KeyCustodyError):
        crypto.backup_master_key(key, "x" * 11)
    blob = crypto.backup_master_key(key, PASS)
    for wrong in (PASS + " ", PASS.upper(), PASS[:-1], ""):
        with pytest.raises(KeyCustodyError):
            crypto.restore_master_key(blob, wrong)
    assert crypto.restore_master_key(blob, PASS) == key


def test_the_backup_holds_no_plaintext_key_and_uses_a_fresh_salt_and_nonce_each_time(fast_scrypt):
    key = crypto.generate_master_key()
    a, b = crypto.backup_master_key(key, PASS), crypto.backup_master_key(key, PASS)
    assert a != b and base64.b64encode(key) not in a and key.hex().encode() not in a and key not in a
    da, db = json.loads(a), json.loads(b)
    assert da["salt"] != db["salt"] and da["nonce"] != db["nonce"]


def test_the_same_passphrase_typed_in_another_unicode_form_restores(fast_scrypt):                # round 3: was KNOWN_GAP (NFC for both sides)
    """INFO. The passphrase is used as raw UTF-8. A passphrase with an accented letter typed on another system or keyboard (NFC on one, NFD on the
    other) gives a different key, so a recovery on a fresh machine can fail for a passphrase the owner types correctly. NFKC-normalising both
    sides fixes new backups (old ones would need a fallback), or the doc can say 'use ASCII only'."""
    key = crypto.generate_master_key()
    nfc = "pässwörd-for-the-backup"
    nfd = unicodedata.normalize("NFD", nfc)
    assert nfc != nfd
    blob = crypto.backup_master_key(key, nfc)
    assert crypto.restore_master_key(blob, nfc) == key
    assert crypto.restore_master_key(blob, nfd) == key


def test_a_real_cost_backup_round_trips_and_is_what_the_cli_default_makes():
    """One real derivation at the OWASP cost (about 128 MiB)."""
    key = crypto.generate_master_key()
    blob = crypto.backup_master_key(key, PASS)
    d = json.loads(blob)
    assert (d["n"], d["r"], d["p"]) == (2 ** 17, 8, 1)
    assert crypto.restore_master_key(blob, PASS) == key


# ---------------------------------------------------------------------------------------------------------------- blind index
def test_the_blind_index_is_stable_normalised_and_keyed(vault, tmp_path):
    a = vault.blind_index("Alice@Example.com")
    assert a == vault.blind_index("  alice@example.COM \n") and len(a) == 64 and "alice" not in a
    other = Vault.create(tmp_path / "s2" / "keys.json", crypto.generate_master_key())
    assert other.blind_index("alice@example.com") != a
    reopened = Vault.open(vault.path, vault.master_key)
    assert reopened.blind_index("alice@example.com") == a                            # survives a reopen
    vault.new_key_version()
    assert vault.blind_index("alice@example.com") == a                               # and a rotation of the data keys


def test_INFO_the_blind_index_only_trims_and_lowercases_so_unicode_variants_do_not_match(vault):
    """INFO. DATA-4 says trim and lowercase, and the code does exactly that: full-width letters, a Turkish dotted I and NFC/NFD forms index
    differently from the plain ASCII address, so the same mailbox typed differently can be two accounts."""
    base = vault.blind_index("a@example.com")
    assert vault.blind_index("ａ@example.com") != base
    assert vault.blind_index("é@example.com") == vault.blind_index(unicodedata.normalize("NFD", "é@example.com"))          # round 3: NFC first
    assert vault.blind_index("A@EXAMPLE.COM") == base


# ---------------------------------------------------------------------------------------------------------------- the scrubber
@pytest.fixture
def sink():
    buf = io.StringIO()
    logger.remove()
    hid = logger.add(buf, format="{message} | {extra}", level="DEBUG")
    scrubber.install()
    yield buf
    logger.remove(hid)
    logger._core.patcher = None                                                      # round 3: install() refuses a foreign patcher, so reset to none
    logger.add(lambda m: None)


@pytest.mark.parametrize("text,secret", [
    ("contact alice@example.com now", "alice@example.com"), ("a.b+tag@sub.example.co.in", "a.b+tag@sub.example.co.in"),
    ("https://x.io/u?email=bob@example.com&a=1", "bob@example.com"), ("mailto:bob@example.com?subject=hi", "bob@example.com"),
    ("Authorization: Bearer abc.def-ghi_jkl123", "abc.def-ghi_jkl123"), ("authorization: bearer TOKEN123abc", "TOKEN123abc"),
    ("hash " + "ab" * 32, "ab" * 32), ("HASH " + "AB" * 32, "AB" * 32), ("card 4111 1111 1111 1111 ok", "4111 1111 1111 1111"),
    ("card 4111-1111-1111-1111", "4111-1111-1111-1111"), ("378282246310005", "378282246310005"), ("call +91 98765 43210 now", "98765 43210"),
    ("paid pay_Q123abcdef done", "pay_Q123abcdef"), ("order_Hx9aBcDeFg", "order_Hx9aBcDeFg"), ("email=alice@example.com", "alice@example.com"),
    ('{"email": "alice@example.com", "x": 1}', "alice@example.com"), ("{'device_label': 'My Phone', 'a': 1}", "My Phone"),
    ("payment_reference : pay_abc123XYZ789", "pay_abc123XYZ789"), ('device_label="Alice iPhone"', "Alice iPhone"),
])
def test_the_scrubber_redacts_these_shapes(sink, text, secret):
    logger.info(text)
    assert secret not in sink.getvalue() and scrubber.REDACTED in sink.getvalue()


def test_a_message_formatted_with_arguments_and_an_exception_text_are_scrubbed(sink):
    logger.info("signup {} paid {}", "carol@example.com", "pay_ZZ9988aabb")
    try:
        raise ValueError("bad value for dave@example.com")
    except ValueError:
        logger.exception("failed")
    out = sink.getvalue()
    assert "carol@example.com" not in out and "pay_ZZ9988aabb" not in out and "dave@example.com" not in out and "ValueError" in out


def test_extra_values_are_scrubbed_by_key_and_by_content_including_nested_containers(sink):
    logger.bind(email="x", device_label="My Phone", note="ping erin@example.com", nested={"a": ["frank@example.com"]}, payment_reference="pay_QQ112233").info("m")
    out = sink.getvalue()
    for leak in ("erin@example.com", "frank@example.com", "My Phone", "pay_QQ112233"):
        assert leak not in out


def test_a_sink_added_after_install_and_a_json_sink_are_both_covered(sink):
    later, js = io.StringIO(), io.StringIO()
    logger.add(later, format="{message}")
    logger.add(js, serialize=True)
    logger.bind(email="g@example.com").warning("hello g@example.com")
    assert "g@example.com" not in later.getvalue() and "g@example.com" not in js.getvalue() and "[REDACTED]" in js.getvalue()


@pytest.mark.parametrize("text,secret", [
    ("bob%40example.com", "bob%40example.com"), ("user@münchen.de", "user@münchen.de"), ("josé@example.com", "josé@example.com"),
    ('"john doe"@example.com', "john doe"), ("alice&#64;example.com", "alice&#64;example.com"),
])
def test_email_shapes_that_used_to_slip_through_are_now_redacted(sink, text, secret):                      # round 3: was KNOWN_GAP
    """MEDIUM for the first (a URL-encoded address in a logged query string: access logs and redirect URLs carry exactly this) and LOW for the
    rest: the email pattern is ASCII-only, needs a literal '@', and has no quoted local part. Fix: also match `%40` / `&#64;`, use \\w for the
    local part and the domain."""
    logger.info(text)
    assert secret not in sink.getvalue() and "REDACTED" in sink.getvalue()


def test_an_unquoted_device_label_with_spaces_is_redacted_to_the_end_of_the_value(sink):                  # round 3: was KNOWN_GAP
    """LOW-MEDIUM. `device_label=Alice's iPhone 15 Pro` becomes `device_label=[REDACTED] iPhone 15 Pro`: the rest of the label (the part that
    names the device, and often the person) is logged. Values with spaces are only handled when quoted."""
    logger.info("registered device_label=Alice's iPhone 15 Pro today")
    assert "iPhone 15 Pro" not in sink.getvalue() and "Alice's" not in sink.getvalue()


@pytest.mark.parametrize("text,secret", [
    ("token=abcdef123456", "abcdef123456"),                                          # `token=` was not on LEAD's round-3 list (password / passwd / secret)
    ("call +1-415-555-2671", "415-555-2671"), ("(415) 555-2671", "555-2671"), ("+44 20 7946 0958", "7946 0958"),
])
def test_KNOWN_GAP_secret_and_phone_shapes_outside_the_spec_list_are_not_scrubbed(sink, text, secret):
    """INFO. DATA-6 lists emails, phones, bearer tokens, 64-hex hashes, cards and the registered fields. A bare JWT, HTTP Basic credentials,
    `password=` / `token=` pairs and non-Indian phone formats are not on the list and are not redacted. A generic `(password|secret|token|api_key|
    authorization)=value` rule would close most of this."""
    logger.info(text)
    assert secret in sink.getvalue()


@pytest.mark.parametrize("text,secret", [
    ("token eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U", "eyJhbGciOiJIUzI1NiJ9"),
    ("Authorization: Basic dXNlcjpwYXNzd29yZA==", "dXNlcjpwYXNzd29yZA=="), ("password=hunter2", "hunter2"),
])
def test_jwts_basic_credentials_and_password_pairs_are_now_redacted(sink, text, secret):          # round 3: these cases were KNOWN_GAP
    logger.info(text)
    assert secret not in sink.getvalue()


def test_objects_sets_and_exceptions_bound_in_extra_are_now_scrubbed(sink):                    # round 3: was KNOWN_GAP
    """LOW. `_scrub_value` handles str, dict, list and tuple only: a set, a custom object with a repr, a pydantic model or an exception bound as
    extra reaches every sink unscrubbed."""
    class User:
        def __repr__(self):
            return "User(email='obj@example.com')"
    logger.bind(obj=User(), s={"set@example.com"}, exc=ValueError("exc@example.com")).info("x")
    out = sink.getvalue()
    assert "obj@example.com" not in out and "set@example.com" not in out and "exc@example.com" not in out


def test_INFO_a_later_logger_configure_with_another_patcher_silently_switches_the_scrubber_off(sink):
    """INFO. The scrubber is the global loguru patcher; `logger.configure(patcher=...)` anywhere else replaces it with no warning. Nothing in the
    repository does that today (and nothing installs the scrubber yet: wiring is for the API start-up)."""
    logger.configure(patcher=lambda record: None)
    logger.info("leak h@example.com")
    assert "h@example.com" in sink.getvalue()


def test_the_scrubber_never_raises_on_odd_messages(sink):
    for msg in ("", "\x00\x01", "é" * 10_000, "{}", "%s %d", "<red>tag</red>", "a@" * 5000, "4" * 5000, "+" * 5000):
        logger.opt(raw=False).info("{}", msg)
    assert "[REDACTED]" in sink.getvalue() or sink.getvalue()


# ---------------------------------------------------------------------------------------------------------------- round 3: cost of the scrubber
@pytest.mark.parametrize("text", ["a" * 20_000 + "@", "%40" * 8_000, "4" * 20_000, "@" + "a." * 8_000])
def test_scrubbing_a_long_message_takes_a_bounded_time(text):          # round 4: was a strict xfail
    """MEDIUM. The email, URL-encoded-email and digit patterns rescan from every start position: 20 000 characters take 2 to 6 seconds, 50 000
    take about 14 s and 100 000 digits take over a minute (round 2 was already quadratic, about 8 times faster). The scrubber runs inside the
    logging patcher on every record, so one logged request body or URL of that size stalls the thread (a denial of service on attacker-controlled
    text). Fix: scrub only the first N characters of a message or field (for example 8 000) and replace the rest with a marker, and/or bound the
    quantifiers and anchor the patterns."""
    import time
    t = time.perf_counter()
    scrubber.scrub(text)
    assert time.perf_counter() - t < 0.5


# ---------------------------------------------------------------------------------------------------------------- round 4: the cap and the bounds
def test_the_cap_is_in_characters_a_message_of_exactly_the_cap_is_whole_and_one_more_is_cut_with_a_count():
    cap = scrubber.SCRUB_MAX
    assert scrubber.scrub("a b " * (cap // 4)) == "a b " * (cap // 4)                                      # exactly the cap: untouched
    out = scrubber.scrub("a b " * (cap // 4) + "x")                                                         # R23-1c round 5: the cut falls after whitespace, so only "x" is dropped
    assert out.endswith("chars]") and "[TRUNCATED 1 chars]" in out
    uni = scrubber.scrub("é " * (cap // 2 + 5))                                                             # characters, not bytes
    assert "[TRUNCATED" in uni and len(uni) < cap + 40


def test_the_cut_backs_up_to_a_separator_and_the_dropped_count_is_exact():
    text = ("word " * 2000) + "tail"                                                                       # 10 004 characters
    out = scrubber.scrub(text)
    head, _, rest = out.partition("[TRUNCATED ")
    assert rest.endswith(" chars]") and len(head) + int(rest.split()[0]) == len(text) and head.rstrip().endswith("word") and len(head) <= scrubber.SCRUB_MAX     # R23-1c round 5: the cut after whitespace keeps it


def test_worst_case_inputs_inside_the_cap_are_fast():
    import time
    for t in ("a" * 7990 + "@", "%40" * 2660, "4" * 8000, "@" + "a." * 3990, "Bearer " + "a" * 7990, "x@" * 4000, "1 " * 4000):
        a = time.perf_counter()
        scrubber.scrub(t)
        assert time.perf_counter() - a < 0.25, t[:20]


def test_a_bearer_token_up_to_the_cap_is_redacted_whole_and_beyond_it_nothing_of_it_is_logged(sink):
    logger.info("Authorization: Bearer " + "A" * 7900)
    assert "AAAA" not in sink.getvalue()
    logger.info("Authorization: Bearer " + "A" * 20000)
    assert "AAAA" not in sink.getvalue() and "TRUNCATED" in sink.getvalue()


def test_a_long_extra_value_and_a_long_exception_are_capped_too(sink):
    logger.bind(note="n@example.com " + "z " * 20000).info("x")
    try:
        raise ValueError("boom " * 5000)
    except ValueError:
        logger.exception("failed")
    out = sink.getvalue()
    assert out.count("TRUNCATED") >= 2 and "n@example.com" not in out and len(out) < 40_000


def test_a_local_part_longer_than_64_characters_is_redacted_whole():          # R23-1c: was KNOWN_GAP
    """LOW. The bound {1,64} on the local part means that a longer local part (invalid as an address, but logged as typed) keeps its first characters
    visible: the match starts 64 characters before the '@'."""
    out = scrubber.scrub("mail " + "L" * 100 + "@example.com")
    assert "L" not in out.replace("[REDACTED]", "") and "[REDACTED]" in out and out.startswith("mail ")


def test_a_cut_inside_a_long_unbroken_string_leaves_no_fragment_of_an_address():          # R23-1c: was KNOWN_GAP
    """LOW. The cut backs up to a separator only within 300 characters; with none there it falls on the cap and the kept part can end inside a
    local part: `alice.verylongl` stays visible while the '@' and the rest are dropped."""
    out = scrubber.scrub("x" * 7985 + "alice.verylonglocalpart@example.com more")
    assert "alice" not in out and "[TRUNCATED" in out and "@" not in out


def test_a_long_traceback_keeps_its_last_line_the_exception_message(sink):          # R23-1c: was KNOWN_GAP
    """LOW (operational). Only the head of a text is kept, so a traceback over 8000 characters (about 150 frames, or a deep recursion) is cut before the
    line that says what went wrong. Keeping the head and the tail (each scrubbed) and dropping the middle would keep both."""
    tb = "Traceback (most recent call last):\n" + '  File "x.py", line 1, in f\n    call()\n' * 400 + "ValueError: the real error"
    out = scrubber.scrub_exception(tb)
    assert "[TRUNCATED" in out and "the real error" in out and len(out) <= 8200
