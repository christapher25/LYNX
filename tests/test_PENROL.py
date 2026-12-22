"""P-ENROL: the first passkey comes from a single-use, short-lived enrolment code. Software authenticator, SQLite in memory."""
import hashlib
import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from loguru import logger
from sqlalchemy import event, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).parent))
import api.main as api_main  # noqa: E402
import config  # noqa: E402
from api import ratelimit  # noqa: E402
from api.auth_types import AuthRefused  # noqa: E402
from api.privacy import enrolment  # noqa: E402
from scripts import issue_enrolment_code as cli  # noqa: E402
from test_R23_2c_passkeys import FakeStore, auth, clock, engine, make_user, store, svc, vault  # noqa: F401,E402
from webauthn_soft import SoftAuthenticator  # noqa: E402


def issue(engine, clock, uid):
    return enrolment.issue_code(engine, uid, clock=clock)


def rows(engine, table):
    with engine.connect() as c:
        return [tuple(r) for r in c.execute(text(f"select * from {table}"))]


def client(svc, limiter=None):
    return TestClient(api_main.create_app(snapshot_path=None, token_hashes_path=None, allowed_origins=[], auth_service=svc,
                                          limiter=limiter or ratelimit.Limiter(FakeStore())))


def enrol(c, code, au=None):
    au = au or SoftAuthenticator()
    r = c.post("/v1/auth/enrol/begin", json={"code": code})
    if r.status_code != 200:
        return r
    return c.post("/v1/auth/enrol/finish", json={"credential": au.register(r.text), "device_label": "Pixel"})


def test_a_code_registers_the_first_passkey_and_signs_the_user_in(svc, store, engine, clock):
    uid = make_user(store, tier="pro")
    c, au = client(svc), SoftAuthenticator()
    r = enrol(c, issue(engine, clock, uid), au)
    assert r.status_code == 200
    t = r.json()
    assert c.get("/v1/me", headers=auth(t["access_token"])).json() == {"user_id": uid, "tier": "pro"}
    assert c.post("/v1/auth/refresh", json={"refresh_token": t["refresh_token"]}).status_code == 200
    opts = c.post("/v1/auth/login/options").text                                                   # and the passkey signs in by itself afterwards
    assert c.post("/v1/auth/login/verify", json={"credential": au.sign_in(opts, uid)}).status_code == 200


def test_a_code_works_once(svc, store, engine, clock):
    code = issue(engine, clock, make_user(store))
    c = client(svc)
    assert c.post("/v1/auth/enrol/begin", json={"code": code}).status_code == 200
    assert c.post("/v1/auth/enrol/begin", json={"code": code}).status_code == 401


def test_an_expired_code_is_refused_and_the_ttl_comes_from_config(svc, store, engine, clock):
    assert 0 < config.ENROLMENT_CODE_TTL_S <= 24 * 3600
    code = issue(engine, clock, make_user(store))
    clock.advance(seconds=config.ENROLMENT_CODE_TTL_S)
    assert client(svc).post("/v1/auth/enrol/begin", json={"code": code}).status_code == 401


def test_every_refusal_looks_the_same(svc, store, engine, clock):
    used_uid, held_uid, gone_uid = (make_user(store, f"{n}@example.com") for n in "abc")
    used = issue(engine, clock, used_uid)
    held = issue(engine, clock, held_uid)
    gone = issue(engine, clock, gone_uid)
    old = issue(engine, clock, make_user(store, "d@example.com"))
    c = client(svc)
    c.post("/v1/auth/enrol/begin", json={"code": used})
    au = SoftAuthenticator()
    svc.finish_registration(held_uid, au.register(svc.begin_registration(held_uid)), "Other")      # got a passkey after the code was issued
    store.request_deletion(gone_uid)
    clock.advance(seconds=config.ENROLMENT_CODE_TTL_S)
    fresh_unknown = "x" * 43
    seen = {(r.status_code, r.content) for r in (c.post("/v1/auth/enrol/begin", json={"code": k}) for k in (used, old, held, gone, fresh_unknown))}
    assert seen == {(401, b"")}


def test_a_passkey_holder_and_a_pending_deletion_are_refused_within_the_ttl(svc, store, engine, clock):
    held_uid, gone_uid = make_user(store, "a@example.com"), make_user(store, "b@example.com")
    held, gone = issue(engine, clock, held_uid), issue(engine, clock, gone_uid)
    au = SoftAuthenticator()
    svc.finish_registration(held_uid, au.register(svc.begin_registration(held_uid)), "Other")
    store.request_deletion(gone_uid)
    for code in (held, gone):
        with pytest.raises(AuthRefused):
            svc.begin_enrolment(code)


def test_a_passkey_added_between_begin_and_finish_blocks_the_enrolment(svc, store, engine, clock):
    uid = make_user(store)
    au = SoftAuthenticator()
    opts = svc.begin_enrolment(issue(engine, clock, uid))
    other = SoftAuthenticator()
    svc.finish_registration(uid, other.register(svc.begin_registration(uid)), "Other")
    with pytest.raises(AuthRefused):
        svc.finish_enrolment(au.register(opts), "Pixel")
    assert len(rows(engine, "passkey_credential")) == 1 and not rows(engine, "auth_session")


def test_no_code_is_issued_to_a_user_who_cannot_use_it(svc, store, engine, clock):
    uid = make_user(store, "a@example.com")
    au = SoftAuthenticator()
    svc.finish_registration(uid, au.register(svc.begin_registration(uid)), "Pixel")
    gone = make_user(store, "b@example.com")
    store.request_deletion(gone)
    for bad in (uid, gone, "no-such-user"):
        with pytest.raises(enrolment.EnrolmentRefused):
            issue(engine, clock, bad)
    with pytest.raises(ValueError):
        enrolment.issue_code(engine, make_user(store, "c@example.com"), ttl_s=24 * 3600 + 1, clock=clock)


def test_a_new_code_replaces_the_old_one_and_its_open_ceremony(svc, store, engine, clock):
    uid = make_user(store)
    first = issue(engine, clock, uid)
    au = SoftAuthenticator()
    opts = svc.begin_enrolment(first)
    unused = issue(engine, clock, uid)
    with pytest.raises(AuthRefused):
        svc.finish_enrolment(au.register(opts), "Pixel")
    last = issue(engine, clock, uid)
    with pytest.raises(AuthRefused):
        svc.begin_enrolment(unused)
    assert svc.begin_enrolment(last)


def test_a_code_belongs_to_one_user(svc, store, engine, clock):
    a, b = make_user(store, "a@example.com"), make_user(store, "b@example.com")
    code = issue(engine, clock, a)
    assert enrol(client(svc), code).status_code == 200
    assert [r for r in rows(engine, "passkey_credential") if b in r] == [] and len(rows(engine, "passkey_credential")) == 1


def test_a_wrong_origin_fails_and_the_code_is_spent(svc, store, engine, clock):
    code = issue(engine, clock, make_user(store))
    c = client(svc)
    assert enrol(c, code, SoftAuthenticator(origin="https://evil.example")).status_code == 401
    assert not rows(engine, "passkey_credential") and c.post("/v1/auth/enrol/begin", json={"code": code}).status_code == 401


def test_the_enrolment_challenge_cannot_be_used_on_the_other_routes_and_back(svc, store, engine, clock):
    uid = make_user(store)
    au = SoftAuthenticator()
    opts = svc.begin_enrolment(issue(engine, clock, uid))
    with pytest.raises(AuthRefused):
        svc.finish_registration(uid, au.register(opts), "Pixel")
    with pytest.raises(AuthRefused):
        svc.finish_enrolment(au.register(svc.begin_registration(uid)), "Pixel")


def test_neither_the_database_nor_any_log_holds_the_code(svc, store, engine, clock, capsys):
    seen = []
    sink = logger.add(seen.append, level="DEBUG")
    try:
        uid = make_user(store)
        code = issue(engine, clock, uid)
        c = client(svc)
        enrol(c, code)
        c.post("/v1/auth/enrol/begin", json={"code": code})
    finally:
        logger.remove(sink)
    everything = json.dumps([rows(engine, t) for t in ("enrolment_code", "account_event", "auth_challenge")], default=str)
    assert code not in everything and code not in "".join(map(str, seen))
    issue(engine, clock, make_user(store, "b@example.com"))
    assert all(len(r[0]) == 64 for r in rows(engine, "enrolment_code"))


def test_only_the_hash_is_stored(store, engine, clock):
    code = issue(engine, clock, make_user(store))
    assert rows(engine, "enrolment_code")[0][0] == hashlib.sha256(code.encode()).hexdigest()


def test_deleting_the_account_removes_its_codes(store, engine, clock):
    uid = make_user(store)
    issue(engine, clock, uid)
    store.delete_user(uid)
    assert not rows(engine, "enrolment_code")


def test_the_enrolment_routes_are_sign_in_class_routes(svc, store, engine, clock):
    fake = FakeStore()
    c = client(svc, ratelimit.Limiter(fake, ratelimit.Limits(signin_per_window=3)))
    assert [c.post("/v1/auth/enrol/begin", json={"code": "nope"}).status_code for _ in range(5)] == [401, 401, 401, 429, 429]
    fake.down = True
    c2 = client(svc, ratelimit.Limiter(fake))
    for path in ("/v1/auth/enrol/begin", "/v1/auth/enrol/finish"):
        assert c2.post(path, json={"code": "nope"}).status_code == 503


def test_the_operator_cli_prints_the_code_once_and_logs_nothing(store, engine, clock, capsys):
    uid = make_user(store)
    seen = []
    sink = logger.add(seen.append, level="DEBUG")
    try:
        assert cli.main(["--user", uid], engine=engine) == 0
        out = capsys.readouterr().out.strip()
        assert cli.main(["--user", "no-such-user"], engine=engine) == 2
    finally:
        logger.remove(sink)
    assert len(out.splitlines()) == 1 and len(out) >= 22 and out not in "".join(map(str, seen))
    assert rows(engine, "enrolment_code")[0][0] == hashlib.sha256(out.encode()).hexdigest()


def test_finish_locks_the_user_row_then_checks_then_stores(svc, store, engine, clock, monkeypatch):
    """Two ceremonies can be open for one user; on PostgreSQL the row lock makes the second wait and then see the first one's passkey. SQLite ignores
    FOR UPDATE, so the statement is compiled for PostgreSQL and the order is observed."""
    uid = make_user(store)
    au = SoftAuthenticator()
    opts = svc.begin_enrolment(issue(engine, clock, uid))
    seen = []

    def watch(state):
        sql = str(state.statement.compile(dialect=postgresql.dialect()))
        if "FOR UPDATE" in sql:
            seen.append(("lock", "app_user" in sql))

    real_check, real_store = enrolment.may_enrol, svc._store_credential
    monkeypatch.setattr(enrolment, "may_enrol", lambda s, u: seen.append("check") or real_check(s, u))
    monkeypatch.setattr(svc, "_store_credential", lambda *a: seen.append("store") or real_store(*a))
    event.listen(Session, "do_orm_execute", watch)
    try:
        svc.finish_enrolment(au.register(opts), "Pixel")
    finally:
        event.remove(Session, "do_orm_execute", watch)
    assert seen == [("lock", True), "check", "store"]


@pytest.mark.parametrize("path, body", [
    ("/v1/auth/enrol/begin", b'{"code": "\\ud800"}'),
    ("/v1/auth/enrol/begin", b'{"code": "ab\\udfffcd"}'),
    ("/v1/auth/enrol/finish", b'{"credential": {"id": "\\ud800", "response": {"clientDataJSON": "\\ud800"}}, "device_label": "x"}'),
])
def test_a_lone_surrogate_is_a_client_error_never_a_server_error(svc, path, body):
    r = client(svc).post(path, content=body, headers={"content-type": "application/json"})
    assert 400 <= r.status_code < 500


def test_a_lone_surrogate_as_the_device_label_is_refused(svc, store, engine, clock):
    c, au = client(svc), SoftAuthenticator()
    opts = c.post("/v1/auth/enrol/begin", json={"code": issue(engine, clock, make_user(store))}).text
    body = json.dumps({"credential": au.register(opts), "device_label": "\ud800"}).encode("ascii")
    r = c.post("/v1/auth/enrol/finish", content=body, headers={"content-type": "application/json"})
    assert 400 <= r.status_code < 500 and not rows(engine, "passkey_credential")


def test_an_invalid_body_is_never_echoed_back(svc):
    r = client(svc).post("/v1/auth/enrol/begin", json={"code": "s" * 200})
    assert r.status_code == 422 and r.json() == {"detail": "invalid request"}


def test_a_surrogate_credential_id_at_sign_in_is_refused_not_a_server_error(svc):
    c, au = client(svc), SoftAuthenticator()
    cred = au.sign_in(c.post("/v1/auth/login/options").text, None)
    cred["id"] = "\ud800"
    r = c.post("/v1/auth/login/verify", content=json.dumps({"credential": cred}).encode("ascii"), headers={"content-type": "application/json"})
    assert r.status_code == 401
