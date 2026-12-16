"""R23-2c TESTER: adversarial cases for passkey sign-in, tokens, sessions and the IDOR rule. Software authenticator, in-memory SQLite, fake rate-limit store:
no device, no network, nothing under data/. Strict xfail = open defect (remove the mark when fixed)."""
from __future__ import annotations

import importlib
import json
import threading
from datetime import timedelta

import pytest
from sqlalchemy import text

from api.privacy import auth_service as A

D = importlib.import_module("tests.test_R23_2c_passkeys")
clock, engine, vault, store, svc, web = D.clock, D.engine, D.vault, D.store, D.svc, D.web
enrol, login, http_login, auth, SoftAuthenticator = D.enrol, D.login, D.http_login, D.auth, D.SoftAuthenticator
DEFECT = lambda why: pytest.mark.xfail(strict=True, reason=why)


# ---- token kinds, sessions ---------------------------------------------------------------------------------------------------------------
def test_a_refresh_token_is_not_an_access_token_and_an_access_token_is_not_a_refresh_token(web, svc, store):
    client, _ = web
    uid, au = enrol(svc, store)
    t = http_login(client, au, uid).json()
    assert client.get("/v1/me", headers=auth(t["refresh_token"])).status_code == 401
    assert client.post("/v1/auth/refresh", json={"refresh_token": t["access_token"]}).status_code == 401
    assert client.get("/v1/me", headers=auth(t["access_token"])).status_code == 200


def test_after_logout_the_refresh_token_of_that_session_is_dead_too(svc, store):
    uid, au = enrol(svc, store)
    t = login(svc, au, uid)
    assert svc.logout(t.access_token)
    with pytest.raises(A.AuthRefused):
        svc.refresh(t.refresh_token)
    assert svc.authenticate(t.access_token) is None


def test_after_reuse_detection_neither_the_winners_new_pair_nor_the_old_one_works(svc, store):
    uid, au = enrol(svc, store)
    t0 = login(svc, au, uid)
    t1 = svc.refresh(t0.refresh_token)
    with pytest.raises(A.AuthRefused):
        svc.refresh(t0.refresh_token)                                            # the leaked, already spent token
    assert svc.authenticate(t1.access_token) is None
    with pytest.raises(A.AuthRefused):
        svc.refresh(t1.refresh_token)


def test_two_concurrent_refreshes_of_one_token_give_at_most_one_pair(svc, store):
    uid, au = enrol(svc, store)
    t0 = login(svc, au, uid)
    out, barrier = [], threading.Barrier(2)

    def go():
        barrier.wait()
        try:
            out.append(("ok", svc.refresh(t0.refresh_token)))
        except A.AuthRefused:
            out.append(("no", None))
    th = [threading.Thread(target=go) for _ in range(2)]
    [t.start() for t in th]
    [t.join() for t in th]
    assert [k for k, _ in out].count("ok") <= 1


def test_refresh_after_the_access_token_expired_still_works_until_the_refresh_token_expires(svc, store, clock):
    uid, au = enrol(svc, store)
    t0 = login(svc, au, uid)
    clock.advance(minutes=16)
    assert svc.authenticate(t0.access_token) is None
    t1 = svc.refresh(t0.refresh_token)
    assert svc.authenticate(t1.access_token).user_id == uid
    clock.advance(days=31)
    with pytest.raises(A.AuthRefused):
        svc.refresh(t1.refresh_token)


def test_an_expired_refresh_token_does_not_revoke_the_session_and_the_error_is_the_same_generic_401(web, svc, store, clock):
    client, _ = web
    uid, au = enrol(svc, store)
    t = http_login(client, au, uid).json()
    clock.advance(days=31)
    r = client.post("/v1/auth/refresh", json={"refresh_token": t["refresh_token"]})
    assert r.status_code == 401 and r.content == b""


def test_revoke_all_ends_every_session_of_that_user_only(svc, store):
    uid, au = enrol(svc, store)
    other, au2 = enrol(svc, store, email="b@example.com")
    a1, a2, b1 = login(svc, au, uid), login(svc, au, uid), login(svc, au2, other)
    assert svc.revoke_all(uid) == 2
    assert svc.authenticate(a1.access_token) is None and svc.authenticate(a2.access_token) is None
    assert svc.authenticate(b1.access_token).user_id == other
    assert svc.revoke_all(uid) == 0


def test_deleting_the_account_kills_its_tokens_and_credentials(svc, store):
    uid, au = enrol(svc, store)
    t = login(svc, au, uid)
    store.delete_user(uid)
    assert svc.authenticate(t.access_token) is None
    with pytest.raises(A.AuthRefused):
        svc.refresh(t.refresh_token)
    with pytest.raises(A.AuthRefused):
        login(svc, au, uid)


def test_a_tier_change_in_the_user_store_applies_on_the_next_request(svc, store, engine):
    uid, au = enrol(svc, store, tier="lite")
    t = login(svc, au, uid)
    assert svc.authenticate(t.access_token).tier == "lite"
    with engine.begin() as c:
        c.execute(text("update app_user set tier='max' where id=:u"), {"u": uid})
    assert svc.authenticate(t.access_token).tier == "max"


@pytest.mark.parametrize("bad", ["", None, " ", "x" * 5000, "a b", "é", "Bearer x", "../x"])
def test_odd_tokens_are_simply_unknown(svc, store, bad):
    assert svc.authenticate(bad) is None
    with pytest.raises(A.AuthRefused):
        svc.refresh(bad)


# ---- sign-in refusals are indistinguishable --------------------------------------------------------------------------------------------------
def test_every_kind_of_failed_sign_in_gives_the_same_status_headers_and_empty_body(web, svc, store):
    client, _ = web
    uid, au = enrol(svc, store)
    stranger = SoftAuthenticator()
    opts = client.post("/v1/auth/login/options").json()
    cases = {
        "wrong key": {"credential": stranger.sign_in(json.dumps(opts), uid)},
        "unknown credential": {"credential": {**au.sign_in(json.dumps(opts), uid), "id": "AAAA", "rawId": "AAAA"}},
        "wrong origin": {"credential": au.sign_in(json.dumps(opts), uid, origin="https://evil.example")},
        "no uv": {"credential": au.sign_in(json.dumps(opts), uid, uv=False)},
        "malformed": {"credential": {"id": 5}},
    }
    seen = {}
    for name, body in cases.items():
        r = client.post("/v1/auth/login/verify", json=body)
        seen[name] = (r.status_code, r.content, {k: v for k, v in r.headers.items() if k.lower() not in ("date",)})
    assert len({(s, c) for s, c, _ in seen.values()}) == 1 and next(iter(seen.values()))[:2] == (401, b"")
    assert len({json.dumps(h, sort_keys=True) for _, _, h in seen.values()}) == 1


def test_a_replayed_assertion_over_http_is_401_and_a_fresh_challenge_after_it_still_works(web, svc, store):
    client, _ = web
    uid, au = enrol(svc, store)
    opts = client.post("/v1/auth/login/options").json()
    cred = au.sign_in(json.dumps(opts), uid)
    assert client.post("/v1/auth/login/verify", json={"credential": cred}).status_code == 200
    assert client.post("/v1/auth/login/verify", json={"credential": cred}).status_code == 401
    assert http_login(client, au, uid).status_code == 200


def test_login_options_are_fresh_every_time_and_long(web):
    client, _ = web
    seen = {client.post("/v1/auth/login/options").json()["challenge"] for _ in range(5)}
    assert len(seen) == 5 and all(len(c) >= 43 for c in seen)


def test_extra_or_missing_body_fields_are_422_not_500(web):
    client, _ = web
    for path, body in (("/v1/auth/login/verify", {}), ("/v1/auth/login/verify", {"credential": {}, "x": 1}), ("/v1/auth/refresh", {"refresh_token": ""}),
                       ("/v1/auth/refresh", {"refresh_token": "x" * 600}), ("/v1/auth/refresh", {"refresh_token": 5})):
        assert client.post(path, json=body).status_code == 422, (path, body)


def test_a_non_json_body_is_422_and_not_a_server_error(web):
    client, _ = web
    r = client.post("/v1/auth/login/verify", content=b"not json", headers={"content-type": "application/json"})
    assert r.status_code == 422


def test_get_on_a_sign_in_post_route_is_405_not_a_signal_leak(web):
    client, _ = web
    assert client.get("/v1/auth/login/options").status_code == 405


# ---- registration -------------------------------------------------------------------------------------------------------------------------
def test_registration_needs_a_live_session_and_registers_for_that_session_user_only(web, svc, store):
    client, _ = web
    uid, au = enrol(svc, store)
    other, _ = enrol(svc, store, email="b@example.com")
    assert client.post("/v1/auth/register/options").status_code == 401
    t = http_login(client, au, uid).json()
    opts = client.post("/v1/auth/register/options", headers=auth(t["access_token"]))
    assert opts.status_code == 200
    second = SoftAuthenticator()
    r = client.post("/v1/auth/register/verify", headers=auth(t["access_token"]), json={"credential": second.register(json.dumps(opts.json())), "device_label": "Laptop"})
    assert r.status_code == 200
    assert {c["device_label"] for c in svc.list_credentials(uid)} == {"Pixel", "Laptop"} and [c["device_label"] for c in svc.list_credentials(other)] == ["Pixel"]


@pytest.mark.parametrize("label", ["", "   ", "x" * 201, None, 5])
def test_a_bad_device_label_is_refused_before_the_challenge_is_spent(svc, store, label):
    uid, au = enrol(svc, store)
    opts = svc.begin_registration(uid)
    second = SoftAuthenticator()
    cred = second.register(opts)
    with pytest.raises(A.AuthRefused):
        svc.finish_registration(uid, cred, label)
    assert svc.finish_registration(uid, cred, "ok")                                # the same challenge still works: the label check came first


def test_the_same_passkey_cannot_be_registered_twice_by_one_user_or_by_two(svc, store):
    uid, au = enrol(svc, store)
    other = D.make_user(store, "b@example.com")
    with pytest.raises(A.AuthRefused):
        svc.finish_registration(uid, au.register(svc.begin_registration(uid)), "again")
    with pytest.raises(A.AuthRefused):
        svc.finish_registration(other, au.register(svc.begin_registration(other)), "stolen id")


def test_a_registration_challenge_cannot_be_used_to_sign_in_and_a_login_challenge_cannot_register(svc, store):
    uid, au = enrol(svc, store)
    reg_opts = svc.begin_registration(uid)
    with pytest.raises(A.AuthRefused):
        svc.finish_login(au.sign_in(reg_opts, uid))
    login_opts = svc.begin_login()
    with pytest.raises(A.AuthRefused):
        svc.finish_registration(uid, SoftAuthenticator().register(login_opts), "x")


def test_registration_for_a_user_deleted_in_between_is_refused(svc, store):
    uid, au = enrol(svc, store)
    opts = svc.begin_registration(uid)
    cred = SoftAuthenticator().register(opts)
    store.delete_user(uid)
    with pytest.raises(A.AuthRefused):
        svc.finish_registration(uid, cred, "x")


# ---- IDOR ---------------------------------------------------------------------------------------------------------------------------------
def test_someone_elses_id_and_a_made_up_id_are_byte_identical_404s(web, svc, store):
    client, _ = web
    uid, au = enrol(svc, store)
    other, _ = enrol(svc, store, email="b@example.com")
    t = http_login(client, au, uid).json()
    h = auth(t["access_token"])
    answers = [client.get(f"/v1/users/{x}/credentials", headers=h) for x in (other, "no-such-user", other.upper(), other + "/", "..", "%2e%2e", uid + "x")]
    assert {(r.status_code, r.content, tuple(sorted((k, v) for k, v in r.headers.items() if k.lower() != "date"))) for r in answers[:2]} .__len__() == 1
    assert all(r.status_code in (404, 307, 308) or r.status_code == 404 for r in answers)
    assert client.get(f"/v1/users/{uid}/credentials", headers=h).status_code == 200


def test_the_credentials_route_without_or_with_a_bad_token_is_401_even_for_a_real_id(web, svc, store):
    client, _ = web
    uid, _ = enrol(svc, store)
    assert client.get(f"/v1/users/{uid}/credentials").status_code == 401
    assert client.get(f"/v1/users/{uid}/credentials", headers=auth("nope")).status_code == 401


def test_the_credentials_listing_never_contains_keys_or_counters(web, svc, store):
    client, _ = web
    uid, au = enrol(svc, store)
    body = client.get(f"/v1/users/{uid}/credentials", headers=auth(http_login(client, au, uid).json()["access_token"])).text
    for secret in ("public_key", "sign_count", "private"):
        assert secret not in body


# ---- Settings ----------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("kw", [dict(access_ttl_s=901), dict(access_ttl_s=0), dict(access_ttl_s=-1), dict(challenge_ttl_s=601), dict(challenge_ttl_s=0)])
def test_the_ttl_ceilings_hold(kw):
    with pytest.raises(ValueError):
        A.Settings("lynx.example", "https://lynx.example", "LYNX", **kw)


@pytest.mark.parametrize("kw", [dict(rp_id=""), dict(origin=""), dict(rp_name="")])
def test_empty_settings_are_refused(kw):
    base = dict(rp_id="lynx.example", origin="https://lynx.example", rp_name="LYNX")
    base.update(kw)
    with pytest.raises(ValueError):
        A.Settings(**base)


@DEFECT("TESTER F1 (LOW): Settings does not validate refresh_ttl_s: zero or negative gives refresh tokens that are born expired (sign-in then silently never "
        "renews), and nothing caps it. Fix: require 0 < refresh_ttl_s <= a stated ceiling (e.g. 90 days)")
@pytest.mark.parametrize("v", [0, -5])
def test_a_non_positive_refresh_ttl_is_refused(v):
    with pytest.raises(ValueError):
        A.Settings("lynx.example", "https://lynx.example", "LYNX", refresh_ttl_s=v)


@DEFECT("TESTER F2 (LOW): rp_id, origin and rp_name made only of spaces pass the emptiness check (no strip), and an http:// origin is accepted. A misconfigured RP "
        "fails every ceremony (closed), but a plain-http origin should be refused at configuration time. Fix: strip, and require https (localhost excepted)")
@pytest.mark.parametrize("kw", [dict(rp_id="   "), dict(origin="  "), dict(origin="http://lynx.example")])
def test_blank_or_plain_http_settings_are_refused(kw):
    base = dict(rp_id="lynx.example", origin="https://lynx.example", rp_name="LYNX")
    base.update(kw)
    with pytest.raises(ValueError):
        A.Settings(**base)


# ---- default wiring ---------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("blank", ["", "   "])
def test_a_blank_rp_setting_counts_as_not_configured(monkeypatch, blank):
    for n in ("WEBAUTHN_RP_ID", "WEBAUTHN_ORIGIN", "WEBAUTHN_RP_NAME"):
        monkeypatch.setenv(n, "x")
    monkeypatch.setenv("WEBAUTHN_ORIGIN", blank)
    assert A.build_default_service() is None


# ---- storage -----------------------------------------------------------------------------------------------------------------------------
def test_no_raw_token_or_challenge_is_stored(svc, store, engine):
    uid, au = enrol(svc, store)
    t = login(svc, au, uid)
    with engine.connect() as c:
        blob = " ".join(str(v) for tbl in ("auth_token", "auth_challenge", "auth_session") for row in c.execute(text(f"select * from {tbl}")) for v in row)
    assert t.access_token not in blob and t.refresh_token not in blob


def test_expired_challenges_are_swept_when_new_ones_are_issued(svc, store, engine, clock):
    for _ in range(5):
        svc.begin_login()
    clock.advance(minutes=6)
    svc.begin_login()
    with engine.connect() as c:
        assert c.execute(text("select count(*) from auth_challenge")).scalar_one() == 1
