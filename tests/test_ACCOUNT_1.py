"""ACCOUNT-1: consent, data export and account deletion over the API. The user comes from the access token only; a static token has no account;
deletion needs a fresh passkey assertion of that same user. Synthetic data, in-memory SQLite."""
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

import api.main as api_main
from api import ratelimit
from tests.test_R23_2c_passkeys import (FakeStore, auth, clock, engine, enrol, login, store, svc, vault, web)  # noqa: F401 - fixtures

pytestmark = pytest.mark.usefixtures("trust_test_key")

ROUTES = [("get", "/v1/me/consent"), ("post", "/v1/me/consent"), ("post", "/v1/me/consent/withdraw"), ("get", "/v1/me/export"),
          ("post", "/v1/me/delete/options"), ("post", "/v1/me/delete")]
BODIES = {"/v1/me/consent": {"what": "privacy_policy", "version": "2026-12-22"}, "/v1/me/consent/withdraw": {"what": "privacy_policy"},
          "/v1/me/delete": {"credential": {"id": "x"}}}
POLICY = BODIES["/v1/me/consent"]


def call(c, method, path, headers=None):
    kw = {"headers": headers or {}}
    if method == "post" and path in BODIES:
        kw["json"] = BODIES[path]
    return getattr(c, method)(path, **kw)


@pytest.fixture
def two(web, svc, store):  # noqa: F811
    client, fake = web
    out = []
    for email, tier in (("a@example.com", "lite"), ("b@example.com", "pro")):
        uid, au = enrol(svc, store, email, tier)
        out.append((uid, au, auth(login(svc, au, uid).access_token)))
    return client, fake, out


def rows(engine, table, column, uid):  # noqa: F811
    with engine.connect() as c:
        return c.execute(text(f"select count(*) from {table} where {column} = :u"), {"u": uid}).scalar_one()


@pytest.mark.parametrize("method,path", ROUTES)
def test_no_token_a_wrong_token_and_a_refresh_token_are_401(two, svc, method, path):  # noqa: F811
    client, _, [(uid, au, _), _] = two
    refresh = login(svc, au, uid).refresh_token
    for headers in ({}, auth("nope"), auth(refresh)):
        assert call(client, method, path, headers).status_code == 401


@pytest.mark.parametrize("method,path", ROUTES)
def test_a_static_token_has_no_account(svc, tmp_path, method, path):  # noqa: F811
    import hashlib
    token = "static-token-0123456789abcdefghijklmnopqrstuv"
    table = tmp_path / "tokens.json"
    table.write_text(json.dumps({hashlib.sha256(token.encode()).hexdigest(): "pro"}), encoding="utf-8")
    c = TestClient(api_main.create_app(snapshot_path=None, token_hashes_path=table, allowed_origins=[], auth_service=svc,
                                       limiter=ratelimit.Limiter(FakeStore())))
    assert call(c, method, path, auth(token)).status_code == 401


@pytest.mark.parametrize("method,path", ROUTES)
def test_every_route_is_counted_by_the_rate_limiter(two, method, path):
    client, fake, [(_, _, a), _] = two
    before = sum(fake.counts.values())
    call(client, method, path, a)
    assert sum(fake.counts.values()) > before


def test_consent_is_recorded_once_listed_and_withdrawn(two, engine):  # noqa: F811
    client, _, [(uid, _, a), (other, _, b)] = two
    for _ in range(3):
        assert client.post("/v1/me/consent", json=POLICY, headers=a).status_code == 200
    assert rows(engine, "consent_record", "user_id", uid) == 1 and rows(engine, "consent_record", "user_id", other) == 0
    [c] = client.get("/v1/me/consent", headers=a).json()["consent"]
    assert c["what"] == "privacy_policy" and c["version"] == "2026-12-22" and c["withdrawn_at"] is None
    assert client.get("/v1/me/consent", headers=b).json() == {"consent": []}
    assert client.post("/v1/me/consent/withdraw", json={"what": "privacy_policy"}, headers=a).status_code == 200
    assert client.get("/v1/me/consent", headers=a).json()["consent"][0]["withdrawn_at"] is not None


@pytest.mark.parametrize("body", [{"what": "a@example.com", "version": "1"}, {"what": "other", "version": "1"}, {"what": "terms", "version": "a b"},
                                  {"what": "terms", "version": "x" * 33}, {"what": "terms"}, {"what": "terms", "version": "1", "user_id": "u"}])
def test_consent_takes_only_known_names_and_short_versions(two, engine, body):  # noqa: F811
    client, _, [(uid, _, a), _] = two
    assert client.post("/v1/me/consent", json=body, headers=a).status_code == 422
    assert rows(engine, "consent_record", "user_id", uid) == 0


def test_export_is_the_callers_own_data_and_nothing_of_anyone_else(two):
    client, _, [(uid, _, a), (other, _, b)] = two
    client.post("/v1/me/consent", json=POLICY, headers=b)
    r = client.get(f"/v1/me/export?user_id={other}", headers=a)
    body = r.json()
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    assert body["user"]["id"] == uid and body["user"]["email"] == "a@example.com" and body["consent"] == []
    assert [p["device_label"] for p in body["passkeys"]] == ["Pixel"]
    assert other not in r.text and "b@example.com" not in r.text


def _assertion(client, au, uid, headers):
    opts = client.post("/v1/me/delete/options", headers=headers)
    assert opts.status_code == 200
    return {"credential": au.sign_in(json.dumps(opts.json()), uid)}


def test_delete_needs_this_users_fresh_passkey(two, svc, engine, store):  # noqa: F811
    client, _, [(uid, au, a), (other, au_b, b)] = two
    assert client.post("/v1/me/delete", json={"confirm": True}, headers=a).status_code == 422
    assert client.post("/v1/me/delete", json={"user_id": other, **_assertion(client, au, uid, a)}, headers=a).status_code == 422
    # a sign-in challenge is not a deletion challenge
    login_opts = client.post("/v1/auth/login/options").json()
    assert client.post("/v1/me/delete", json={"credential": au.sign_in(json.dumps(login_opts), uid)}, headers=a).status_code == 401
    # another user's passkey over the caller's challenge
    opts = client.post("/v1/me/delete/options", headers=a).json()
    assert client.post("/v1/me/delete", json={"credential": au_b.sign_in(json.dumps(opts), other)}, headers=a).status_code == 401
    # the caller's own passkey over another user's challenge
    opts_b = client.post("/v1/me/delete/options", headers=b).json()
    assert client.post("/v1/me/delete", json={"credential": au.sign_in(json.dumps(opts_b), uid)}, headers=a).status_code == 401
    assert rows(engine, "app_user", "id", uid) == 1 and rows(engine, "app_user", "id", other) == 1


def test_delete_removes_the_account_ends_its_sessions_and_leaves_the_other(two, engine):  # noqa: F811
    client, _, [(uid, au, a), (other, _, b)] = two
    body = _assertion(client, au, uid, a)
    r = client.post("/v1/me/delete", json=body, headers=a)
    assert r.status_code == 200 and r.json() == {"status": "deleted"}
    assert rows(engine, "app_user", "id", uid) == 0 and rows(engine, "passkey_credential", "user_id", uid) == 0
    assert rows(engine, "auth_session", "user_id", uid) == 0
    assert client.get("/v1/me", headers=a).status_code == 401 and client.post("/v1/me/delete", json=body, headers=a).status_code == 401
    assert client.get("/v1/me", headers=b).status_code == 200 and rows(engine, "app_user", "id", other) == 1


@pytest.mark.parametrize("method,path", ROUTES)
def test_with_the_limiter_down_every_account_route_is_closed(two, method, path):
    client, fake, [(_, _, a), _] = two
    fake.down = True
    assert call(client, method, path, a).status_code == 503


def test_an_account_that_has_just_gone_is_401_not_500(two, svc, store):  # noqa: F811
    client, _, [(uid, _, a), _] = two
    principal = svc.authenticate(a["Authorization"].split()[1])
    store.delete_user(uid)
    svc.authenticate = lambda token: principal                  # the token check ran just before the deletion
    for path in ("/v1/me/export", "/v1/me/consent"):
        assert client.get(path, headers=a).status_code == 401
    assert client.post("/v1/me/consent/withdraw", json={"what": "terms"}, headers=a).status_code == 401


def test_the_risk_disclosure_can_be_accepted_and_withdrawn(two, engine):  # noqa: F811
    """Owner 2026-12-23: a user accepts that signals are information, not advice. It is in both closed lists."""
    client, _, [(uid, _, a), _] = two
    assert client.post("/v1/me/consent", json={"what": "risk_disclosure", "version": "1"}, headers=a).status_code == 200
    assert client.post("/v1/me/consent/withdraw", json={"what": "risk_disclosure"}, headers=a).status_code == 200
    [c] = client.get("/v1/me/consent", headers=a).json()["consent"]
    assert c["what"] == "risk_disclosure" and c["withdrawn_at"] is not None and rows(engine, "consent_record", "user_id", uid) == 1
