"""APP-1: the read-only API. Tier matrix, empty 401/403 bodies, the disclaimer on every signal, unpublished rows, GET only, 503 for a
missing/invalid snapshot or unset auth (never an empty list, never open access), the stale flag, no-store, CORS, and no token in logs.
Endpoint tests live outside tests/invariants because CI installs only base.txt (no fastapi)."""
import hashlib
import json
import shutil
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from loguru import logger

from api import main as api_main
from api.disclaimer import DISCLAIMER
from api.main import create_app

FIX = Path(__file__).parent / "fixtures"
TOKENS = {"lite": "lite-token-0123456789abcdefghijklmnopqrstuv", "pro": "pro-token-0123456789abcdefghijklmnopqrstuvw",
          "max": "max-token-0123456789abcdefghijklmnopqrstuvw"}
GARBAGE = "not-a-real-token-0123456789abcdefghijklmnopq"
SNAP_DAY = date(2026, 9, 25)                                    # decision_date of snapshot_ok.json
ENDPOINTS = ["/health", "/v1/lite/summary", "/v1/pro/signals", "/v1/max/watchlist"]
PROTECTED = ENDPOINTS[1:]
EXPECTED = {  # endpoint -> status for (none, garbage, lite, pro, max)
    "/health": (200, 200, 200, 200, 200),
    "/v1/lite/summary": (401, 401, 200, 200, 200),
    "/v1/pro/signals": (401, 401, 403, 200, 200),
    "/v1/max/watchlist": (401, 401, 403, 403, 200),
}
WHO = ("none", "garbage", "lite", "pro", "max")


def bearer(who):
    if who == "none":
        return {}
    return {"Authorization": f"Bearer {GARBAGE if who == 'garbage' else TOKENS[who]}"}


@pytest.fixture
def files(tmp_path):
    snap = tmp_path / "latest.json"
    shutil.copy(FIX / "snapshot_ok.json", snap)
    tok = tmp_path / "tokens.json"
    tok.write_text(json.dumps({hashlib.sha256(t.encode()).hexdigest(): tier for tier, t in TOKENS.items()}), encoding="utf-8")
    return snap, tok


@pytest.fixture
def today(monkeypatch):
    def set_(d):
        monkeypatch.setattr(api_main, "_today", lambda: d)
    set_(SNAP_DAY)
    return set_


@pytest.fixture
def client(files, today):
    snap, tok = files
    return TestClient(create_app(snapshot_path=snap, token_hashes_path=tok))


# ---- tier matrix ----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("path", ENDPOINTS)
@pytest.mark.parametrize("i", range(5), ids=WHO)
def test_tier_matrix(client, path, i):
    r = client.get(path, headers=bearer(WHO[i]))
    assert r.status_code == EXPECTED[path][i], (path, WHO[i], r.status_code, r.text)
    if r.status_code in (401, 403):
        assert r.content == b"", r.content


@pytest.mark.parametrize("header", ["Basic abc", "Bearer", "Bearer ", "bearer", TOKENS["max"], f"Bearer {TOKENS['max']} extra"])
@pytest.mark.parametrize("path", PROTECTED)
def test_malformed_authorization_is_401_empty(client, path, header):
    r = client.get(path, headers={"Authorization": header})
    assert r.status_code == 401 and r.content == b""


def test_equal_length_wrong_token_is_401(client):
    wrong = TOKENS["max"][:-1] + ("x" if TOKENS["max"][-1] != "x" else "y")
    assert client.get("/v1/max/watchlist", headers={"Authorization": f"Bearer {wrong}"}).status_code == 401


# ---- disclaimer -----------------------------------------------------------------------------------------------------
def signal_objects(path, body):
    if path == "/v1/pro/signals":
        return body["signals"]
    if path == "/v1/max/watchlist":
        return body["watchlist"]
    return []


@pytest.mark.parametrize("path", PROTECTED)
def test_every_signal_and_the_summary_carry_the_disclaimer(client, path):
    body = client.get(path, headers=bearer("max")).json()
    objs = signal_objects(path, body)
    if path == "/v1/lite/summary":
        assert body["disclaimer"] == DISCLAIMER
    else:
        assert objs and all(o["disclaimer"] == DISCLAIMER for o in objs)


def test_a_snapshot_row_with_its_own_disclaimer_is_refused(files, today):
    snap, tok = files
    shutil.copy(FIX / "snapshot_bad_own_disclaimer.json", snap)
    c = TestClient(create_app(snapshot_path=snap, token_hashes_path=tok))
    r = c.get("/v1/pro/signals", headers=bearer("max"))
    assert r.status_code == 503 and "Buy now" not in r.text


def test_a_signal_cannot_be_serialised_without_the_disclaimer():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        api_main.SignalOut(symbol="A", horizon=20, entry_rule="next session open", exit_rule="close of session 20 after entry",
                           percentile=0.9, rank=1, published=True)
    with pytest.raises(ValidationError):
        api_main.SignalOut(symbol="A", horizon=20, entry_rule="next session open", exit_rule="close of session 20 after entry",
                           percentile=0.9, rank=1, published=True, disclaimer="something else")


# ---- content --------------------------------------------------------------------------------------------------------
def test_summary_has_counts_and_no_symbols(client):
    body = client.get("/v1/lite/summary", headers=bearer("lite")).json()
    assert body["published_counts"] == {"20": 2, "60": 1}
    assert body["decision_date"] == "2026-09-25" and body["stale"] is False
    text = json.dumps(body)
    assert not any(s in text for s in ("AAA", "BBB", "CCC", "DDD"))


def test_pro_signals_are_only_the_published_rows(client):
    body = client.get("/v1/pro/signals", headers=bearer("pro")).json()
    assert [(s["symbol"], s["horizon"]) for s in body["signals"]] == [("AAA", 20), ("BBB", 20), ("AAA", 60)]
    assert all(s["published"] is True for s in body["signals"])
    s0 = body["signals"][0]
    assert s0["entry_rule"] == "next session open" and s0["exit_rule"] == "close of session 20 after entry"
    assert not {"stop", "target"} & set(s0)
    assert body["gate"] == {"q": 0.3, "cap": 10, "arm": "a"} and body["model_version"] == "b1-hold-fixture"


def test_watchlist_orders_rows_and_hides_rules_of_unpublished_rows(client):
    body = client.get("/v1/max/watchlist", headers=bearer("max")).json()
    rows = body["watchlist"]
    assert [(r["horizon"], r["rank"]) for r in rows] == [(20, 1), (20, 2), (20, 3), (60, 1), (60, 2)]
    for r in rows:
        if r["published"]:
            assert r["entry_rule"] == "next session open" and r["exit_rule"].startswith("close of session")
        else:
            assert "entry_rule" not in r and "exit_rule" not in r


def test_watchlist_row_model_refuses_rules_on_an_unpublished_row():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        api_main.WatchRow(symbol="A", horizon=20, percentile=0.1, rank=3, published=False, entry_rule="next session open",
                          exit_rule="close of session 20 after entry", disclaimer=DISCLAIMER)


# ---- methods --------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("path", ENDPOINTS)
@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_every_other_method_is_405(client, path, method):
    r = getattr(client, method)(path, headers=bearer("max"))
    assert r.status_code == 405


def test_the_app_has_get_routes_only_apart_from_the_sign_in_posts():
    """R23-2c: the only non-GET routes are the passkey POSTs under /v1/auth/ and, since ACCOUNT-1, the account POSTs under /v1/me/ (the rate
    limiter's stricter sign-in class covers every one of them)."""
    app = create_app(snapshot_path=None, token_hashes_path=None)
    posts = {r.path for r in app.routes if "POST" in (getattr(r, "methods", None) or set())}
    others = {m for r in app.routes for m in (getattr(r, "methods", None) or set())} - {"GET", "HEAD", "POST"}
    assert not others and posts and all(p.startswith(("/v1/auth/", "/v1/me/")) for p in posts)


def test_no_docs_or_schema_endpoints(client):
    for p in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(p).status_code == 404


# ---- snapshot absent / invalid --------------------------------------------------------------------------------------
@pytest.mark.parametrize("bad", ["absent", *sorted(p.name for p in FIX.glob("snapshot_bad_*.json"))])
@pytest.mark.parametrize("path", PROTECTED)
def test_no_valid_snapshot_is_503_and_nothing_is_served(files, today, path, bad):
    snap, tok = files
    if bad == "absent":
        snap.unlink()
    else:
        shutil.copy(FIX / bad, snap)
    c = TestClient(create_app(snapshot_path=snap, token_hashes_path=tok))
    r = c.get(path, headers=bearer("max"))
    assert r.status_code == 503 and r.json() == {"detail": "no valid snapshot"}
    assert c.get("/health").json() == {"status": "ok", "snapshot": "absent"}


def test_health_reports_a_present_snapshot(client):
    assert client.get("/health").json() == {"status": "ok", "snapshot": "present"}


def test_snapshot_is_read_per_request(client, files):
    snap, _ = files
    assert client.get("/v1/pro/signals", headers=bearer("pro")).status_code == 200
    snap.unlink()
    assert client.get("/v1/pro/signals", headers=bearer("pro")).status_code == 503


# ---- auth not configured --------------------------------------------------------------------------------------------
@pytest.mark.parametrize("path", PROTECTED)
@pytest.mark.parametrize("who", WHO)
def test_unset_auth_file_is_503_never_open(files, today, monkeypatch, path, who):
    snap, _ = files
    monkeypatch.delenv("API_TOKEN_HASHES_PATH", raising=False)
    c = TestClient(create_app(snapshot_path=snap, token_hashes_path=None))
    r = c.get(path, headers=bearer(who))
    assert r.status_code == 503 and r.json() == {"detail": "auth not configured"}


@pytest.mark.parametrize("content", ["", "not json", "{}", json.dumps({"a" * 64: ["pro"]}), json.dumps({"a" * 64: {"tier": "pro"}})])
def test_bad_auth_file_is_503(files, today, content):
    snap, tok = files
    tok.write_text(content, encoding="utf-8")
    c = TestClient(create_app(snapshot_path=snap, token_hashes_path=tok))
    assert c.get("/v1/lite/summary", headers=bearer("max")).status_code == 503


def test_default_paths_come_from_config(monkeypatch, files, today):
    snap, tok = files
    monkeypatch.setattr(api_main.config, "SIGNAL_SNAPSHOT_PATH", snap)
    monkeypatch.setenv("API_TOKEN_HASHES_PATH", str(tok))
    c = TestClient(create_app())
    assert c.get("/v1/max/watchlist", headers=bearer("max")).status_code == 200


# ---- stale ----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("days, stale", [(0, False), (10, False), (11, True)])
@pytest.mark.parametrize("path", PROTECTED)
def test_stale_flag(client, today, path, days, stale):
    today(date.fromordinal(SNAP_DAY.toordinal() + days))
    r = client.get(path, headers=bearer("max"))
    assert r.status_code == 200 and r.json()["stale"] is stale


def test_stale_constant():
    assert api_main.STALE_AFTER_DAYS == 10


# ---- headers, CORS, logs --------------------------------------------------------------------------------------------
@pytest.mark.parametrize("path", ENDPOINTS)
@pytest.mark.parametrize("who", ["none", "lite", "max"])
def test_no_store_on_every_response(client, path, who):
    assert client.get(path, headers=bearer(who)).headers.get("cache-control") == "no-store"


def test_no_cors_header_by_default(client):
    r = client.get("/v1/lite/summary", headers={**bearer("lite"), "Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in r.headers


def test_cors_only_for_listed_origins(files, today):
    snap, tok = files
    c = TestClient(create_app(snapshot_path=snap, token_hashes_path=tok, allowed_origins=["https://app.example"]))
    ok = c.get("/v1/lite/summary", headers={**bearer("lite"), "Origin": "https://app.example"})
    bad = c.get("/v1/lite/summary", headers={**bearer("lite"), "Origin": "https://evil.example"})
    assert ok.headers.get("access-control-allow-origin") == "https://app.example"
    assert "access-control-allow-origin" not in bad.headers


def test_the_token_never_appears_in_logs_or_bodies(files, today):
    snap, tok = files
    msgs = []
    sink = logger.add(lambda m: msgs.append(str(m)), level="DEBUG")
    try:
        c = TestClient(create_app(snapshot_path=snap, token_hashes_path=tok))
        bodies = [c.get(p, headers=bearer(w)).text for p in ENDPOINTS for w in ("garbage", "lite", "max")]
        snap.unlink()
        bodies += [c.get(p, headers=bearer("max")).text for p in PROTECTED]
    finally:
        logger.remove(sink)
    text = "\n".join(msgs + bodies)
    assert msgs, "the app should log requests"
    for t in (*TOKENS.values(), GARBAGE):
        assert t not in text
    assert str(snap.parent) not in "\n".join(bodies)                # no file path in a response
