"""P-ENROL TESTER: the code must not reach a log or a reply when something breaks, odd input never gives a 500, and both routes are limited."""
import base64
import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from loguru import logger
from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).parent))
import api.main as api_main  # noqa: E402
from api import ratelimit  # noqa: E402
from api.privacy import enrolment  # noqa: E402
from test_PENROL import client, issue, rows  # noqa: E402
from test_R23_2c_passkeys import FakeStore, clock, engine, make_user, store, svc, vault  # noqa: F401,E402
from webauthn_soft import SoftAuthenticator  # noqa: E402


@pytest.fixture
def said():
    lines = []
    sink = logger.add(lines.append, format="{message}\n{exception}", level="TRACE", diagnose=True, backtrace=True)
    yield lines
    logger.remove(sink)


def post(c, path, body: str):
    return c.post(path, content=body.encode("utf-8"), headers={"Content-Type": "application/json"})


@pytest.mark.parametrize("table", ["enrolment_code", "auth_challenge", "app_user"])
def test_a_broken_database_during_begin_puts_the_code_in_no_log_and_no_reply(svc, store, engine, clock, said, table):
    code = issue(engine, clock, make_user(store))
    with engine.connect() as c:
        c.execute(text(f"drop table {table}"))
        c.commit()
    app = api_main.create_app(snapshot_path=None, token_hashes_path=None, allowed_origins=[], auth_service=svc, limiter=ratelimit.Limiter(FakeStore()))
    r = TestClient(app, raise_server_exceptions=False).post("/v1/auth/enrol/begin", json={"code": code})
    assert r.status_code >= 500 and code.encode() not in r.content
    assert said and code not in "".join(said)


@pytest.mark.parametrize("body", [
    '{"code": "\\ud800"}', '{"code": "abc\\udfff"}', '{"code": ""}', '{"code": null}', '{"code": 5}', '{"code": ["x"]}', '{"code": {"a": 1}}',
    '{"code": "' + "x" * 129 + '"}', '{"code": "x", "user_id": "y"}', '{}', '[]', 'null', '{"code": ', '{"code": "\\u0000"}', '{"code": "é€"}',
])
def test_no_begin_body_gives_a_500_or_is_echoed(svc, said, body):
    r = post(client(svc), "/v1/auth/enrol/begin", body)
    assert r.status_code in (401, 422) and r.content in (b"", b'{"detail":"invalid request"}')


def _client_data(challenge="AAAA"):
    return base64.urlsafe_b64encode(json.dumps({"challenge": challenge}).encode()).decode().rstrip("=")


@pytest.mark.parametrize("credential", [
    {}, {"id": "x", "response": {}}, {"id": "x", "response": {"clientDataJSON": "\ud800"}}, {"id": "x", "response": {"clientDataJSON": 5}},
    {"id": "x", "response": {"clientDataJSON": _client_data()}}, {"id": "x", "response": {"clientDataJSON": _client_data("\ud800")}},
    {"id": "x", "response": {"clientDataJSON": base64.urlsafe_b64encode(b"[1]").decode()}},
    {"id": "x", "response": {"clientDataJSON": base64.urlsafe_b64encode(b'{"challenge": 7}').decode()}},
    {"id": "x", "response": {"clientDataJSON": base64.urlsafe_b64encode(b"\xff\xfe").decode()}},
    {"id": "x", "response": {"clientDataJSON": "é"}},
])
def test_no_finish_credential_gives_a_500(svc, said, credential):
    r = post(client(svc), "/v1/auth/enrol/finish", json.dumps({"credential": credential, "device_label": "d"}))
    assert r.status_code in (401, 422)


@pytest.mark.parametrize("field", ["attestationObject", "transports", "rawId", "type", "authenticatorAttachment"])
def test_a_bad_field_in_a_real_credential_is_refused_without_a_500_and_stores_nothing(svc, store, engine, clock, said, field):
    c, au = client(svc), SoftAuthenticator()
    opts = c.post("/v1/auth/enrol/begin", json={"code": issue(engine, clock, make_user(store))}).text
    cred = au.register(opts)
    cred = json.loads(cred) if isinstance(cred, str) else dict(cred)
    target = cred["response"] if field in ("attestationObject", "transports") else cred
    target[field] = "\ud800"
    r = post(c, "/v1/auth/enrol/finish", json.dumps({"credential": cred, "device_label": "d"}))
    assert r.status_code < 500
    if r.status_code != 200:
        assert rows(engine, "passkey_credential") == []


@pytest.mark.parametrize("path", ["/v1/auth/enrol/begin", "/v1/auth/enrol/finish"])
def test_both_routes_fail_closed_and_are_limited_as_sign_in_routes(svc, store, engine, clock, path):
    class Dead:
        def hit(self, key, window_s):
            raise ratelimit.StoreDown("x")
    code = issue(engine, clock, make_user(store))
    body = {"code": code} if path.endswith("begin") else {"credential": {}, "device_label": "d"}
    assert client(svc, ratelimit.Limiter(Dead())).post(path, json=body).status_code == 503
    assert len(rows(engine, "enrolment_code")) == 1                                        # a throttled request spends nothing
    c = client(svc, ratelimit.Limiter(FakeStore(), ratelimit.Limits(signin_per_window=0)))
    assert c.post(path, json=body).status_code == 429 and len(rows(engine, "enrolment_code")) == 1


def test_the_audit_event_and_the_tables_hold_no_code(svc, store, engine, clock, said):
    uid = make_user(store)
    code = issue(engine, clock, uid)
    everything = lambda: repr([rows(engine, t) for t in ("enrolment_code", "account_event", "auth_challenge", "app_user")])      # noqa: E731
    assert code not in everything() and enrolment.code_hash(code) in everything()
    client(svc).post("/v1/auth/enrol/begin", json={"code": code})
    assert code not in everything() and code not in "".join(said) and rows(engine, "enrolment_code") == []
