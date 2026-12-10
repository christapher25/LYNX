"""R23-1a round 3 (TESTER's findings, LEAD's list): the key store is backed up and restored, the scrubber catches more forms, and the custody
checks are tighter. Existing tests adjusted: the log fixture calls scrubber.uninstall() (install() now refuses a foreign patcher)."""
import base64
import json
import unicodedata
from pathlib import Path

import pytest
from loguru import logger

from api.privacy import __main__ as cli
from api.privacy import crypto, records, scrubber

PW = "a long passphrase for the test"
ROOT = Path(__file__).resolve().parents[1]


def setup_cli(tmp_path, monkeypatch):
    monkeypatch.setenv("LYNX_BACKUP_PASSPHRASE", PW)
    keyfile, store = tmp_path / "keys" / "m.key", tmp_path / "store" / "ks.json"
    base = ["--master-key-file", str(keyfile), "--key-store", str(store)]
    assert cli.main([*base, "init"]) == 0
    return base, keyfile, store


# ---------------------------------------------------------------------------------------------------------------- MEDIUM-1
def test_backup_store_copies_the_wrapped_key_store_and_never_overwrites(tmp_path, monkeypatch):
    base, keyfile, store = setup_cli(tmp_path, monkeypatch)
    out = tmp_path / "off" / "store.bak"
    assert cli.main([*base, "backup-store", "--out", str(out)]) == 0
    assert out.read_bytes() == store.read_bytes()
    assert cli.main([*base, "backup-store", "--out", str(out)]) != 0                      # "xb": an existing backup is never overwritten


def test_backup_store_and_restore_store_refuse_a_path_inside_any_git_checkout(tmp_path, monkeypatch):
    base, keyfile, store = setup_cli(tmp_path, monkeypatch)
    other = tmp_path / "other_checkout"
    (other / ".git").mkdir(parents=True)
    assert cli.main([*base, "backup-store", "--out", str(other / "sub" / "store.bak")]) != 0 and not (other / "sub").exists()
    good = tmp_path / "off" / "store.bak"
    assert cli.main([*base, "backup-store", "--out", str(good)]) == 0
    assert cli.main([*base, "restore-store", "--backup", str(good), "--out", str(other / "ks.json")]) != 0 and not (other / "ks.json").exists()


def test_restore_store_writes_a_new_store_file_and_refuses_an_existing_one(tmp_path, monkeypatch):
    base, keyfile, store = setup_cli(tmp_path, monkeypatch)
    bak = tmp_path / "off" / "s.bak"
    assert cli.main([*base, "backup-store", "--out", str(bak)]) == 0
    out = tmp_path / "restored" / "ks.json"
    assert cli.main([*base, "restore-store", "--backup", str(bak), "--out", str(out)]) == 0 and out.read_bytes() == bak.read_bytes()
    assert cli.main([*base, "restore-store", "--backup", str(bak), "--out", str(out)]) != 0


def test_a_stale_store_copy_cannot_read_values_written_after_a_rotation_and_names_the_unknown_key(tmp_path, monkeypatch):
    base, keyfile, store = setup_cli(tmp_path, monkeypatch)
    rows = tmp_path / "rows.json"
    vault = crypto.Vault.open(store, crypto.load_master_key(file=keyfile))
    records.EncryptedRecords(vault, rows).put("u1", email="a@b.com", payment_reference="p", device_label="d")
    stale = tmp_path / "off" / "stale.bak"
    assert cli.main([*base, "backup-store", "--out", str(stale)]) == 0                    # backed up BEFORE the rotation
    assert cli.main([*base, "rotate", "--new-key", "--records", str(rows)]) == 0
    stale_vault = crypto.Vault.open(stale, crypto.load_master_key(file=keyfile))
    with pytest.raises(crypto.DecryptionError, match="k2"):
        records.EncryptedRecords(stale_vault, rows).get("u1")


def test_the_full_drill_with_a_store_backup_after_rotation(tmp_path, monkeypatch):
    base, keyfile, store = setup_cli(tmp_path, monkeypatch)
    rows, mbak, sbak1, sbak2 = tmp_path / "rows.json", tmp_path / "off" / "m.bak", tmp_path / "off" / "s1.bak", tmp_path / "off" / "s2.bak"
    vault = crypto.Vault.open(store, crypto.load_master_key(file=keyfile))
    records.EncryptedRecords(vault, rows).put("u1", email="a@b.com", payment_reference="p1", device_label="d1")
    assert cli.main([*base, "backup", "--out", str(mbak)]) == 0 and cli.main([*base, "backup-store", "--out", str(sbak1)]) == 0
    assert cli.main([*base, "rotate", "--new-key", "--records", str(rows)]) == 0
    assert cli.main([*base, "backup-store", "--out", str(sbak2)]) == 0
    keyfile.unlink()
    store.unlink()
    assert cli.main([*base, "restore", "--backup", str(mbak), "--out", str(keyfile)]) == 0
    assert cli.main([*base, "restore-store", "--backup", str(sbak2), "--out", str(store)]) == 0
    assert cli.main([*base, "verify", "--records", str(rows)]) == 0
    assert cli.main([*base, "retire", "k1", "--records", str(rows)]) == 0


def test_key_recovery_says_to_back_up_the_store_after_every_init_or_rotation():
    text = (ROOT / "docs" / "security" / "KEY_RECOVERY.md").read_text(encoding="utf-8")
    assert "backup-store" in text and "restore-store" in text and "every init and every rotation" in text.lower()


# ---------------------------------------------------------------------------------------------------------------- LOWs: custody
def test_inside_any_git_checkout_means_any_parent_with_a_dot_git(tmp_path):
    other = tmp_path / "elsewhere"
    other.mkdir()
    (other / ".git").write_text("gitdir: x")                                         # a worktree's .git FILE counts
    assert crypto._inside_repo(other / "a" / "b" / "key") is True
    assert crypto._inside_repo(tmp_path / "plain" / "key") is False
    with pytest.raises(crypto.KeyCustodyError):
        crypto.write_master_key_file(other / "m.key", bytes(32))
    with pytest.raises(crypto.KeyCustodyError):
        crypto.Vault.create(other / "ks.json", bytes(32))


_REAL_BLOB = crypto.backup_master_key(bytes(32), PW)                                  # a real cost: only the changed field is out of range


def _blob(**over):
    d = json.loads(_REAL_BLOB)
    d.update(over)
    return json.dumps(d).encode()


@pytest.mark.parametrize("over", [dict(n=float("inf")), dict(n=float("nan")), dict(r=float("inf")), dict(p=float("inf")), dict(n=10 ** 400),
                                  dict(n="x"), dict(n=2 ** 19), dict(p=2), dict(r=16), dict(p=0)])
def test_a_non_finite_huge_or_out_of_range_scrypt_parameter_gives_key_custody_error(over):
    with pytest.raises(crypto.KeyCustodyError):
        crypto.restore_master_key(_blob(**over), PW)


def test_restore_accepts_n_up_to_2_pow_18_and_p_equal_1_only():
    assert crypto.MAX_SCRYPT_N == 2 ** 18
    blob = crypto.backup_master_key(bytes(range(32)), PW)
    assert crypto.restore_master_key(blob, PW) == bytes(range(32))


def test_a_vault_refuses_a_store_whose_active_key_is_not_among_its_keys(tmp_path):
    v = crypto.Vault.create(tmp_path / "ks.json", bytes(32))
    doc = json.loads((tmp_path / "ks.json").read_text())
    doc["active"] = "k9"
    (tmp_path / "ks.json").write_text(json.dumps(doc))
    with pytest.raises(crypto.KeyCustodyError):
        crypto.Vault.open(tmp_path / "ks.json", bytes(32))


def test_a_new_key_version_never_overwrites_an_existing_key(tmp_path):
    v = crypto.Vault.create(tmp_path / "ks.json", bytes(32))
    v.new_key_version()
    before = dict(v._data_keys)
    doc = json.loads((tmp_path / "ks.json").read_text())
    doc["highest"] = 1                                                                # a damaged counter on disk would reuse "k2" (R23-1b: changes are made on the file as it is now, so the damage is put there)
    (tmp_path / "ks.json").write_text(json.dumps(doc))
    with pytest.raises(crypto.KeyCustodyError):
        v.new_key_version()
    assert v._data_keys == before


# ---------------------------------------------------------------------------------------------------------------- INFO: NFC
def test_the_passphrase_and_the_email_are_nfc_normalised():
    nfd, nfc = unicodedata.normalize("NFD", "pässphrase-é-long"), unicodedata.normalize("NFC", "pässphrase-é-long")
    assert nfd != nfc
    blob = crypto.backup_master_key(bytes(range(32)), nfd, scrypt_n=2 ** 17)
    assert crypto.restore_master_key(blob, nfc) == bytes(range(32))
    v = crypto.Vault.create(Path(__import__("tempfile").mkdtemp()) / "ks.json", bytes(32))
    assert v.blind_index("émile@example.com") == v.blind_index("émile@example.com")


# ---------------------------------------------------------------------------------------------------------------- MEDIUM-2: the scrubber
@pytest.mark.parametrize("text,secret", [
    ("mail a.b%40example.com now", "a.b"), ("mail A.B%40EXAMPLE.COM now", "A.B"), ("mail a%2540x", None),
    ("mail asha&#64;example.com now", "asha"), ("mail asha&commat;example.com now", "asha"), ("mail asha&#x40;example.com now", "asha"),
    ("mail josé@example.com now", "josé"), ("mail user@münchen.de now", "münchen"), ("mail 用户@例え.jp now", "用户"),
    ('mail "john doe"@example.com now', "john doe"), ('mail "a@b"@example.com now', "a@b"),
])
def test_encoded_unicode_and_quoted_emails_are_redacted(text, secret):
    out = scrubber.scrub(text)
    if secret is not None:
        assert secret not in out and "REDACTED" in out, out
    assert "mail" in out


def test_ordinary_text_with_percent_and_ampersands_is_left_alone():
    plain = "rate 40% & growth &amp; 50%40 items"
    assert scrubber.scrub(plain) == plain


@pytest.mark.parametrize("text,gone,kept", [
    ("email=asha rao smith, next=1", "asha rao smith", "next=1"), ("device_label=Asha Pixel 8 Pro;x=1", "Asha Pixel 8 Pro", "x=1"),
    ("payment_reference=zz 12 34}", "zz 12 34", "}"), ("device_label=my phone & more", "my phone", "more"), ("email=first last\nnext line", "first last", "next line"),
])
def test_an_unquoted_registered_field_value_is_redacted_to_the_end_of_the_value(text, gone, kept):
    out = scrubber.scrub(text)
    assert all(word not in out for word in gone.split()) and kept in out and "REDACTED" in out, out          # every word of the value, not just the first


class Thing:
    def __repr__(self):
        return "Thing(email=asha@example.com, phone=9876543210)"


def test_extra_values_of_any_type_are_scrubbed_through_repr():
    assert "asha@example.com" not in str(scrubber._scrub_value("note", Thing()))
    assert scrubber._scrub_value("note", 9876543210) != 9876543210                     # a phone number held as an int
    assert scrubber._scrub_value("n", 5) == 5 and scrubber._scrub_value("f", 0.25) == 0.25 and scrubber._scrub_value("x", None) is None


@pytest.mark.parametrize("text,secret", [
    ("token eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjMifQ.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c here", "eyJhbGciOiJIUzI1NiJ9"),
    ("Authorization: Basic dXNlcjpwYXNzd29yZA== sent", "dXNlcjpwYXNzd29yZA"), ("authorization: basic dXNlcjpwYXNz", "dXNlcjpwYXNz"),
    ("password=hunter2hunter2 ok", "hunter2hunter2"), ("passwd=abc123xyz ok", "abc123xyz"), ("secret=s3cr3tvalue ok", "s3cr3tvalue"),
    ('{"password": "p w d"}', "p w d"),
])
def test_jwts_basic_auth_and_password_like_values_are_redacted(text, secret):
    out = scrubber.scrub(text)
    assert secret not in out and "REDACTED" in out, out


def test_install_refuses_when_another_patcher_is_already_configured_and_is_idempotent_for_its_own():
    scrubber.uninstall()
    scrubber.install()
    scrubber.install()                                                                # ours again: fine
    scrubber.uninstall()
    logger.configure(patcher=lambda record: None)
    try:
        with pytest.raises(RuntimeError, match="patcher"):
            scrubber.install()
    finally:
        logger._core.patcher = None


def test_a_costly_but_in_old_range_p_is_refused_before_any_derivation():
    import time
    t0 = time.time()
    with pytest.raises(crypto.KeyCustodyError):
        crypto.restore_master_key(_blob(p=4, n=2 ** 18), PW)                            # would take seconds and 1 GiB if it were derived
    assert time.time() - t0 < 0.5


# ---------------------------------------------------------------------------------------------------------------- LEAD's INFOs after the security review
def test_loguru_still_has_the_core_patcher_attribute_that_the_install_guard_reads():
    assert hasattr(logger._core, "patcher")


def test_install_fails_loudly_if_loguru_no_longer_has_a_core_patcher_attribute(monkeypatch):
    class Core:
        pass

    class FakeLogger:
        _core = Core()

        def configure(self, **kw):
            raise AssertionError("must not configure when the guard cannot be read")
    monkeypatch.setattr(scrubber, "logger", FakeLogger())
    with pytest.raises(RuntimeError, match="patcher"):
        scrubber.install()


def test_key_recovery_says_to_run_status_after_restore_store():
    text = (ROOT / "docs" / "security" / "KEY_RECOVERY.md").read_text(encoding="utf-8")
    after = text.split("restore-store", 1)[1]
    assert "status" in after and "opens" in after


def test_a_stored_value_with_changed_spare_base64_bits_is_refused_not_decrypted(tmp_path):
    """The unpadded base64url form has spare bits in its last character; changing only those decodes to the same bytes, so a flipped bit used to
    decrypt (found as a rare failure of the tester's every-byte test). Only the canonical encoding is accepted."""
    v = crypto.Vault.create(tmp_path / "ks.json", bytes(32))
    for i in range(200):
        stored = v.encrypt("email", f"user{i}@example.com")
        head, last = stored[:-1], stored[-1]
        alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
        for c in alphabet:
            if c != last and crypto._unb64(head + c) == crypto._unb64(stored):      # same bytes, different text
                with pytest.raises(crypto.DecryptionError):
                    v.decrypt("email", head + c)
                return
    pytest.fail("no spare-bit variant found in 200 values (the ciphertext length leaves no spare bits?)")


# ---------------------------------------------------------------------------------------------------------------- round 4: bounded cost (TESTER MEDIUM)
def test_a_secret_after_the_cap_never_appears_in_the_output():
    secret = "late.person@example.com"
    out = scrubber.scrub("x " * 4500 + secret + " tail")
    assert secret not in out and "late.person" not in out and "[TRUNCATED" in out


def test_a_secret_split_by_the_cut_leaves_no_half_secret():
    cap = scrubber.SCRUB_MAX
    out = scrubber.scrub("a " * ((cap - 10) // 2) + "half.person@example.com" + "z" * 5000)
    assert "half.person" not in out and "half.pers" not in out


def test_a_short_text_is_untouched_by_the_cap():
    assert scrubber.scrub("hello a@example.com") == "hello [REDACTED]" and "TRUNCATED" not in scrubber.scrub("x" * scrubber.SCRUB_MAX)


def test_the_marker_counts_the_dropped_characters():
    out = scrubber.scrub("ab " * ((scrubber.SCRUB_MAX + 123) // 3 + 1))
    n = int(out.rsplit("[TRUNCATED ", 1)[1].split(" ")[0])
    assert 123 <= n <= 123 + 300 and len(out) < scrubber.SCRUB_MAX + 60


def test_exception_text_and_extra_values_are_capped_too(sink_buf):
    from loguru import logger
    big = "q" * 50_000 + "tail.secret@example.com"
    try:
        raise ValueError(big)
    except ValueError:
        logger.bind(blob=big).exception("boom")
    out = sink_buf.getvalue()
    assert "tail.secret" not in out and out.count("[TRUNCATED") >= 2 and len(out) < 40_000


@pytest.fixture
def sink_buf():
    import io
    from loguru import logger
    buf = io.StringIO()
    logger.remove()
    hid = logger.add(buf, format="{message} | {extra}", level="DEBUG")
    scrubber.install()
    yield buf
    logger.remove(hid)
    scrubber.uninstall()
    logger.add(lambda m: None)


@pytest.mark.parametrize("text", ["a" * 100_000 + "@", "%40" * 40_000, "4" * 100_000, "@" + "a." * 40_000, "Bearer " + "a" * 100_000,
                                  "eyJ" + "a" * 100_000, "basic " + "a" * 100_000],
                         ids=["at", "pct40", "digits", "dots", "bearer", "jwt", "basic"])
def test_every_pattern_is_linear_on_hundred_thousand_characters_when_called_through_the_cap_or_directly(text):
    import time
    t = time.perf_counter()
    scrubber.scrub(text)
    assert time.perf_counter() - t < 0.5
    t = time.perf_counter()
    for rx in (scrubber._EMAIL, scrubber._JWT, scrubber._BEARER, scrubber._URL_CRED, scrubber._BARE_CRED, scrubber._NAMED_SECRET, scrubber._URL_SECRET_QS, scrubber._CARD, scrubber._PHONE, scrubber._HEX64):
        rx.sub("x", text[:scrubber.SCRUB_MAX])
    assert time.perf_counter() - t < 1.0


@pytest.mark.parametrize("make", [lambda t: "Bearer " + t, lambda t: "eyJ" + t + ".abcdef." + t[:50], lambda t: "Basic " + t], ids=["bearer", "jwt", "basic"])
def test_a_token_longer_than_4096_inside_the_cap_is_redacted_whole(make):
    token = "".join(f"{i:04x}" for i in range(1375))[:5500]                          # 5500 distinct-looking characters, no separators
    out = scrubber.scrub("note " + make(token) + " end")
    assert all(token[i:i + 12] not in out for i in range(0, 5400, 12))
    assert "[REDACTED]" in out and out.rstrip().endswith("end")
