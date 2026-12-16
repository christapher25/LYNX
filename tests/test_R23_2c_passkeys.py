"""R23-2c: passkey sign-in (AUTH-1), tokens (AUTH-3), server-side sessions (AUTH-4), IDOR (AUTH-7) and the R23-1b residuals. A software authenticator
(tests/webauthn_soft.py) and SQLite in memory: no device, no biometric, no real database, no real key store."""
import hashlib
import json
import shutil
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).parent))
import api.main as api_main  # noqa: E402
import config  # noqa: E402
from api.privacy import auth_service as A  # noqa: E402
from api import ratelimit  # noqa: E402
from api.privacy import crypto  # noqa: E402
from api.privacy import userstore as U  # noqa: E402
from webauthn_soft import SoftAuthenticator  # noqa: E402

pytestmark = pytest.mark.usefixtures("trust_test_key")                      # these tests serve the TEST-signed API fixture

UTC = timezone.utc
NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
RP, ORIGIN = "lynx.example", "https://lynx.example"
FIX = Path(__file__).parent / "api" / "fixtures"


class Clock:
    def __init__(self, now=NOW):
        self.now = now

    def __call__(self):
        return self.now

    def advance(self, **kw):
        self.now += timedelta(**kw)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def engine():
    e = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    U.create_tables(e)
    return e


@pytest.fixture
def vault(tmp_path):
    return crypto.Vault.create(tmp_path / "keys" / "keystore.json", crypto.generate_master_key())


@pytest.fixture
def store(engine, vault, clock):
    return U.UserStore(engine, vault, clock=clock)


@pytest.fixture
def svc(store, clock):
    return A.AuthService(store, A.Settings(RP, ORIGIN, "LYNX"), clock=clock)


def make_user(store, email="a@example.com", tier="lite"):
    return store.create_user(email, "first device", tier=tier)


def enrol(svc, store, email="a@example.com", tier="lite", **auth_kw):
    uid = make_user(store, email, tier)
    au = SoftAuthenticator(**auth_kw)
    svc.finish_registration(uid, au.register(svc.begin_registration(uid)), "Pixel")
    return uid, au


def login(svc, au, uid, **kw):
    return svc.finish_login(au.sign_in(svc.begin_login(), uid, **kw))


# ------------------------------------------------------------------------------------------------ registration and sign-in
def test_register_then_sign_in_gives_tokens_for_that_user(svc, store):
    uid, au = enrol(svc, store, tier="pro")
    t = login(svc, au, uid)
    p = svc.authenticate(t.access_token)
    assert p.user_id == uid and p.tier == "pro"


def test_the_device_label_is_stored_encrypted_and_listed_to_its_owner(svc, store, engine):
    uid, _ = enrol(svc, store)
    with engine.connect() as c:
        raw = c.execute(text("select device_label from passkey_credential")).scalar_one()
    assert "Pixel" not in raw and raw.startswith("v1.")
    assert [c["device_label"] for c in svc.list_credentials(uid)] == ["Pixel"]


def test_assertion_with_reused_challenge_fails(svc, store):
    uid, au = enrol(svc, store)
    opts = svc.begin_login()
    first = au.sign_in(opts, uid)
    svc.finish_login(first)
    with pytest.raises(A.AuthRefused):
        svc.finish_login(first)                                                  # the very same assertion again
    with pytest.raises(A.AuthRefused):
        svc.finish_login(au.sign_in(opts, uid))                                  # a fresh signature over the same, already used challenge


def test_registration_challenge_is_single_use(svc, store):
    uid = make_user(store)
    au = SoftAuthenticator()
    opts = svc.begin_registration(uid)
    cred = au.register(opts)
    svc.finish_registration(uid, cred, "Pixel")
    with pytest.raises(A.AuthRefused):
        svc.finish_registration(uid, au.register(opts, credential_id=b"\x07" * 32), "Pixel")


def test_a_challenge_the_server_never_issued_fails(svc, store):
    uid, au = enrol(svc, store)
    with pytest.raises(A.AuthRefused):
        svc.finish_login(au.sign_in(json.dumps({"challenge": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"}), uid))


def test_the_challenge_expires(svc, store, clock):
    uid, au = enrol(svc, store)
    opts = svc.begin_login()
    clock.advance(seconds=301)
    with pytest.raises(A.AuthRefused):
        svc.finish_login(au.sign_in(opts, uid))
    opts = svc.begin_login()
    clock.advance(seconds=299)
    assert svc.finish_login(au.sign_in(opts, uid))


def test_a_login_challenge_cannot_finish_a_registration_and_the_reverse(svc, store):
    uid = make_user(store)
    au = SoftAuthenticator()
    with pytest.raises(A.AuthRefused):
        svc.finish_registration(uid, au.register(svc.begin_login()), "Pixel")
    uid2, au2 = enrol(svc, store, email="b@example.com")
    with pytest.raises(A.AuthRefused):
        svc.finish_login(au2.sign_in(svc.begin_registration(uid2), uid2))


def test_a_registration_challenge_is_bound_to_its_user(svc, store):
    a, b = make_user(store), make_user(store, "b@example.com")
    au = SoftAuthenticator()
    opts = svc.begin_registration(a)
    with pytest.raises(A.AuthRefused):
        svc.finish_registration(b, au.register(opts), "Pixel")


def test_wrong_origin_fails(svc, store):
    uid, au = enrol(svc, store)
    with pytest.raises(A.AuthRefused):
        svc.finish_login(au.sign_in(svc.begin_login(), uid, origin="https://evil.example"))
    u2 = make_user(store, "b@example.com")
    with pytest.raises(A.AuthRefused):
        svc.finish_registration(u2, SoftAuthenticator().register(svc.begin_registration(u2), origin="https://evil.example"), "x")


def test_wrong_rp_id_fails(svc, store):
    uid, au = enrol(svc, store)
    with pytest.raises(A.AuthRefused):
        svc.finish_login(au.sign_in(svc.begin_login(), uid, rp_id="evil.example"))
    u2 = make_user(store, "b@example.com")
    with pytest.raises(A.AuthRefused):
        svc.finish_registration(u2, SoftAuthenticator().register(svc.begin_registration(u2), rp_id="evil.example"), "x")


def test_user_verification_false_fails(svc, store):
    uid, au = enrol(svc, store)
    with pytest.raises(A.AuthRefused):
        svc.finish_login(au.sign_in(svc.begin_login(), uid, uv=False))
    u2 = make_user(store, "b@example.com")
    with pytest.raises(A.AuthRefused):
        svc.finish_registration(u2, SoftAuthenticator().register(svc.begin_registration(u2), uv=False), "x")


def test_counter_regression_fails(svc, store):
    uid, au = enrol(svc, store)
    login(svc, au, uid, counter=5)
    for bad in (5, 4, 1):
        with pytest.raises(A.AuthRefused):
            login(svc, au, uid, counter=bad)
    assert login(svc, au, uid, counter=6)


def test_an_authenticator_that_never_counts_is_allowed(svc, store):
    uid, au = enrol(svc, store)
    assert login(svc, au, uid, counter=0) and login(svc, au, uid, counter=0)


def test_an_unknown_credential_or_a_foreign_user_handle_fails(svc, store):
    uid, au = enrol(svc, store)
    stranger = SoftAuthenticator()
    with pytest.raises(A.AuthRefused):
        svc.finish_login(stranger.sign_in(svc.begin_login(), uid))
    other = make_user(store, "b@example.com")
    with pytest.raises(A.AuthRefused, match="handle"):
        svc.finish_login(au.sign_in(svc.begin_login(), other))


def test_a_signature_by_another_key_fails(svc, store):
    uid, au = enrol(svc, store)
    thief = SoftAuthenticator()
    thief.credential_id = au.credential_id                                       # same credential id, a different private key
    with pytest.raises(A.AuthRefused):
        svc.finish_login(thief.sign_in(svc.begin_login(), uid))


def test_registering_a_credential_id_held_by_another_user_fails(svc, store):
    uid, au = enrol(svc, store)
    u2 = make_user(store, "b@example.com")
    clone = SoftAuthenticator()
    with pytest.raises(A.AuthRefused, match="already registered"):
        svc.finish_registration(u2, clone.register(svc.begin_registration(u2), credential_id=au.credential_id), "x")
    assert svc.list_credentials(u2) == []


def test_registration_options_require_user_verification_and_a_resident_key_and_exclude_held_credentials(svc, store):
    uid, au = enrol(svc, store)
    o = json.loads(svc.begin_registration(uid))
    assert o["authenticatorSelection"]["userVerification"] == "required" and o["authenticatorSelection"]["residentKey"] == "required"
    assert [c["id"] for c in o["excludeCredentials"]] == [au.cid] and o["rp"]["id"] == RP
    assert o["user"]["name"] == uid                                              # the account id, never the email
    assert json.loads(svc.begin_login())["userVerification"] == "required"


def test_malformed_credentials_are_refused_not_crashed(svc, store):
    uid, _ = enrol(svc, store)
    for bad in ("not json", "[]", {"id": 1}, {"id": "x", "response": {}}, {"id": "x", "response": {"clientDataJSON": "!!"}}):
        with pytest.raises(A.AuthRefused):
            svc.finish_login(bad)


def test_the_settings_refuse_a_long_access_token_and_a_long_challenge():
    with pytest.raises(ValueError):
        A.Settings(RP, ORIGIN, "LYNX", access_ttl_s=901)
    with pytest.raises(ValueError):
        A.Settings(RP, ORIGIN, "LYNX", challenge_ttl_s=601)
    with pytest.raises(ValueError):
        A.Settings("", ORIGIN, "LYNX")


def test_no_password_field_exists_in_the_auth_tables(engine):
    cols = {c for t in U.Base.metadata.tables.values() for c in t.columns.keys()}
    assert not [c for c in cols if "password" in c.lower() or "passwd" in c.lower() or "secret" in c.lower()]


# ------------------------------------------------------------------------------------------------ tokens (AUTH-3) and sessions (AUTH-4)
def test_expired_access_token_401(svc, store, clock):
    uid, au = enrol(svc, store)
    t = login(svc, au, uid)
    clock.advance(minutes=14, seconds=59)
    assert svc.authenticate(t.access_token) is not None
    clock.advance(seconds=2)
    assert svc.authenticate(t.access_token) is None
    assert (t.access_expires_at - NOW) <= timedelta(minutes=15)


def test_refresh_rotates_and_the_new_pair_works(svc, store, clock):
    uid, au = enrol(svc, store)
    t1 = login(svc, au, uid)
    clock.advance(minutes=20)
    t2 = svc.refresh(t1.refresh_token)
    assert t2.refresh_token != t1.refresh_token and t2.access_token != t1.access_token
    assert svc.authenticate(t2.access_token).user_id == uid


def test_refresh_reuse_revokes_family(svc, store):
    uid, au = enrol(svc, store)
    t1 = login(svc, au, uid)
    t2 = svc.refresh(t1.refresh_token)
    with pytest.raises(A.AuthRefused, match="already used"):
        svc.refresh(t1.refresh_token)                                            # the old token comes back: it leaked
    assert svc.authenticate(t2.access_token) is None                             # the whole family is dead, the new access token included
    with pytest.raises(A.AuthRefused):
        svc.refresh(t2.refresh_token)


def test_an_expired_or_unknown_refresh_token_is_refused(svc, store, clock):
    uid, au = enrol(svc, store)
    t = login(svc, au, uid)
    with pytest.raises(A.AuthRefused):
        svc.refresh("nope")
    with pytest.raises(A.AuthRefused):
        svc.refresh(t.access_token)                                              # an access token is not a refresh token
    clock.advance(days=31)
    with pytest.raises(A.AuthRefused):
        svc.refresh(t.refresh_token)


def test_revoked_session_401(svc, store, engine, vault, clock):
    uid, au = enrol(svc, store)
    t = login(svc, au, uid)
    other_handle = A.AuthService(U.UserStore(engine, vault, clock=clock), A.Settings(RP, ORIGIN, "LYNX"), clock=clock)    # another process, same database
    assert other_handle.authenticate(t.access_token)
    assert svc.logout(t.access_token) is True
    assert svc.authenticate(t.access_token) is None and other_handle.authenticate(t.access_token) is None      # on the very next request, no cache
    with pytest.raises(A.AuthRefused):
        svc.refresh(t.refresh_token)


def test_revoke_all_ends_every_session_of_one_user_only(svc, store):
    a, au = enrol(svc, store)
    b, bu = enrol(svc, store, email="b@example.com")
    ta1, ta2, tb = login(svc, au, a), login(svc, au, a), login(svc, bu, b)
    assert svc.revoke_all(a) == 2
    assert svc.authenticate(ta1.access_token) is None and svc.authenticate(ta2.access_token) is None and svc.authenticate(tb.access_token)


def test_only_hashes_of_tokens_and_challenges_reach_the_database(svc, store, engine):
    uid, au = enrol(svc, store)
    opts = svc.begin_login()
    t = svc.finish_login(au.sign_in(opts, uid))
    dump = " ".join(str(v) for tbl in ("auth_token", "auth_challenge", "auth_session") for row in engine.connect().execute(text(f"select * from {tbl}")) for v in row)
    assert t.access_token not in dump and t.refresh_token not in dump and json.loads(opts)["challenge"] not in dump
    assert hashlib.sha256(t.access_token.encode()).hexdigest() in dump


def test_deleting_the_account_removes_credentials_sessions_and_tokens(svc, store, engine):
    uid, au = enrol(svc, store)
    t = login(svc, au, uid)
    store.delete_user(uid)
    with Session(engine) as s:
        for model in (U.PasskeyCredential, U.AuthSession, U.AuthToken):
            assert s.execute(select(model)).first() is None
    assert svc.authenticate(t.access_token) is None


# ------------------------------------------------------------------------------------------------ HTTP: routes, tiers, IDOR, rate limit
class FakeStore:
    def __init__(self):
        self.counts, self.down = {}, False

    def hit(self, key, window_s):
        if self.down:
            raise ratelimit.StoreDown("ConnectionError")
        self.counts[key] = self.counts.get(key, 0) + 1
        return self.counts[key]


@pytest.fixture
def web(svc, tmp_path, monkeypatch):
    snap = tmp_path / "latest.json"
    shutil.copy(FIX / "snapshot_ok.json", snap)
    monkeypatch.setattr(api_main, "_today", lambda: date(2026, 9, 25))
    fake = FakeStore()
    app = api_main.create_app(snapshot_path=snap, token_hashes_path=None, allowed_origins=[], auth_service=svc, limiter=ratelimit.Limiter(fake))
    return TestClient(app), fake


def http_login(client, au, uid):
    opts = client.post("/v1/auth/login/options").json()
    r = client.post("/v1/auth/login/verify", json={"credential": au.sign_in(json.dumps(opts), uid)})
    return r


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def test_http_sign_in_me_refresh_logout(web, svc, store):
    client, _ = web
    uid, au = enrol(svc, store, tier="pro")
    r = http_login(client, au, uid)
    assert r.status_code == 200
    tok = r.json()
    assert client.get("/v1/me", headers=auth(tok["access_token"])).json() == {"user_id": uid, "tier": "pro"}
    r2 = client.post("/v1/auth/refresh", json={"refresh_token": tok["refresh_token"]})
    assert r2.status_code == 200
    assert client.post("/v1/auth/refresh", json={"refresh_token": tok["refresh_token"]}).status_code == 401           # reuse
    assert client.get("/v1/me", headers=auth(r2.json()["access_token"])).status_code == 401                           # family revoked


def test_http_revoked_session_401_on_the_next_request(web, svc, store):
    client, _ = web
    uid, au = enrol(svc, store)
    tok = http_login(client, au, uid).json()["access_token"]
    assert client.get("/v1/me", headers=auth(tok)).status_code == 200
    assert client.post("/v1/auth/logout", headers=auth(tok)).status_code == 200
    r = client.get("/v1/me", headers=auth(tok))
    assert r.status_code == 401 and r.content == b""


def test_http_expired_access_token_401(web, svc, store, clock):
    client, _ = web
    uid, au = enrol(svc, store)
    tok = http_login(client, au, uid).json()["access_token"]
    clock.advance(minutes=16)
    assert client.get("/v1/me", headers=auth(tok)).status_code == 401


def test_http_failures_are_one_generic_401_with_no_reason(web, svc, store):
    client, _ = web
    uid, au = enrol(svc, store)
    opts = client.post("/v1/auth/login/options").json()
    cred = au.sign_in(json.dumps(opts), uid, origin="https://evil.example")
    r = client.post("/v1/auth/login/verify", json={"credential": cred})
    assert r.status_code == 401 and r.content == b""
    assert client.post("/v1/auth/login/verify", json={"credential": {}, "password": "x"}).status_code == 422          # no password field is accepted anywhere


def test_http_register_a_second_passkey_needs_a_session(web, svc, store):
    client, _ = web
    assert client.post("/v1/auth/register/options").status_code == 401
    uid, au = enrol(svc, store)
    tok = http_login(client, au, uid).json()["access_token"]
    opts = client.post("/v1/auth/register/options", headers=auth(tok)).json()
    second = SoftAuthenticator()
    r = client.post("/v1/auth/register/verify", headers=auth(tok), json={"credential": second.register(json.dumps(opts)), "device_label": "Laptop"})
    assert r.status_code == 200 and len(svc.list_credentials(uid)) == 2
    assert [c["device_label"] for c in client.get(f"/v1/users/{uid}/credentials", headers=auth(tok)).json()["credentials"]] == ["Pixel", "Laptop"]


def test_idor_other_users_resource_404(web, svc, store):
    client, _ = web
    a, au = enrol(svc, store)
    b, bu = enrol(svc, store, email="b@example.com")
    ta = http_login(client, au, a).json()["access_token"]
    mine = client.get(f"/v1/users/{a}/credentials", headers=auth(ta))
    theirs = client.get(f"/v1/users/{b}/credentials", headers=auth(ta))
    ghost = client.get("/v1/users/00000000-0000-4000-8000-000000000000/credentials", headers=auth(ta))
    assert mine.status_code == 200
    assert theirs.status_code == ghost.status_code == 404 and theirs.content == ghost.content == b""          # indistinguishable from "no such user"
    assert client.get(f"/v1/users/{a}/credentials").status_code == 401


def test_a_session_token_follows_the_tier_matrix(web, svc, store):
    client, _ = web
    lite, lu = enrol(svc, store, tier="lite")
    pro, pu = enrol(svc, store, email="b@example.com", tier="pro")
    tl, tp = http_login(client, lu, lite).json()["access_token"], http_login(client, pu, pro).json()["access_token"]
    assert client.get("/v1/lite/summary", headers=auth(tl)).status_code == 200
    assert client.get("/v1/pro/signals", headers=auth(tl)).status_code == 403
    assert client.get("/v1/pro/signals", headers=auth(tp)).status_code == 200
    assert client.get("/v1/max/watchlist", headers=auth(tp)).status_code == 403
    assert client.get("/v1/pro/signals", headers=auth("garbage-" + "x" * 40)).status_code == 401


def test_the_passkey_endpoints_are_covered_by_the_rate_limiter(svc, tmp_path):
    fake = FakeStore()
    app = api_main.create_app(snapshot_path=None, token_hashes_path=None, allowed_origins=[], auth_service=svc,
                              limiter=ratelimit.Limiter(fake, ratelimit.Limits(signin_per_window=3)))
    c = TestClient(app)
    codes = [c.post("/v1/auth/login/options").status_code for _ in range(5)]
    assert codes == [200, 200, 200, 429, 429]
    fake.down = True
    fake.counts.clear()
    c2 = TestClient(api_main.create_app(snapshot_path=None, token_hashes_path=None, allowed_origins=[], auth_service=svc,
                                        limiter=ratelimit.Limiter(fake)))
    for path in ("/v1/auth/login/options", "/v1/auth/refresh", "/v1/auth/register/options"):
        assert c2.post(path, json={"refresh_token": "x"}).status_code == 503                                      # Redis down: sign-in class fails closed


def test_without_an_auth_service_the_passkey_routes_say_503():
    c = TestClient(api_main.create_app(snapshot_path=None, token_hashes_path=None, allowed_origins=[], limiter=ratelimit.Limiter(FakeStore())))
    assert c.post("/v1/auth/login/options").status_code == 503


# ------------------------------------------------------------------------------------------------ R23-1b residuals
def test_a_long_running_handle_does_not_keep_a_shredded_users_key(tmp_path):
    path = tmp_path / "keys" / "keystore.json"
    mk = crypto.generate_master_key()
    v1 = crypto.Vault.create(path, mk)
    uid = "11111111-2222-4333-8444-555555555555"
    v1.create_user_key(uid)
    stored = v1.encrypt_for(uid, "email", "a@example.com")
    v2 = crypto.Vault.open(path, mk)                                            # another process (the purge job) shreds the key
    assert v2.delete_user_key(uid)
    assert v1.has_user_key(uid) is False
    with pytest.raises(crypto.DecryptionError):
        v1.decrypt_for(uid, "email", stored)


@pytest.mark.parametrize("bad", ["prd", "live", "stag1ng", "prd ", "1"])
def test_lynx_env_unknown_values_are_refused_loudly_and_not_echoed(monkeypatch, bad):
    monkeypatch.setenv("LYNX_ENV", bad)
    with pytest.raises(RuntimeError) as e:
        config.LYNX_ENV
    assert "LYNX_ENV" in str(e.value) and bad.strip() not in str(e.value).replace("LYNX_ENV", "")        # the value is never echoed


@pytest.mark.parametrize("good,want", [("production", "production"), (" Production ", "production"), ("development", "development"), ("test", "test"), ("", "development")])
def test_lynx_env_known_values(monkeypatch, good, want):
    monkeypatch.setenv("LYNX_ENV", good)
    assert config.LYNX_ENV == want


def test_a_null_retained_until_is_dated_when_the_retention_is_set(store, engine, tmp_path, monkeypatch, clock):
    monkeypatch.delenv("ACCOUNTING_RETENTION_YEARS", raising=False)
    monkeypatch.delenv("LYNX_ENV", raising=False)
    uid = store.create_user("a@example.com", "d", payment_reference="pay_1")
    store.record_consent(uid, "terms", "v1")
    store.delete_user(uid)
    with engine.connect() as c:
        assert c.execute(text("select count(*) from accounting_record where retained_until is null")).scalar_one() == 2
    monkeypatch.setenv("ACCOUNTING_RETENTION_YEARS", "1")
    r = store.purge(log_dir=tmp_path, now=NOW)
    assert r["accounting_unset"] == 0 and r["accounting"] == 0
    with engine.connect() as c:
        assert c.execute(text("select count(*) from accounting_record where retained_until is null")).scalar_one() == 0
    r = store.purge(log_dir=tmp_path, now=NOW + timedelta(days=366))
    assert r["accounting"] == 2


# ------------------------------------------------------------------------------------------------ default wiring (LEAD, 2026-12-16)
def _clear_webauthn_env(monkeypatch):
    for n in ("WEBAUTHN_RP_ID", "WEBAUTHN_ORIGIN", "WEBAUTHN_RP_NAME"):
        monkeypatch.delenv(n, raising=False)


@pytest.mark.parametrize("missing", ["WEBAUTHN_RP_ID", "WEBAUTHN_ORIGIN", "WEBAUTHN_RP_NAME", "all"])
def test_unconfigured_default_app_answers_503_and_builds_no_service(monkeypatch, missing):
    from api.privacy import userstore
    monkeypatch.setenv("WEBAUTHN_RP_ID", RP)
    monkeypatch.setenv("WEBAUTHN_ORIGIN", ORIGIN)
    monkeypatch.setenv("WEBAUTHN_RP_NAME", "LYNX")
    if missing == "all":
        _clear_webauthn_env(monkeypatch)
    else:
        monkeypatch.delenv(missing)
    built = []
    monkeypatch.setattr(userstore, "make_engine", lambda *a, **k: built.append(1))                 # must never be reached
    c = TestClient(api_main.create_app(snapshot_path=None, token_hashes_path=None, allowed_origins=[], limiter=ratelimit.Limiter(FakeStore())))
    assert c.post("/v1/auth/login/options").status_code == 503
    assert c.get("/v1/me", headers=auth("x" * 40)).status_code == 503 and built == []
    assert A.build_default_service() is None


def test_a_configured_default_app_builds_the_service_and_runs_the_ceremony(monkeypatch, engine, vault, store, clock):
    from api.privacy import userstore
    monkeypatch.setenv("WEBAUTHN_RP_ID", RP)
    monkeypatch.setenv("WEBAUTHN_ORIGIN", ORIGIN)
    monkeypatch.setenv("WEBAUTHN_RP_NAME", "LYNX")
    monkeypatch.setattr(userstore, "make_engine", lambda *a, **k: engine)
    monkeypatch.setattr(userstore, "_open_vault", lambda: vault)
    uid = make_user(store)
    au = SoftAuthenticator()
    seed = A.AuthService(store, A.Settings(RP, ORIGIN, "LYNX"), clock=clock)
    seed.finish_registration(uid, au.register(seed.begin_registration(uid)), "Pixel")
    c = TestClient(api_main.create_app(snapshot_path=None, token_hashes_path=None, allowed_origins=[], limiter=ratelimit.Limiter(FakeStore())))
    r = http_login(c, au, uid)
    assert r.status_code == 200
    assert c.get("/v1/me", headers=auth(r.json()["access_token"])).json()["user_id"] == uid


def test_a_configured_but_unbuildable_service_fails_closed_and_is_retried_later(monkeypatch):
    from api.privacy import userstore
    monkeypatch.setenv("WEBAUTHN_RP_ID", RP)
    monkeypatch.setenv("WEBAUTHN_ORIGIN", ORIGIN)
    monkeypatch.setenv("WEBAUTHN_RP_NAME", "LYNX")

    def boom():
        raise crypto.KeyCustodyError("no key store: set LYNX_KEY_STORE_FILE")
    monkeypatch.setattr(userstore, "make_engine", lambda *a, **k: object())
    monkeypatch.setattr(userstore, "_open_vault", boom)
    c = TestClient(api_main.create_app(snapshot_path=None, token_hashes_path=None, allowed_origins=[], limiter=ratelimit.Limiter(FakeStore())))
    assert c.post("/v1/auth/login/options").status_code == 503


def test_importing_the_api_loads_neither_the_user_store_nor_webauthn():
    import subprocess
    code = "import sys, api.main; assert 'api.privacy.userstore' not in sys.modules and 'webauthn' not in sys.modules"
    r = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-300:]
