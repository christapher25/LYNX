"""R23-1b: one integration test against a real PostgreSQL. It runs only when LYNX_PG_INTEGRATION=1 AND DATABASE_URL are set (so no full-suite run reaches the server by accident) and skips cleanly otherwise. It works in a temporary
schema named r231b_test_<random> and removes only that schema; it never touches the public schema or the indicators table. The URL is read from the
environment and never printed."""
import os
import re
import secrets
from datetime import datetime, timedelta, timezone

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("LYNX_PG_INTEGRATION") != "1" or not os.environ.get("DATABASE_URL"),
                                reason="needs LYNX_PG_INTEGRATION=1 and DATABASE_URL (the Postgres integration test is LEAD's to run)")

from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.schema import CreateSchema, DropSchema  # noqa: E402

from api.privacy import crypto  # noqa: E402
from api.privacy import userstore as U  # noqa: E402

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)


def test_the_user_store_round_trips_on_postgres_in_a_temporary_schema(tmp_path, monkeypatch):
    schema = f"r231b_test_{secrets.token_hex(6)}"
    assert re.fullmatch(r"r231b_test_[0-9a-f]{12}", schema) and schema != "public"
    admin = create_engine(os.environ["DATABASE_URL"])
    engine = admin.execution_options(schema_translate_map={None: schema})
    monkeypatch.setenv("ACCOUNTING_RETENTION_YEARS", "7")
    monkeypatch.delenv("LYNX_ENV", raising=False)
    try:
        with admin.begin() as c:
            c.execute(CreateSchema(schema))
        assert U.create_tables(engine) == ["account_event", "accounting_record", "app_user", "consent_record"]
        assert U.create_tables(engine) == []                                                         # idempotent
        vault = crypto.Vault.create(tmp_path / "keys" / "keystore.json", crypto.generate_master_key())
        store = U.UserStore(engine, vault, clock=lambda: NOW)
        uid = store.create_user("pg.user@example.com", "pg phone", payment_reference="pay_PG123456")
        store.record_consent(uid, "terms", "2026-12")
        out = store.export_user(uid)
        assert out["user"]["email"] == "pg.user@example.com" and out["consent"][0]["what"] == "terms"
        with engine.connect() as c:
            raw = c.execute(select(U.AppUser.__table__)).one()
        assert "pg.user@example.com" not in str(raw) and raw.email.startswith("v1.u")
        with pytest.raises(U.DuplicateEmail):
            store.create_user("PG.user@example.com", "again")
        store.request_deletion(uid)
        logs = tmp_path / "logs"
        logs.mkdir()
        assert store.purge(log_dir=logs, now=NOW + timedelta(days=31))["accounts"] == 1
        with pytest.raises(U.UserNotFound):
            store.export_user(uid)
        assert not vault.has_user_key(uid)
        with engine.connect() as c:
            assert len(c.execute(select(U.AccountingRecord.__table__)).all()) == 2
    finally:
        with admin.begin() as c:
            c.execute(DropSchema(schema, cascade=True, if_exists=True))                              # only this schema
        admin.dispose()
