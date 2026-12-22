"""R23-1b: the user store (SQLAlchemy 2.x), consent, export, deletion with crypto-shred, accounting retention and the purge job. SQLite in memory only;
temp keys and temp folders only. Nothing here touches a real database, key store or log."""
import json
import os
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.pool import StaticPool

import config
from api.privacy import crypto, register
from api.privacy import userstore as U

ROOT = Path(__file__).resolve().parents[1]
UTC = timezone.utc
NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
EMAIL, DEVICE, PAYREF = "Asha.Rao@Example.com", "Asha's Pixel 9", "pay_Q9x7MARKERz"
MARKER_PW = "Zq9MarkerPw7"


class Clock:
    def __init__(self, now=NOW):
        self.now = now

    def __call__(self):
        return self.now


@pytest.fixture
def engine():
    e = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    U.create_tables(e)
    return e


@pytest.fixture
def vault(tmp_path):
    return crypto.Vault.create(tmp_path / "keys" / "keystore.json", crypto.generate_master_key())


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def store(engine, vault, clock):
    return U.UserStore(engine, vault, clock=clock)


@pytest.fixture
def seven_years(monkeypatch):
    monkeypatch.setenv("ACCOUNTING_RETENTION_YEARS", "7")
    monkeypatch.delenv("LYNX_ENV", raising=False)


@pytest.fixture
def user(store):
    uid = store.create_user(EMAIL, DEVICE, payment_reference=PAYREF)
    store.record_consent(uid, "terms", "2026-12")
    return uid


def cells(engine, table=None):
    """Every value of every row of the tables (or one table), as strings."""
    out = []
    with engine.connect() as c:
        for t in U.Base.metadata.sorted_tables:
            if table and t.name != table:
                continue
            for row in c.execute(select(t)):
                out += [str(v) for v in row if v is not None]
    return out


def count(engine, table):
    with engine.connect() as c:
        return len(c.execute(select(U.Base.metadata.tables[table])).all())


# ---------------------------------------------------------------------------------------------------------------- schema and the register
def test_the_tables_are_the_four_expected_ones(engine):
    assert set(U.Base.metadata.tables) == {"app_user", "consent_record", "account_event", "accounting_record", "passkey_credential", "auth_challenge", "auth_session", "auth_token", "enrolment_code"}


def test_every_personal_column_is_registered_and_a_stray_one_is_found():
    assert register.unregistered_personal_columns(U.Base.metadata) == []
    from sqlalchemy import Column, MetaData, String, Table
    md = MetaData()
    Table("bad", md, Column("id", String, primary_key=True), Column("phone", String), Column("card_number", String), Column("email", String),
          Column("email_idx", String))
    assert sorted(register.unregistered_personal_columns(md)) == ["bad.card_number", "bad.phone"]


def test_every_personal_field_is_registered_includes_the_user_store_models():
    for name in ("email", "device_label", "payment_reference"):
        assert name in register.PERSONAL_FIELDS and name in U.AppUser.__table__.columns
    assert "email_idx" in U.AppUser.__table__.columns and U.AppUser.__table__.columns["email_idx"].unique
    assert not any(c.name in ("name", "phone", "address") for t in U.Base.metadata.tables.values() for c in t.columns)


def test_personal_values_are_stored_as_ciphertext_and_no_plaintext_is_anywhere(store, user, engine):
    raw = cells(engine)
    blob = "\n".join(raw)
    for secret in (EMAIL, EMAIL.lower(), DEVICE, PAYREF, "Asha", "Pixel"):
        assert secret not in blob, secret
    with engine.connect() as c:
        row = c.execute(select(U.AppUser.__table__)).one()
    for f in ("email", "device_label", "payment_reference"):
        assert getattr(row, f).startswith("v1.u"), f


def test_the_email_blind_index_is_unique_and_find_by_email_uses_it(store, user):
    assert store.find_by_email(EMAIL) == user and store.find_by_email("  ASHA.RAO@example.com ") == user
    assert store.find_by_email("other@example.com") is None
    with pytest.raises(U.DuplicateEmail):
        store.create_user("asha.rao@EXAMPLE.com", "second device")


def test_the_user_id_is_a_random_uuid_and_the_tier_defaults_to_lite(store):
    ids = {store.create_user(f"u{i}@example.com", "d") for i in range(5)}
    assert len(ids) == 5 and all(uuid.UUID(i).version == 4 for i in ids)
    assert store.export_user(next(iter(ids)))["user"]["tier"] == "lite"


# ---------------------------------------------------------------------------------------------------------------- export
def test_export_contains_every_registered_field(store, user):
    out = store.export_user(user)
    assert json.dumps(out)                                                              # plain JSON
    for f in register.PERSONAL_FIELDS:
        assert f in out["user"], f
    assert out["user"]["email"] == EMAIL.strip() and out["user"]["device_label"] == DEVICE and out["user"]["payment_reference"] == PAYREF
    assert out["consent"][0]["what"] == "terms" and out["consent"][0]["version"] == "2026-12"
    assert [e["event"] for e in out["events"]][:2] == ["created", "consent_given"]
    assert "email_idx" not in out["user"]


def test_export_without_a_payment_reference_and_for_an_unknown_user(store):
    uid = store.create_user("x@example.com", "dev")
    assert store.export_user(uid)["user"]["payment_reference"] is None
    with pytest.raises(U.UserNotFound):
        store.export_user(str(uuid.uuid4()))


def test_export_changes_nothing_and_leaks_no_other_user(store, user):
    other = store.create_user("other@example.com", "other phone", payment_reference="pay_OTHER12345")
    before = cells(store.engine)
    text_ = json.dumps(store.export_user(user))
    assert "other@example.com" not in text_ and "other phone" not in text_ and other not in text_
    assert cells(store.engine) == before


# ---------------------------------------------------------------------------------------------------------------- consent
def test_consent_record_written(store, user, clock):
    clock.now = NOW + timedelta(days=1)
    store.record_consent(user, "marketing", "v3")
    rows = store.export_user(user)["consent"]
    got = {r["what"]: r for r in rows}
    assert got["marketing"]["version"] == "v3" and got["marketing"]["withdrawn_at"] is None and got["marketing"]["given_at"].startswith("2026-12-11")
    assert got["terms"]["given_at"].startswith("2026-12-10")


def test_withdraw_consent_sets_the_time_and_keeps_the_record(store, user, clock):
    clock.now = NOW + timedelta(days=2)
    store.withdraw_consent(user, "terms")
    row = [r for r in store.export_user(user)["consent"] if r["what"] == "terms"][0]
    assert row["withdrawn_at"].startswith("2026-12-12")
    assert [e["event"] for e in store.export_user(user)["events"]][-1] == "consent_withdrawn"
    with pytest.raises(U.UserNotFound):
        store.record_consent(str(uuid.uuid4()), "terms", "v1")


# ---------------------------------------------------------------------------------------------------------------- the audit trail
def test_account_events_hold_no_personal_value(store, user, engine):
    store.export_user(user)
    store.request_deletion(user)
    blob = "\n".join(cells(engine, "account_event"))
    for secret in (EMAIL, EMAIL.lower(), DEVICE, PAYREF, "Asha", "example.com"):
        assert secret not in blob
    assert set(U.AccountEvent.__table__.columns.keys()) == {"id", "user_id", "event", "actor", "at"}


# ---------------------------------------------------------------------------------------------------------------- deletion
def test_delete_leaves_no_personal_row(store, user, engine, seven_years):
    store.delete_user(user)
    assert count(engine, "app_user") == 0 and count(engine, "consent_record") == 0
    blob = "\n".join(cells(engine))
    for secret in (EMAIL, EMAIL.lower(), DEVICE, "Asha", "Pixel", "example.com"):
        assert secret not in blob, secret
    with engine.connect() as c:
        events = c.execute(select(U.AccountEvent.__table__)).all()
        retained = c.execute(select(U.AccountingRecord.__table__)).all()
    assert [e.event for e in events][-1] == "deleted" and all(e.user_id == user for e in events)
    assert {r.kind for r in retained} == {"consent", "payment_reference"}
    with pytest.raises(U.UserNotFound):
        store.export_user(user)


def test_accounting_record_holds_only_the_allowed_columns_and_no_email_index_or_device(store, user, engine, seven_years):
    assert set(U.AccountingRecord.__table__.columns.keys()) == {"id", "user_id", "kind", "value", "retained_until", "created_at"}
    idx = store.vault.blind_index(EMAIL)
    store.delete_user(user)
    blob = "\n".join(cells(engine, "accounting_record"))
    for secret in (EMAIL, EMAIL.lower(), idx, DEVICE, "Asha", "example.com", "Pixel"):
        assert secret not in blob, secret


def test_the_payment_reference_is_kept_under_the_version_key_with_its_field_as_associated_data(store, user, engine, seven_years):
    store.delete_user(user)
    with engine.connect() as c:
        pay = c.execute(select(U.AccountingRecord.__table__).where(U.AccountingRecord.__table__.c.kind == "payment_reference")).one()
    assert pay.value.startswith("v1.k1.") and store.vault.decrypt("payment_reference", pay.value) == PAYREF
    with pytest.raises(crypto.DecryptionError):
        store.vault.decrypt("email", pay.value)                                             # the field is bound
    assert store.retained(user)["payment_reference"] == PAYREF


def test_a_consent_entry_keeps_what_version_and_times_only(store, user, engine, seven_years, clock):
    clock.now = NOW + timedelta(days=1)
    store.withdraw_consent(user, "terms")
    store.delete_user(user)
    entries = store.retained(user)["consent"]
    assert entries == [dict(what="terms", version="2026-12", given_at="2026-12-10T12:00:00+00:00", withdrawn_at="2026-12-11T12:00:00+00:00")]


def test_retained_until_is_the_deletion_time_plus_the_configured_years(store, user, engine, seven_years):
    store.delete_user(user)
    with engine.connect() as c:
        rows = c.execute(select(U.AccountingRecord.__table__)).all()
    assert rows and all(U.as_utc(r.retained_until) == datetime(2033, 12, 10, 12, tzinfo=UTC) for r in rows)


def test_with_retention_unset_delete_still_erases_the_account_and_retained_until_is_null(store, user, engine, monkeypatch):
    monkeypatch.delenv("ACCOUNTING_RETENTION_YEARS", raising=False)
    monkeypatch.delenv("LYNX_ENV", raising=False)
    store.delete_user(user)
    assert count(engine, "app_user") == 0
    with engine.connect() as c:
        rows = c.execute(select(U.AccountingRecord.__table__)).all()
    assert rows and all(r.retained_until is None for r in rows)
    assert not store.vault.has_user_key(user)


def test_crypto_shred_the_user_key_leaves_the_vault_and_an_old_dump_cannot_be_decrypted(store, user, engine, tmp_path, seven_years):
    with engine.connect() as c:
        dump = c.execute(select(U.AppUser.__table__)).one()._asdict()                       # the ciphertext as a backup would hold it
    assert store.vault.has_user_key(user)
    assert store.vault.decrypt_for(user, "email", dump["email"]) == EMAIL
    store.delete_user(user)
    assert not store.vault.has_user_key(user)
    reopened = crypto.Vault.open(store.vault.path, store.vault.master_key)
    for field in ("email", "device_label", "payment_reference"):
        for v in (store.vault, reopened):
            with pytest.raises(crypto.DecryptionError):
                v.decrypt_for(user, field, dump[field])
            with pytest.raises(crypto.DecryptionError):
                v.decrypt(field, dump[field])
    assert str(user) not in store.vault.path.read_text(encoding="utf-8")


def test_delete_is_one_transaction_a_failure_keeps_the_user_and_the_key(store, user, engine, seven_years, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("disk full")
    monkeypatch.setattr(store, "_write_event", boom)
    with pytest.raises(RuntimeError):
        store.delete_user(user)
    assert count(engine, "app_user") == 1 and count(engine, "accounting_record") == 0 and store.vault.has_user_key(user)


def test_deleting_twice_or_an_unknown_user_is_refused(store, user, seven_years):
    store.delete_user(user)
    with pytest.raises(U.UserNotFound):
        store.delete_user(user)


def test_another_users_data_and_key_survive_a_deletion(store, user, seven_years):
    other = store.create_user("keep@example.com", "keep phone")
    store.delete_user(user)
    assert store.export_user(other)["user"]["email"] == "keep@example.com" and store.vault.has_user_key(other)


# ---------------------------------------------------------------------------------------------------------------- rotation reaches the retained values
def test_rotate_then_retire_the_old_key_with_an_accounting_record_present(store, user, seven_years):
    store.delete_user(user)
    assert store.key_ids_in_use() == {"k1"}
    new = store.vault.new_key_version()
    with pytest.raises(crypto.KeyInUse):
        store.vault.retire("k1", store.stored_values())                                    # an accounting value still uses k1
    assert store.rotate() == 1 and store.rotate() == 0
    assert store.key_ids_in_use() == {new}
    store.vault.retire("k1", store.stored_values())
    assert store.retained(user)["payment_reference"] == PAYREF                              # not stranded


# ---------------------------------------------------------------------------------------------------------------- purge
def test_deleted_account_purged_within_30_days(store, engine, clock, seven_years, tmp_path):
    a = store.create_user("a@example.com", "a")
    b = store.create_user("b@example.com", "b")
    store.request_deletion(a)
    clock.now = NOW + timedelta(days=1)
    store.request_deletion(b)
    logs = tmp_path / "logs"
    logs.mkdir()
    r = store.purge(log_dir=logs, now=NOW + timedelta(days=29, hours=12))                  # a: 29.5 days, b: 28.5 days
    assert r["accounts"] == 0 and count(engine, "app_user") == 2
    r = store.purge(log_dir=logs, now=NOW + timedelta(days=30, minutes=1))                 # a: just past 30 days
    assert r["accounts"] == 1 and count(engine, "app_user") == 1
    assert store.find_by_email("a@example.com") is None and store.find_by_email("b@example.com") == b
    r = store.purge(log_dir=logs, now=NOW + timedelta(days=31, minutes=1))
    assert r["accounts"] == 1 and count(engine, "app_user") == 0
    assert not store.vault.has_user_key(a) and not store.vault.has_user_key(b)


def test_an_account_without_a_deletion_request_is_never_purged(store, engine, tmp_path):
    store.create_user("live@example.com", "d")
    logs = tmp_path / "logs"
    logs.mkdir()
    store.purge(log_dir=logs, now=NOW + timedelta(days=4000))
    assert count(engine, "app_user") == 1


def _age(path, days, now=NOW):
    t = (now - timedelta(days=days)).timestamp()
    os.utime(path, (t, t))


def test_logs_purged_after_90_days(store, tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    for name, days in (("old.log", 91), ("older.log.1", 400), ("fresh.log", 89), ("today.log", 0)):
        (logs / name).write_text("x", encoding="utf-8")
        _age(logs / name, days)
    r = store.purge(log_dir=logs, now=NOW)
    assert r["logs"] == 2
    assert sorted(p.name for p in logs.iterdir()) == ["fresh.log", "today.log"]


def test_the_log_purge_touches_only_log_files_directly_in_the_directory(store, tmp_path):
    logs = tmp_path / "logs"
    (logs / "sub").mkdir(parents=True)
    keep = [logs / "notes.txt", logs / "sub" / "deep.log", logs / "data.parquet"]
    for p in keep:
        p.write_text("x", encoding="utf-8")
        _age(p, 500)
    (logs / "old.log").write_text("x", encoding="utf-8")
    _age(logs / "old.log", 500)
    store.purge(log_dir=logs, now=NOW)
    assert all(p.exists() for p in keep) and not (logs / "old.log").exists()


def test_the_log_directory_is_required_and_must_be_a_real_directory(store, tmp_path):
    with pytest.raises(TypeError):
        store.purge(now=NOW)                                                                # no default path, ever
    with pytest.raises(U.PurgeRefused):
        store.purge(log_dir=tmp_path / "missing", now=NOW)
    f = tmp_path / "file.log"
    f.write_text("x", encoding="utf-8")
    with pytest.raises(U.PurgeRefused):
        store.purge(log_dir=f, now=NOW)
    with pytest.raises(U.PurgeRefused):
        store.purge(log_dir=ROOT / "data", now=NOW)                                         # never the data folder of this repository


def test_accounting_records_are_purged_after_the_retention_and_not_before(store, user, engine, seven_years, tmp_path):
    store.delete_user(user)
    logs = tmp_path / "logs"
    logs.mkdir()
    assert store.purge(log_dir=logs, now=datetime(2033, 12, 10, 11, 0, tzinfo=UTC))["accounting"] == 0
    assert count(engine, "accounting_record") == 2
    assert store.purge(log_dir=logs, now=datetime(2033, 12, 10, 12, 1, tzinfo=UTC))["accounting"] == 2
    assert count(engine, "accounting_record") == 0
    assert [e for e in cells(engine, "account_event") if e == "deleted"]                 # the audit row survives every purge


def test_a_null_retention_row_is_never_deleted_and_is_counted(store, user, engine, monkeypatch, tmp_path):
    monkeypatch.delenv("ACCOUNTING_RETENTION_YEARS", raising=False)
    monkeypatch.delenv("LYNX_ENV", raising=False)
    store.delete_user(user)
    logs = tmp_path / "logs"
    logs.mkdir()
    r = store.purge(log_dir=logs, now=NOW + timedelta(days=100_000))
    assert r["accounting"] == 0 and r["accounting_unset"] == 2 and count(engine, "accounting_record") == 2


def test_accounting_retention_unset_refuses(store, user, engine, monkeypatch, tmp_path):
    monkeypatch.delenv("ACCOUNTING_RETENTION_YEARS", raising=False)
    monkeypatch.setenv("LYNX_ENV", "production")
    store.request_deletion(user)
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "old.log").write_text("x", encoding="utf-8")
    _age(logs / "old.log", 500)
    with pytest.raises(U.RetentionNotConfigured) as e:
        store.purge(log_dir=logs, now=NOW + timedelta(days=60))
    assert "ACCOUNTING_RETENTION_YEARS" in str(e.value)
    assert count(engine, "app_user") == 1 and (logs / "old.log").exists()                    # nothing was done


def test_the_retention_config_has_no_default_and_rejects_junk(monkeypatch):
    monkeypatch.delenv("ACCOUNTING_RETENTION_YEARS", raising=False)
    assert config.ACCOUNTING_RETENTION_YEARS is None                                         # not 0
    monkeypatch.setenv("ACCOUNTING_RETENTION_YEARS", " 8 ")
    assert config.ACCOUNTING_RETENTION_YEARS == 8
    for bad in ("0", "-1", "abc", "7.5", "99999"):
        monkeypatch.setenv("ACCOUNTING_RETENTION_YEARS", bad)
        with pytest.raises(RuntimeError) as e:
            config.ACCOUNTING_RETENTION_YEARS
        assert "ACCOUNTING_RETENTION_YEARS" in str(e.value) and (bad == "0" or bad not in str(e.value))        # "0" is inside "50"
    monkeypatch.delenv("LYNX_ENV", raising=False)
    assert config.LYNX_ENV == "development"
    monkeypatch.setenv("LYNX_ENV", "Production ")
    assert config.LYNX_ENV == "production"


# ---------------------------------------------------------------------------------------------------------------- the command line and the connection
def test_create_tables_is_idempotent_never_drops_and_never_alters(tmp_path):
    e = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    with e.begin() as c:
        c.execute(text("CREATE TABLE app_user (id TEXT PRIMARY KEY, legacy TEXT)"))
        c.execute(text("INSERT INTO app_user VALUES ('x', 'keep me')"))
    assert U.create_tables(e) == ["account_event", "accounting_record", "auth_challenge", "auth_session", "auth_token", "consent_record", "enrolment_code", "passkey_credential"]       # only the missing ones
    assert U.create_tables(e) == []
    with e.connect() as c:
        assert c.execute(text("SELECT legacy FROM app_user")).scalar() == "keep me"            # not dropped, not altered
        cols = [r[1] for r in c.execute(text("PRAGMA table_info(app_user)"))]
    assert cols == ["id", "legacy"]


def test_the_command_needs_url_from_config_and_uses_only_config_database_url(monkeypatch, capsys):
    with pytest.raises(SystemExit):
        U.main(["create-tables"])
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert U.main(["create-tables", "--url-from-config"]) != 0
    assert "DATABASE_URL" in capsys.readouterr().err


def test_a_connection_error_never_echoes_the_url_or_its_password(monkeypatch, capsys):
    url = f"postgresql+psycopg2://lynx_user:{MARKER_PW}@127.0.0.1:1/lynx_db"
    monkeypatch.setenv("DATABASE_URL", url)
    code = U.main(["create-tables", "--url-from-config"])
    seen = capsys.readouterr()
    assert code != 0
    for stream in (seen.out, seen.err):
        assert MARKER_PW not in stream and "lynx_user" not in stream and "127.0.0.1" not in stream
    with pytest.raises(U.DatabaseUnavailable) as e:
        U.create_tables(U.make_engine(url))
    assert MARKER_PW not in str(e.value) and MARKER_PW not in repr(e.value) and e.value.__cause__ is None


def test_the_engine_url_comes_only_from_config(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite://")
    assert U.make_engine().url.drivername == "sqlite"
    import inspect
    assert "url" in inspect.signature(U.make_engine).parameters
    import re
    assert not hasattr(U, "DATABASE_URL")
    assert not re.search(r"://[^/\s'\"]*:[^@/\s'\"]+@", Path(U.__file__).read_text(encoding="utf-8"))          # no URL with a credential in the code


def test_the_purge_command_runs_on_a_fake_store_and_a_temp_log_dir(engine, vault, tmp_path, seven_years, capsys):
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "old.log").write_text("x", encoding="utf-8")
    _age(logs / "old.log", 200)
    code = U.main(["purge", "--log-dir", str(logs)], engine=engine, vault=vault)
    assert code == 0 and not (logs / "old.log").exists()
    out = capsys.readouterr().out
    assert "logs=1" in out and "@" not in out
    with pytest.raises(SystemExit):
        U.main(["purge"], engine=engine, vault=vault)                                        # --log-dir is required


def test_tables_are_not_created_at_app_start():
    code = ("import sys; import api.main; "
            "assert 'api.privacy.userstore' not in sys.modules, 'api.main imports the user store'")
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-400:]
    src = (ROOT / "api" / "main.py").read_text(encoding="utf-8")
    assert "create_tables" not in src and "userstore" not in src


# ---------------------------------------------------------------------------------------------------------------- DATA-8
def test_500_body_is_generic(monkeypatch):
    from fastapi.testclient import TestClient
    import api.main as M
    from loguru import logger
    import io
    from api.privacy import scrubber
    marker = "SecretMarker-9f3a"
    app = M.create_app(snapshot_path=ROOT / "nope.json", token_hashes_path=None, allowed_origins=[])

    @app.get("/boom")
    def boom():
        raise ValueError(f"cannot find {marker} for asha.rao@example.com")

    buf = io.StringIO()
    logger.remove()
    hid = logger.add(buf, format="{message}", level="DEBUG")
    scrubber.install()
    try:
        r = TestClient(app, raise_server_exceptions=False).get("/boom")
    finally:
        logger.remove(hid)
        scrubber.uninstall()
        logger.add(lambda m: None)
    assert r.status_code == 500
    body = r.text
    assert marker not in body and "asha" not in body and "Traceback" not in body and "ValueError" not in body and "boom" not in body
    assert json.loads(body) == {"detail": "internal error"} and r.headers["cache-control"] == "no-store"
    logged = buf.getvalue()
    assert "ValueError" in logged and "asha.rao@example.com" not in logged                  # the detail is logged, through the scrubber


def test_a_plain_postgresql_url_uses_the_psycopg2_driver_and_never_psycopg3():
    e = U.make_engine("postgresql://u:pw@127.0.0.1:5432/db")
    assert e.url.drivername == "postgresql+psycopg2" and e.dialect.driver == "psycopg2"
    assert U.make_engine("postgresql+psycopg2://u:pw@h/db").dialect.driver == "psycopg2"
    assert U.make_engine("sqlite://").url.drivername == "sqlite"


# ---------------------------------------------------------------------------------------------------------------- a key that could not be removed
def _fail_key_removal(store, monkeypatch):
    def boom(user_id):
        raise OSError("disk full at C:/secret/path/keystore.json")
    monkeypatch.setattr(store.vault, "delete_user_key", boom)


def test_a_failed_key_removal_raises_after_logging_the_user_id_only(store, user, engine, seven_years, monkeypatch):
    import io
    from loguru import logger
    _fail_key_removal(store, monkeypatch)
    buf = io.StringIO()
    logger.remove()
    hid = logger.add(buf, format="{message}", level="DEBUG")
    try:
        with pytest.raises(U.KeyShredFailed) as e:
            store.delete_user(user)
    finally:
        logger.remove(hid)
        logger.add(lambda m: None)
    assert "secret" not in str(e.value) and "disk full" not in str(e.value) and e.value.__cause__ is None
    logged = buf.getvalue()
    assert user in logged and "Asha" not in logged and "example.com" not in logged and "disk full" not in logged and "secret/path" not in logged
    assert count(engine, "app_user") == 0 and store.vault.has_user_key(user)                    # the rows are gone, the key is left behind


def test_purge_shreds_a_key_that_has_no_account_and_leaves_live_keys(store, user, engine, seven_years, monkeypatch, tmp_path):
    live = store.create_user("live@example.com", "live phone")
    orphan_vault_call = store.vault.delete_user_key
    _fail_key_removal(store, monkeypatch)
    with pytest.raises(U.KeyShredFailed):
        store.delete_user(user)
    monkeypatch.setattr(store.vault, "delete_user_key", orphan_vault_call)                     # the disk problem is over
    logs = tmp_path / "logs"
    logs.mkdir()
    r = store.purge(log_dir=logs, now=NOW)
    assert r["orphan_keys"] == 1 and not store.vault.has_user_key(user) and store.vault.has_user_key(live)
    assert store.export_user(live)["user"]["email"] == "live@example.com"
    assert store.purge(log_dir=logs, now=NOW)["orphan_keys"] == 0


def test_the_vault_lists_its_user_keys(vault):
    a, b = str(uuid.uuid4()), str(uuid.uuid4())
    vault.create_user_key(a)
    vault.create_user_key(b)
    assert vault.user_ids() == sorted([a, b])
    vault.delete_user_key(a)
    assert vault.user_ids() == [b]


# ---------------------------------------------------------------------------------------------------------------- security round 2
def test_purge_never_shreds_the_key_of_an_account_still_being_created(store, engine, tmp_path):
    in_flight = str(uuid.uuid4())
    store.vault.create_user_key(in_flight)                                              # create_user made the key; its INSERT has not committed
    logs = tmp_path / "logs"
    logs.mkdir()
    r = store.purge(log_dir=logs, now=NOW)
    assert r["orphan_keys"] == 0 and store.vault.has_user_key(in_flight)


def test_purge_shreds_a_key_only_when_a_deleted_event_proves_the_deletion_committed(store, user, engine, seven_years, monkeypatch, tmp_path):
    keep = str(uuid.uuid4())
    store.vault.create_user_key(keep)
    real = store.vault.delete_user_key
    _fail_key_removal(store, monkeypatch)
    with pytest.raises(U.KeyShredFailed):
        store.delete_user(user)
    monkeypatch.setattr(store.vault, "delete_user_key", real)
    logs = tmp_path / "logs"
    logs.mkdir()
    r = store.purge(log_dir=logs, now=NOW)
    assert r["orphan_keys"] == 1 and not store.vault.has_user_key(user) and store.vault.has_user_key(keep)


def test_a_unique_violation_does_not_carry_the_blind_index_or_the_ciphertext(vault, clock):
    e = U.make_engine("sqlite://")
    U.create_tables(e)
    s = U.UserStore(e, vault, clock=clock)
    uid_ = s.create_user(EMAIL, DEVICE)
    idx = vault.blind_index(EMAIL)
    with e.connect() as c:
        row = c.execute(select(U.AppUser.__table__)).one()
    from sqlalchemy.exc import IntegrityError
    from sqlalchemy.orm import Session
    with pytest.raises(IntegrityError) as exc:
        with Session(e) as sess, sess.begin():
            sess.add(U.AppUser(id=str(uuid.uuid4()), email=row.email, email_idx=idx, device_label=row.device_label, payment_reference=None,
                               tier="lite", created_at=NOW, deletion_requested_at=None))
    text_ = str(exc.value) + repr(exc.value)
    assert idx not in text_ and row.email not in text_ and row.device_label not in text_ and uid_ not in text_


def test_one_failed_key_shred_does_not_stop_the_purge(store, engine, clock, seven_years, monkeypatch, tmp_path):
    a, b = store.create_user("a@example.com", "a"), store.create_user("b@example.com", "b")
    store.request_deletion(a)
    store.request_deletion(b)
    real = store.vault.delete_user_key
    calls = []

    def flaky(user_id):
        calls.append(user_id)
        if len(calls) == 1:
            raise OSError("disk full")
        return real(user_id)
    monkeypatch.setattr(store.vault, "delete_user_key", flaky)
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "old.log").write_text("x", encoding="utf-8")
    _age(logs / "old.log", 500)
    r = store.purge(log_dir=logs, now=NOW + timedelta(days=31))
    assert r["accounts"] == 2 and r["shred_failed"] == 1 and r["logs"] == 1 and count(engine, "app_user") == 0
    assert r["orphan_keys"] == 1 and not store.vault.has_user_key(a) and not store.vault.has_user_key(b)          # the orphan step retried it


@pytest.mark.parametrize("name,gone", [("x.log", True), ("x.log.1", True), ("x.log.12", True), ("notes.logic.py", False), ("catalog.json", False),
                                       ("x.log.gz", False), ("x.logs", False), ("log", False), (".log.old", False)])
def test_only_real_log_names_are_purged(store, tmp_path, name, gone):
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / name).write_text("x", encoding="utf-8")
    _age(logs / name, 500)
    store.purge(log_dir=logs, now=NOW)
    assert (not (logs / name).exists()) is gone


def test_the_500_handler_docstring_says_the_scrubber_is_installed_by_create_app():      # R23-2a: the scrubber is installed now
    src = (ROOT / "api" / "main.py").read_text(encoding="utf-8")
    block = src.split("async def _server_error", 1)[1].split("return JSONResponse", 1)[0]
    assert "through the scrubber (installed by create_app)" in block and "once R23-2 installs the scrubber" not in block
    assert "scrubber.install()" in src.split("def create_app", 1)[1].split("app = FastAPI", 1)[0]
