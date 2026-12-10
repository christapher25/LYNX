"""TESTER edge cases for R23-1b (user store, crypto-shred, purge, vault locking, 500 body, static scans). SQLite in memory and temp folders only."""
import contextlib
import importlib.util
import json
import os
import sys
import time
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select, text

ROOT = Path(__file__).resolve().parents[1]


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


B = _load("r231b_tester_base", "tests/test_R23-1b_userstore.py")
ST = _load("r231b_tester_static", "tests/test_R23-1b_static.py")
U, crypto, config = B.U, B.crypto, B.config
EMAIL, DEVICE, PAYREF, NOW = B.EMAIL, B.DEVICE, B.PAYREF, B.NOW
engine, vault, clock, store, seven_years, user = B.engine, B.vault, B.clock, B.store, B.seven_years, B.user
cells = B.cells


def all_text(engine):
    return "\n".join(cells(engine))


# ------------------------------------------------------------------------------------------------------------------ deletion
def test_after_deletion_no_table_holds_a_personal_value_or_a_ciphertext_of_one(engine, vault, store, user, seven_years):
    with engine.connect() as c:
        before = {t.name: [tuple(r) for r in c.execute(select(t))] for t in U.Base.metadata.sorted_tables}
    em, dev, pay = (before["app_user"][0][i] for i in (1, 3, 4))
    idx = before["app_user"][0][2]
    store.delete_user(user)
    blob = all_text(engine)
    for secret in (EMAIL, EMAIL.lower(), DEVICE, PAYREF, em, dev, pay, idx):
        assert secret not in blob, secret[:12]
    assert not engine.connect().execute(select(U.AppUser)).first()
    assert not engine.connect().execute(select(U.ConsentRecord)).first()


def test_after_deletion_the_key_store_file_has_no_trace_of_the_user_key_and_an_old_dump_is_unreadable(tmp_path, engine, vault, store, user, seven_years):
    kfile = vault.path
    before_doc = json.loads(kfile.read_text(encoding="utf-8"))
    assert user in before_doc["users"]
    dump_email = engine.connect().execute(select(U.AppUser.email)).scalar()
    store.delete_user(user)
    after = kfile.read_text(encoding="utf-8")
    assert user not in after and "users" not in json.loads(after)
    assert not list(kfile.parent.glob("*.tmp")) and not list(kfile.parent.glob("*.lock"))
    fresh = crypto.Vault.open(kfile, vault.master_key)                  # a new handle from the file: nothing in memory to help
    with pytest.raises(crypto.DecryptionError):
        fresh.decrypt_for(user, "email", dump_email)


def test_the_retained_payment_reference_is_readable_but_not_under_the_users_key_and_the_export_is_gone(engine, vault, store, user, seven_years):
    store.delete_user(user)
    assert store.retained(user)["payment_reference"] == PAYREF
    with pytest.raises(U.UserNotFound):
        store.export_user(user)
    rec = engine.connect().execute(select(U.AccountingRecord.value).where(U.AccountingRecord.kind == "payment_reference")).scalar()
    assert not crypto.Vault.key_id_of(rec).startswith("u")


def test_deleting_twice_raises_not_found_and_changes_nothing(engine, vault, store, user, seven_years):
    store.delete_user(user)
    n = len(cells(engine))
    with pytest.raises(U.UserNotFound):
        store.delete_user(user)
    assert len(cells(engine)) == n


def test_no_payment_reference_and_no_consent_leaves_no_accounting_rows(engine, vault, store, seven_years):
    uid = store.create_user("b@example.com", "dev")
    store.delete_user(uid)
    assert not engine.connect().execute(select(U.AccountingRecord)).first()
    assert [e for e in cells(engine, "account_event") if e == "deleted"]


def test_deletion_events_hold_no_personal_value(engine, vault, store, user, seven_years):
    store.request_deletion(user)
    store.delete_user(user)
    blob = all_text(engine)
    assert "Asha" not in blob and "Pixel" not in blob and "@" not in blob


def test_a_failed_database_commit_keeps_the_user_and_the_key(engine, vault, store, user, seven_years, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("db down")
    from sqlalchemy.orm import Session
    monkeypatch.setattr(Session, "flush", boom)
    with pytest.raises(RuntimeError):
        store.delete_user(user)
    monkeypatch.undo()
    assert vault.has_user_key(user) and store.export_user(user)["user"]["email"] == EMAIL.strip()


# ------------------------------------------------------------------------------------------------------------------ purge boundaries
D30 = timedelta(days=30)


def test_an_account_is_purged_at_exactly_30_days_and_kept_one_second_before(engine, vault, store, clock, user, seven_years, tmp_path):
    store.request_deletion(user)
    r = store.purge(log_dir=tmp_path, now=clock.now + D30 - timedelta(seconds=1))
    assert r["accounts"] == 0 and store.export_user(user)
    r = store.purge(log_dir=tmp_path, now=clock.now + D30)
    assert r["accounts"] == 1
    with pytest.raises(U.UserNotFound):
        store.export_user(user)


def test_asking_for_deletion_again_does_not_restart_the_clock(engine, vault, store, clock, user, seven_years, tmp_path):
    store.request_deletion(user)
    clock.now += timedelta(days=20)
    store.request_deletion(user)
    assert store.purge(log_dir=tmp_path, now=NOW + D30)["accounts"] == 1


def test_a_user_who_never_asked_is_never_purged_however_old(engine, vault, store, user, seven_years, tmp_path):
    assert store.purge(log_dir=tmp_path, now=NOW + timedelta(days=36500))["accounts"] == 0


def _log(d, name, age_days, now):
    p = d / name
    p.write_text("x", encoding="utf-8")
    t = (now - timedelta(days=age_days)).timestamp()
    os.utime(p, (t, t))
    return p


def test_log_files_exactly_90_days_old_are_kept_older_are_removed(engine, vault, store, seven_years, tmp_path):
    keep = _log(tmp_path, "a.log", 90, NOW)
    gone = _log(tmp_path, "b.log", 90.01, NOW)
    fresh = _log(tmp_path, "c.log.1", 89, NOW)
    other = _log(tmp_path, "d.txt", 400, NOW)
    gz = _log(tmp_path, "e.log.gz", 400, NOW)
    r = store.purge(log_dir=tmp_path, now=NOW)
    assert keep.exists() and fresh.exists() and other.exists() and gz.exists() and not gone.exists() and r["logs"] == 1


def test_the_log_purge_does_not_descend_into_subfolders_or_follow_links(engine, vault, store, seven_years, tmp_path):
    sub = tmp_path / "sub"
    sub.mkdir()
    deep = _log(sub, "x.log", 400, NOW)
    outside = tmp_path.parent / (tmp_path.name + "_out")
    outside.mkdir()
    target = _log(outside, "t.log", 400, NOW)
    link = tmp_path / "ln.log"
    try:
        os.symlink(target, link)
    except OSError:
        pytest.skip("symlinks not permitted here")
    store.purge(log_dir=tmp_path, now=NOW)
    assert deep.exists() and target.exists()


def test_the_log_directory_must_exist_not_be_a_file_and_not_be_the_repo_data_folder(engine, vault, store, seven_years, tmp_path):
    with pytest.raises(U.PurgeRefused):
        store.purge(log_dir=tmp_path / "missing", now=NOW)
    f = tmp_path / "f"
    f.write_text("x")
    with pytest.raises(U.PurgeRefused):
        store.purge(log_dir=f, now=NOW)
    for sub in ("", "raw"):
        d = ROOT / "data" / sub
        if d.is_dir():
            with pytest.raises(U.PurgeRefused):
                store.purge(log_dir=d, now=NOW)


def test_a_refused_purge_does_nothing_at_all(engine, vault, store, user, tmp_path, monkeypatch):
    monkeypatch.setenv("LYNX_ENV", "production")
    monkeypatch.delenv("ACCOUNTING_RETENTION_YEARS", raising=False)
    store.request_deletion(user)
    old = _log(tmp_path, "z.log", 400, NOW)
    with pytest.raises(U.RetentionNotConfigured) as e:
        store.purge(log_dir=tmp_path, now=NOW + timedelta(days=400))
    assert "ACCOUNTING_RETENTION_YEARS" in str(e.value) and old.exists() and store.export_user(user)


@pytest.mark.parametrize("env", ["production", "PRODUCTION", " Production "])
def test_production_in_any_case_with_retention_unset_refuses(engine, vault, store, tmp_path, monkeypatch, env):
    monkeypatch.setenv("LYNX_ENV", env)
    monkeypatch.delenv("ACCOUNTING_RETENTION_YEARS", raising=False)
    with pytest.raises(U.RetentionNotConfigured):
        store.purge(log_dir=tmp_path, now=NOW)


@pytest.mark.parametrize("val", ["", "   ", "\t"])
def test_a_blank_retention_is_unset_not_zero(monkeypatch, val):
    monkeypatch.setenv("ACCOUNTING_RETENTION_YEARS", val)
    assert config.ACCOUNTING_RETENTION_YEARS is None


@pytest.mark.parametrize("val", ["0", "-1", "51", "7.0", "+7", "7y", "seven", "٧", "1e1", "0x7", "007x"])
def test_a_bad_retention_raises_and_names_only_the_variable(monkeypatch, val):
    monkeypatch.setenv("ACCOUNTING_RETENTION_YEARS", val)
    with pytest.raises(RuntimeError) as e:
        config.ACCOUNTING_RETENTION_YEARS
    assert str(e.value) == "ACCOUNTING_RETENTION_YEARS must be a whole number of years from 1 to 50"


@pytest.mark.parametrize("val,n", [("1", 1), ("50", 50), (" 7 ", 7), ("007", 7)])
def test_good_retention_values(monkeypatch, val, n):
    monkeypatch.setenv("ACCOUNTING_RETENTION_YEARS", val)
    assert config.ACCOUNTING_RETENTION_YEARS == n


def test_development_with_retention_unset_purges_but_keeps_null_retained_rows_forever(engine, vault, store, user, tmp_path, monkeypatch):
    monkeypatch.delenv("ACCOUNTING_RETENTION_YEARS", raising=False)
    monkeypatch.delenv("LYNX_ENV", raising=False)
    store.delete_user(user)
    r = store.purge(log_dir=tmp_path, now=NOW + timedelta(days=36500))
    assert r["accounting"] == 0 and r["accounting_unset"] == 2
    assert engine.connect().execute(select(U.AccountingRecord).where(U.AccountingRecord.retained_until.is_(None))).first()


def test_accounting_rows_are_removed_at_retained_until_and_not_a_second_before(engine, vault, store, user, seven_years, tmp_path):
    store.delete_user(user)
    until = U._add_years(NOW, 7)
    assert store.purge(log_dir=tmp_path, now=until - timedelta(seconds=1))["accounting"] == 0
    assert store.purge(log_dir=tmp_path, now=until)["accounting"] == 2
    assert not engine.connect().execute(select(U.AccountingRecord)).first()
    assert engine.connect().execute(select(U.AccountEvent).where(U.AccountEvent.event == "deleted")).first()      # the audit trail survives


def test_a_29_february_deletion_gets_a_valid_retained_until(engine, vault, store, clock, user, seven_years):
    clock.now = U.datetime(2028, 2, 29, 12, tzinfo=U.UTC)
    store.delete_user(user, now=clock.now)
    got = U.as_utc(engine.connect().execute(select(U.AccountingRecord.retained_until)).scalars().first())
    assert got == U.datetime(2035, 3, 1, 12, tzinfo=U.UTC)


def test_naive_and_aware_datetimes_from_the_database_compare_correctly(engine, vault, store, user, seven_years, tmp_path):
    store.request_deletion(user)                       # SQLite hands back naive values
    r = store.purge(log_dir=tmp_path, now=NOW.replace(tzinfo=None) + D30)       # a naive `now` is read as UTC
    assert r["accounts"] == 1


# ------------------------------------------------------------------------------------------------------------------ orphan keys
def test_an_in_flight_create_key_without_a_row_or_event_survives_the_purge(engine, vault, store, seven_years, tmp_path):
    uid = "11111111-2222-4333-8444-555555555555"
    vault.create_user_key(uid)
    r = store.purge(log_dir=tmp_path, now=NOW)
    assert r["orphan_keys"] == 0 and vault.has_user_key(uid)


def test_a_key_with_a_deleted_event_and_no_row_is_shredded_by_the_purge(engine, vault, store, user, seven_years, tmp_path, monkeypatch):
    real = vault.delete_user_key
    monkeypatch.setattr(vault, "delete_user_key", lambda uid: (_ for _ in ()).throw(OSError("disk")))
    with pytest.raises(U.KeyShredFailed):
        store.delete_user(user)
    monkeypatch.setattr(vault, "delete_user_key", real)
    assert vault.has_user_key(user)
    r = store.purge(log_dir=tmp_path, now=NOW)
    assert r["orphan_keys"] == 1 and not vault.has_user_key(user)


def test_a_deleted_event_for_another_user_does_not_shred_a_live_or_in_flight_key(engine, vault, store, user, seven_years, tmp_path):
    other = store.create_user("o@example.com", "dev")
    store.delete_user(other)
    flight = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
    vault.create_user_key(flight)
    r = store.purge(log_dir=tmp_path, now=NOW)
    assert vault.has_user_key(user) and vault.has_user_key(flight) and r["orphan_keys"] == 0


def test_a_live_user_with_a_forged_deleted_event_is_not_shredded_while_the_row_exists(engine, vault, store, user, seven_years, tmp_path):
    with U.Session(engine) as s, s.begin():
        s.add(U.AccountEvent(user_id=user, event="deleted", actor="x", at=NOW))
    store.purge(log_dir=tmp_path, now=NOW)
    assert vault.has_user_key(user) and store.export_user(user)


def test_a_failed_create_removes_its_key(engine, vault, store, seven_years, monkeypatch):
    store.create_user(EMAIL, DEVICE)
    with pytest.raises(U.DuplicateEmail):
        store.create_user(EMAIL, DEVICE)
    assert len(vault.user_ids()) == 1


def test_a_concurrent_duplicate_integrity_error_removes_the_key_and_says_duplicate(engine, vault, store, seven_years, monkeypatch):
    store.create_user(EMAIL, DEVICE)
    monkeypatch.setattr(vault, "blind_index", lambda e: "x" * 64 if False else crypto.Vault.blind_index(vault, EMAIL) if False else vault.__class__.blind_index(vault, EMAIL))
    calls = {"n": 0}
    real = U.Session.execute

    def fake(self, stmt, *a, **k):
        if "email_idx" in str(stmt) and calls["n"] == 0:          # the pre-check races: it sees no row
            calls["n"] += 1

            class R:
                def first(self_):
                    return None
            return R()
        return real(self, stmt, *a, **k)
    monkeypatch.setattr(U.Session, "execute", fake)
    with pytest.raises(U.DuplicateEmail):
        store.create_user(EMAIL, "other")
    monkeypatch.undo()
    assert len(vault.user_ids()) == 1


# ------------------------------------------------------------------------------------------------------------------ concurrent vault handles
@pytest.fixture
def fast(monkeypatch):
    monkeypatch.setattr(crypto, "LOCK_TIMEOUT", 0.3)


def test_a_live_lock_times_out_with_a_plain_error_and_is_left_in_place(vault, fast):
    lock = vault.path.with_suffix(vault.path.suffix + ".lock")
    lock.write_text("")
    with pytest.raises(crypto.KeyCustodyError):
        vault.create_user_key("11111111-2222-4333-8444-555555555555")
    assert lock.exists()
    assert not vault.has_user_key("11111111-2222-4333-8444-555555555555")


def test_a_lock_older_than_60_seconds_is_broken_and_the_change_goes_through(vault, fast):
    lock = vault.path.with_suffix(vault.path.suffix + ".lock")
    lock.write_text("")
    old = time.time() - 61
    os.utime(lock, (old, old))
    vault.create_user_key("11111111-2222-4333-8444-555555555555")
    assert vault.has_user_key("11111111-2222-4333-8444-555555555555") and not lock.exists()


def test_a_lock_59_seconds_old_is_still_respected(vault, fast):
    lock = vault.path.with_suffix(vault.path.suffix + ".lock")
    lock.write_text("")
    t = time.time() - 50
    os.utime(lock, (t, t))
    with pytest.raises(crypto.KeyCustodyError):
        vault.create_user_key("11111111-2222-4333-8444-555555555555")


def test_a_windows_permission_error_when_taking_the_lock_is_retried_then_succeeds(vault, fast, monkeypatch):
    real = os.open
    n = {"i": 0}

    def flaky(path, flags, *a, **k):
        if str(path).endswith(".lock") and n["i"] < 3:
            n["i"] += 1
            raise PermissionError(13, "denied")
        return real(path, flags, *a, **k)
    monkeypatch.setattr(os, "open", flaky)
    vault.create_user_key("11111111-2222-4333-8444-555555555555")
    assert n["i"] == 3 and vault.has_user_key("11111111-2222-4333-8444-555555555555")


def test_a_permanent_permission_error_on_the_lock_times_out_cleanly(vault, fast, monkeypatch):
    real = os.open
    monkeypatch.setattr(os, "open", lambda p, f, *a, **k: (_ for _ in ()).throw(PermissionError(13, "denied")) if str(p).endswith(".lock") else real(p, f, *a, **k))
    with pytest.raises(crypto.KeyCustodyError):
        vault.create_user_key("11111111-2222-4333-8444-555555555555")


def test_a_replace_that_keeps_failing_raises_and_still_releases_the_lock_and_keeps_the_old_store(vault, monkeypatch):
    before = vault.path.read_bytes()
    monkeypatch.setattr(crypto.time, "sleep", lambda s: None)
    real = os.replace
    monkeypatch.setattr(os, "replace", lambda a, b: (_ for _ in ()).throw(PermissionError(13, "denied")))
    with pytest.raises(PermissionError):
        vault.create_user_key("11111111-2222-4333-8444-555555555555")
    monkeypatch.setattr(os, "replace", real)
    assert vault.path.read_bytes() == before
    assert not vault.path.with_suffix(vault.path.suffix + ".lock").exists()
    vault.create_user_key("11111111-2222-4333-8444-555555555555")             # and the next change works


def test_two_handles_deleting_the_same_key_do_not_fail_the_second(vault):
    uid = "11111111-2222-4333-8444-555555555555"
    vault.create_user_key(uid)
    other = crypto.Vault.open(vault.path, vault.master_key)
    assert vault.delete_user_key(uid) is True
    assert other.delete_user_key(uid) is False


def test_a_handle_that_never_saw_a_key_decrypts_with_it_after_one_reload(vault):
    uid = "11111111-2222-4333-8444-555555555555"
    other = crypto.Vault.open(vault.path, vault.master_key)
    vault.create_user_key(uid)
    stored = vault.encrypt_for(uid, "email", "a@b.c")
    assert other.decrypt_for(uid, "email", stored) == "a@b.c"
    vault.delete_user_key(uid)
    assert crypto.Vault.open(vault.path, vault.master_key).has_user_key(uid) is False       # a fresh handle: gone


def test_KNOWN_GAP_a_long_running_handle_keeps_a_shredded_user_key_in_memory_until_it_restarts(vault):
    """LOW: another process (the purge job) shreds the key; this handle already cached it, reloads only when a key is MISSING, so decrypt_for and
    has_user_key still succeed for the deleted user. At rest the shred holds (file and database); the API process memory keeps it until restart, and
    only a copy of the ciphertext (a dump) makes that usable."""
    uid = "11111111-2222-4333-8444-555555555555"
    vault.create_user_key(uid)
    stored = vault.encrypt_for(uid, "email", "a@b.c")
    api = crypto.Vault.open(vault.path, vault.master_key)
    api.decrypt_for(uid, "email", stored)
    crypto.Vault.open(vault.path, vault.master_key).delete_user_key(uid)
    assert api.has_user_key(uid) is True and api.decrypt_for(uid, "email", stored) == "a@b.c"


def test_a_user_id_that_is_not_a_canonical_uuid_is_refused(vault):
    for bad in ("", "abc", "../../x", "11111111222243338444555555555555", "11111111-2222-4333-8444-55555555555G", "AAAAAAAA-BBBB-4CCC-8DDD-EEEEEEEEEEEE"):
        with pytest.raises(crypto.KeyCustodyError):
            vault.create_user_key(bad)


def test_a_value_of_one_user_does_not_decrypt_for_another_nor_as_another_field(vault):
    a, b = "11111111-2222-4333-8444-555555555555", "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
    vault.create_user_key(a)
    vault.create_user_key(b)
    s = vault.encrypt_for(a, "email", "x@y.z")
    with pytest.raises(crypto.DecryptionError):
        vault.decrypt_for(b, "email", s)
    with pytest.raises(crypto.DecryptionError):
        vault.decrypt_for(a, "device_label", s)


# ------------------------------------------------------------------------------------------------------------------ rotate and retire
def test_rotate_then_retire_with_a_retained_payment_reference_and_a_second_handle(engine, vault, store, user, seven_years):
    store.delete_user(user)
    assert store.key_ids_in_use() == {"k1"}
    other = crypto.Vault.open(vault.path, vault.master_key)
    k2 = vault.new_key_version()
    assert store.rotate() == 1 and store.rotate() == 0
    with pytest.raises(crypto.KeyInUse):
        vault.retire("k1", ["v1.k1.x.y"])
    vault.retire("k1", store.stored_values())
    assert store.retained(user)["payment_reference"] == PAYREF
    assert other.active_key_id in ("k1", k2) and other.encrypt("email", "z").split(".")[1] == k2       # the old handle follows the file


def test_retire_with_a_value_still_under_the_key_is_refused_and_the_key_remains(engine, vault, store, user, seven_years):
    store.delete_user(user)
    vault.new_key_version()
    with pytest.raises(crypto.KeyInUse):
        vault.retire("k1", store.stored_values())
    assert "k1" in vault.key_ids() and store.retained(user)["payment_reference"] == PAYREF


def test_rotate_after_retire_of_a_key_that_still_encrypts_a_row_fails_without_changing_rows(engine, vault, store, user, seven_years):
    store.delete_user(user)
    before = store.stored_values()
    vault.new_key_version()
    vault.retire("k1", [])                       # a careless caller passes no values
    with pytest.raises(crypto.DecryptionError):
        store.rotate()
    assert store.stored_values() == before


# ------------------------------------------------------------------------------------------------------------------ the 500 body
def _app_with_boom(exc):
    from fastapi.testclient import TestClient
    from api.main import create_app
    app = create_app()

    @app.get("/boom")
    def boom():
        raise exc
    return TestClient(app, raise_server_exceptions=False)


@pytest.mark.parametrize("exc", [ValueError("asha.rao@example.com tier=pro"), KeyError("pay_Q9x7MARKERz"), RuntimeError(f"postgresql://u:{B.MARKER_PW}@h/db"),
                                 UnicodeError("\u202e"), Exception()])
def test_500_body_is_generic_for_any_exception_message(exc):
    r = _app_with_boom(exc).get("/boom")
    assert r.status_code == 500 and r.json() == {"detail": "internal error"}
    assert r.headers["cache-control"] == "no-store"
    for leak in ("asha", "MARKER", B.MARKER_PW, "Traceback", "File \"", "example.com"):
        assert leak not in r.text and leak not in str(r.headers)


def test_http_exceptions_and_unknown_routes_keep_their_own_status():
    c = _app_with_boom(ValueError("x"))
    assert c.get("/nope").status_code == 404
    assert c.post("/boom").status_code == 405


# ------------------------------------------------------------------------------------------------------------------ connection and driver errors
def test_an_unusable_url_never_appears_in_the_error():
    for url in (f"postgresql://user:{B.MARKER_PW}@host:notaport/db", f"nonsense://u:{B.MARKER_PW}@h/d", f"postgresql+nodriver://u:{B.MARKER_PW}@h/d"):
        with pytest.raises(U.DatabaseUnavailable) as e:
            U.make_engine(url)
        assert B.MARKER_PW not in str(e.value) and e.value.__cause__ is None and e.value.__suppress_context__


def test_a_plain_postgresql_url_gets_the_psycopg2_driver():
    assert U.make_engine("postgresql://u:p@127.0.0.1:1/db").url.drivername == "postgresql+psycopg2"
    assert U.make_engine("postgresql+psycopg2://u:p@127.0.0.1:1/db").url.drivername == "postgresql+psycopg2"


def test_create_tables_against_an_unreachable_server_withholds_the_details():
    eng = U.make_engine(f"postgresql://u:{B.MARKER_PW}@127.0.0.1:1/db?connect_timeout=1")
    with pytest.raises(U.DatabaseUnavailable) as e:
        U.create_tables(eng)
    assert B.MARKER_PW not in str(e.value) and "127.0.0.1" not in str(e.value) and e.value.__cause__ is None


def test_create_tables_is_idempotent_and_never_alters_an_existing_table(engine):
    with engine.begin() as c:
        c.execute(text("INSERT INTO app_user (id,email,email_idx,device_label,tier,created_at) VALUES ('x','e','i','d','lite','2026-01-01')"))
    assert U.create_tables(engine) == []
    assert engine.connect().execute(text("SELECT count(*) FROM app_user")).scalar() == 1


# ------------------------------------------------------------------------------------------------------------------ static scans
@pytest.mark.parametrize("src", [
    'q="SELECT * FROM t WHERE id={}"\nconn.execute(q.format(uid))',
    'cur.execute("".join(["SELECT * FROM t WHERE id=", uid]))',
    'from sqlalchemy import text as t\nconn.execute(t(q))',
])
def test_KNOWN_GAP_the_sql_scan_misses_these_forms(src):
    """INFO: the scan does not see .format on a variable, join-built strings or an aliased text(). api/ has none of them today (checked by hand)."""
    assert ST.sql_format_violations(src) == []


@pytest.mark.parametrize("src", [
    'x = sqlalchemy\nx.text(f"DROP TABLE {n}")',
    'conn.execute(text("DELETE FROM t WHERE a=%s" % a))',
    'conn.execute(text("DELETE FROM t WHERE a={}".format(a)))',
    'conn.execute(text("SELECT "+c+" FROM t"))',
    'conn.exec_driver_sql(f"drop table {n}")',
    'cursor.executemany(f"insert into t values ({v})", rows)',
])
def test_the_scan_catches_these(src):
    assert ST.sql_format_violations(src)


def test_no_sqlalchemy_import_anywhere_outside_api_and_tests_by_any_import_form():
    import re
    pat = re.compile(r"(?m)^\s*(?:import|from)\s+sqlalchemy\b|__import__\(\s*['\"]sqlalchemy|import_module\(\s*['\"]sqlalchemy")
    bad = []
    for p in ROOT.rglob("*.py"):
        rel = p.relative_to(ROOT).parts
        if rel[0] in (".venv", "venv", "tests", "api", "node_modules") or ".git" in rel or "site-packages" in rel:
            continue
        if pat.search(p.read_text(encoding="utf-8", errors="ignore")):
            bad.append("/".join(rel))
    assert bad == []


def test_nothing_in_api_other_than_privacy_imports_sqlalchemy():
    import re
    bad = [str(p.relative_to(ROOT)) for p in (ROOT / "api").rglob("*.py") if "privacy" not in p.parts and re.search(r"sqlalchemy", p.read_text(encoding="utf-8"))]
    assert bad == []


# ------------------------------------------------------------------------------------------------------------------ known gaps (LOW / INFO), pinned
def test_KNOWN_GAP_a_finishing_holder_unlinks_the_lock_of_the_process_that_broke_its_stale_lock(vault):
    """LOW: the lock is a file with no owner token. A holder that outlives LOCK_STALE (60 s) has its lock broken; when it finishes it unlinks the NEW
    holder's lock, and a third process can then enter at the same time. Needs a key-store change that takes over a minute (they take milliseconds)."""
    a = vault._locked()
    a.__enter__()
    lock = vault.path.with_suffix(vault.path.suffix + ".lock")
    old = time.time() - 61
    os.utime(lock, (old, old))
    b = crypto.Vault.open(vault.path, vault.master_key)._locked()
    b.__enter__()                                   # B broke A's stale lock and holds a fresh one
    a.__exit__(None, None, None)                    # A finishes: removes B's lock
    assert not lock.exists()
    b.__exit__(None, None, None)


def test_KNOWN_GAP_a_user_key_left_by_a_failed_create_whose_cleanup_also_failed_is_never_shredded(engine, vault, store, seven_years, tmp_path, monkeypatch):
    """INFO: such a key has no row and no `deleted` event, so the purge treats it as an in-flight create forever. It protects no data (no row was written)."""
    uid = "99999999-2222-4333-8444-555555555555"
    vault.create_user_key(uid)
    assert store.purge(log_dir=tmp_path, now=NOW + timedelta(days=3650))["orphan_keys"] == 0 and vault.has_user_key(uid)


def test_KNOWN_GAP_purge_gate_is_the_exact_word_production_only(engine, vault, store, tmp_path, monkeypatch):
    """INFO: LYNX_ENV=prod or live with retention unset does not refuse."""
    monkeypatch.delenv("ACCOUNTING_RETENTION_YEARS", raising=False)
    monkeypatch.setenv("LYNX_ENV", "prod")
    assert store.purge(log_dir=tmp_path, now=NOW)["accounts"] == 0


def test_KNOWN_GAP_retained_rows_with_a_null_date_stay_after_retention_is_configured_later(engine, vault, store, user, tmp_path, monkeypatch):
    """INFO: rows written while the retention was unset keep retained_until NULL; setting the variable later does not date them."""
    monkeypatch.delenv("ACCOUNTING_RETENTION_YEARS", raising=False)
    monkeypatch.delenv("LYNX_ENV", raising=False)
    store.delete_user(user)
    monkeypatch.setenv("ACCOUNTING_RETENTION_YEARS", "1")
    r = store.purge(log_dir=tmp_path, now=NOW + timedelta(days=3650))
    assert r["accounting"] == 0 and r["accounting_unset"] == 2


def test_a_replace_that_fails_a_few_times_is_retried_and_the_change_lands(vault, monkeypatch):
    real, n = os.replace, {"i": 0}

    def flaky(a, b):
        if n["i"] < 3:
            n["i"] += 1
            raise PermissionError(13, "denied")
        return real(a, b)
    monkeypatch.setattr(os, "replace", flaky)
    vault.create_user_key("11111111-2222-4333-8444-555555555555")
    assert n["i"] == 3 and crypto.Vault.open(vault.path, vault.master_key).has_user_key("11111111-2222-4333-8444-555555555555")


def test_user_ids_reads_the_file_not_the_handles_memory(vault):
    uid = "11111111-2222-4333-8444-555555555555"
    other = crypto.Vault.open(vault.path, vault.master_key)
    vault.create_user_key(uid)
    assert other.user_ids() == [uid]
