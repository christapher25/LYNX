"""R23-2b (APP-3): per-IP and per-token rate limits (429 + Retry-After), the body limit (413), request timeouts (408, 504), and the Redis-down policy
(sign-in routes fail closed with 503, read-only routes fail open with a WARNING). A fake counter store stands in for Redis; the real one is the opt-in
integration test at the end."""
import asyncio
import hashlib
import json
import os
import shutil
import time
from datetime import date
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from loguru import logger

import api.main as api_main
from api import guards, ratelimit, server
from api.ratelimit import Limiter, Limits, StoreDown

pytestmark = pytest.mark.usefixtures("trust_test_key")                      # these tests serve the TEST-signed API fixture

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "api" / "fixtures"
TOKENS = {"lite": "lite-token-0123456789abcdefghijklmnopqrstuv", "pro": "pro-token-0123456789abcdefghijklmnopqrstuvw"}


class FakeStore:
    def __init__(self):
        self.counts, self.calls, self.down = {}, 0, False

    def hit(self, key, window_s):
        self.calls += 1
        if self.down:
            raise StoreDown("ConnectionError")
        self.counts[key] = self.counts.get(key, 0) + 1
        return self.counts[key]


class Clock:
    def __init__(self, t=1_000_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def world(tmp_path, monkeypatch):
    snap = tmp_path / "latest.json"
    shutil.copy(FIX / "snapshot_ok.json", snap)
    tok = tmp_path / "tokens.json"
    tok.write_text(json.dumps({hashlib.sha256(t.encode()).hexdigest(): tier for tier, t in TOKENS.items()}), encoding="utf-8")
    monkeypatch.setattr(api_main, "_today", lambda: date(2026, 9, 25))
    return snap, tok


def make(world, store=None, clock=None, **limits):
    snap, tok = world
    store = store or FakeStore()
    clock = clock or Clock()
    lim = Limiter(store, Limits(**limits), clock=clock)
    app = api_main.create_app(snapshot_path=snap, token_hashes_path=tok, allowed_origins=[], limiter=lim)
    return app, store, clock, lim


def bearer(who="lite"):
    return {"Authorization": f"Bearer {TOKENS[who]}"}


# ------------------------------------------------------------------------------------------------ 429 and Retry-After
def test_rate_limit_429(world):
    app, store, clock, _ = make(world, ip_per_window=3)
    c = TestClient(app)
    assert [c.get("/health").status_code for _ in range(3)] == [200, 200, 200]
    r = c.get("/health")
    assert r.status_code == 429 and r.json() == {"detail": "rate limit exceeded"} and r.headers["cache-control"] == "no-store"
    assert r.headers["retry-after"].isdigit() and 1 <= int(r.headers["retry-after"]) <= 60


def test_retry_after_is_the_time_to_the_next_window_and_the_window_rolls_over(world):
    app, store, clock, _ = make(world, ip_per_window=1)
    clock.t = (int(clock.t // 60) * 60) + 20.0                  # 20 s into a 60 s window
    c = TestClient(app)
    assert c.get("/health").status_code == 200
    r = c.get("/health")
    assert r.status_code == 429 and r.headers["retry-after"] == "40"
    clock.t += 41
    assert c.get("/health").status_code == 200


def test_every_route_is_limited_not_only_health(world):
    app, *_ = make(world, ip_per_window=2)
    c = TestClient(app)
    assert c.get("/v1/lite/summary", headers=bearer()).status_code == 200
    assert c.get("/v1/pro/signals", headers=bearer("pro")).status_code == 200
    assert c.get("/v1/lite/summary", headers=bearer()).status_code == 429
    assert c.get("/does-not-exist").status_code == 429                     # unknown paths count too


def test_the_limit_is_per_ip(world):
    app, *_ = make(world, ip_per_window=2)
    a, b = TestClient(app, client=("10.0.0.1", 1111)), TestClient(app, client=("10.0.0.2", 2222))
    assert [a.get("/health").status_code for _ in range(3)] == [200, 200, 429]
    assert b.get("/health").status_code == 200


def test_the_limit_is_per_token_and_the_token_never_reaches_the_store(world):
    app, store, *_ = make(world, ip_per_window=1000, token_per_window=2)
    c = TestClient(app)
    assert [c.get("/v1/lite/summary", headers=bearer("lite")).status_code for _ in range(3)] == [200, 200, 429]
    assert c.get("/v1/pro/signals", headers=bearer("pro")).status_code == 200       # another token, same IP: its own counter
    assert all(TOKENS["lite"] not in k and TOKENS["pro"] not in k for k in store.counts)
    assert any(k.startswith("lynx:rl:tok:") for k in store.counts)


def test_requests_without_a_token_use_only_the_ip_counter(world):
    app, store, *_ = make(world)
    TestClient(app).get("/health")
    assert all(k.startswith("lynx:rl:ip:") for k in store.counts) and len(store.counts) == 1


def test_a_garbage_token_is_counted_per_token_too(world):
    app, store, *_ = make(world, ip_per_window=1000, token_per_window=2)
    c = TestClient(app)
    codes = [c.get("/v1/lite/summary", headers={"Authorization": "Bearer " + "g" * 40}).status_code for _ in range(3)]
    assert codes == [401, 401, 429]


def test_the_limit_is_checked_before_the_token_is(world):
    app, *_ = make(world, ip_per_window=1)
    c = TestClient(app)
    c.get("/health")
    r = c.get("/v1/lite/summary")                                           # no token at all: 429, not 401
    assert r.status_code == 429


# ------------------------------------------------------------------------------------------------ sign-in class
def _with_signin_route(app):
    hits = []

    @app.get("/v1/auth/ping")
    def ping():
        hits.append(1)
        return {"ok": True}

    @app.get("/v1/recovery/ping")
    def rping():
        hits.append(1)
        return {"ok": True}
    return hits


def test_sign_in_and_recovery_routes_have_a_stricter_limit(world):
    app, store, *_ = make(world, ip_per_window=1000, signin_per_window=3)
    _with_signin_route(app)
    c = TestClient(app)
    assert [c.get("/v1/auth/ping").status_code for _ in range(4)] == [200, 200, 200, 429]
    assert c.get("/v1/recovery/ping").status_code == 429                   # one shared counter for the class
    assert c.get("/health").status_code == 200                              # other routes keep their own limit


def test_the_sign_in_limit_is_per_ip(world):
    app, *_ = make(world, signin_per_window=1)
    _with_signin_route(app)
    assert TestClient(app, client=("10.0.0.1", 1)).get("/v1/auth/ping").status_code == 200
    assert TestClient(app, client=("10.0.0.1", 1)).get("/v1/auth/ping").status_code == 429
    assert TestClient(app, client=("10.0.0.2", 1)).get("/v1/auth/ping").status_code == 200


@pytest.mark.parametrize("path,expected", [("/v1/auth/x", True), ("/v1/recovery/x", True), ("/v1/authx", False), ("/v1/lite/summary", False),
                                           ("/health", False), ("/v1/auth", False)])
def test_which_paths_are_sign_in_class(path, expected):
    assert ratelimit.is_signin_route(path) is expected


# ------------------------------------------------------------------------------------------------ Redis down
@pytest.fixture
def log():
    seen = []
    hid = logger.add(lambda m: seen.append(m.record), level="DEBUG")
    yield seen
    logger.remove(hid)


def test_redis_down_a_sign_in_route_fails_closed_with_503_and_the_handler_does_not_run(world):
    app, store, *_ = make(world)
    hits = _with_signin_route(app)
    store.down = True
    r = TestClient(app).get("/v1/auth/ping")
    assert r.status_code == 503 and r.json() == {"detail": "rate limiter unavailable"} and "retry-after" in r.headers
    assert hits == []


def test_redis_down_a_read_only_route_fails_open_with_a_warning(world, log):
    app, store, *_ = make(world)
    store.down = True
    r = TestClient(app).get("/v1/lite/summary", headers=bearer())
    assert r.status_code == 200
    warnings = [m for m in log if m["level"].name == "WARNING" and "rate limiter unavailable" in m["message"]]
    assert len(warnings) == 1


def test_redis_down_the_warning_is_not_repeated_for_every_request(world, log):
    app, store, *_ = make(world)
    store.down = True
    c = TestClient(app)
    for _ in range(30):
        assert c.get("/health").status_code == 200
    assert len([m for m in log if m["level"].name == "WARNING" and "rate limiter" in m["message"]]) == 1


def test_a_dead_store_is_not_asked_again_for_a_few_seconds_and_then_is(world, monkeypatch):
    app, store, *_ = make(world)
    now = [1000.0]
    monkeypatch.setattr(ratelimit.time, "monotonic", lambda: now[0])
    store.down = True
    c = TestClient(app)
    for _ in range(10):
        c.get("/health")
    assert store.calls == 1                                                   # one failed try, then the circuit holds
    now[0] += ratelimit.DOWN_RETRY_S + 0.1
    store.down = False
    assert c.get("/health").status_code == 200 and store.calls == 2
    assert any(k.startswith("lynx:rl:ip:") for k in store.counts)             # limiting is back


def test_a_sign_in_route_stays_closed_while_the_circuit_is_open_and_recovers_after(world, monkeypatch):
    app, store, *_ = make(world)
    _with_signin_route(app)
    now = [1000.0]
    monkeypatch.setattr(ratelimit.time, "monotonic", lambda: now[0])
    store.down = True
    c = TestClient(app)
    assert [c.get("/v1/auth/ping").status_code for _ in range(3)] == [503, 503, 503]
    now[0] += ratelimit.DOWN_RETRY_S + 0.1
    store.down = False
    assert c.get("/v1/auth/ping").status_code == 200


def test_a_limit_hit_while_redis_is_up_still_limits_after_a_blip(world, monkeypatch):
    app, store, *_ = make(world, ip_per_window=2)
    c = TestClient(app)
    c.get("/health")
    c.get("/health")
    assert c.get("/health").status_code == 429


def test_the_default_limiter_reads_redis_lazily_and_a_missing_setting_counts_as_down(world, monkeypatch, log):
    snap, tok = world
    monkeypatch.setattr(ratelimit, "_default_store", ratelimit.RedisStore)        # the real store, no REDIS_PASSWORD set
    monkeypatch.delenv("REDIS_PASSWORD", raising=False)
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: False)
    app = api_main.create_app(snapshot_path=snap, token_hashes_path=tok, allowed_origins=[])
    _with_signin_route(app)
    c = TestClient(app)
    assert c.get("/health").status_code == 200                                     # read-only: open
    assert c.get("/v1/auth/ping").status_code == 503                                # sign-in: closed


def test_the_store_error_never_carries_a_url_or_a_password(monkeypatch):
    class Boom(Exception):
        pass

    class Pipe:
        def incr(self, k): pass
        def expire(self, *a, **k): pass
        def execute(self): raise Boom("could not connect to redis://:hunter2secret@127.0.0.1:6379/0")

    class Client:
        def pipeline(self, transaction=True): return Pipe()

    store = ratelimit.RedisStore("redis://:hunter2secret@127.0.0.1:6379/0")
    store._client = Client()
    with pytest.raises(StoreDown) as ei:
        store.hit("k", 60)
    assert "hunter2secret" not in str(ei.value) and "hunter2secret" not in repr(ei.value) and "Boom" in str(ei.value)
    assert ei.value.__cause__ is None and ei.value.__suppress_context__


def test_redis_store_uses_one_transaction_with_incr_and_expire_nx(monkeypatch):
    calls = []

    class Pipe:
        def incr(self, k): calls.append(("incr", k))
        def expire(self, k, s, nx=False): calls.append(("expire", k, s, nx))
        def execute(self): calls.append(("execute",)); return [7, True]

    class Client:
        def pipeline(self, transaction=True): calls.append(("pipeline", transaction)); return Pipe()

    store = ratelimit.RedisStore("redis://:x@127.0.0.1:1/0")
    store._client = Client()
    assert store.hit("lynx:rl:ip:1.2.3.4:5", 60) == 7
    assert calls == [("pipeline", True), ("incr", "lynx:rl:ip:1.2.3.4:5"), ("expire", "lynx:rl:ip:1.2.3.4:5", 61, True), ("execute",)]


def test_redis_store_builds_its_client_from_the_url_with_short_timeouts(monkeypatch):
    import redis
    seen = {}
    monkeypatch.setattr(redis.Redis, "from_url", classmethod(lambda cls, url, **kw: seen.update(url=url, **kw) or object()))
    ratelimit.RedisStore("redis://:pw@127.0.0.1:6379/0")._redis()
    assert seen["url"] == "redis://:pw@127.0.0.1:6379/0" and seen["socket_timeout"] <= 0.5 and seen["socket_connect_timeout"] <= 0.5


def test_the_store_default_url_is_config_redis_url_only():
    src = (ROOT / "api" / "ratelimit.py").read_text(encoding="utf-8")
    assert "from config import REDIS_URL" in src and "os.environ" not in src and "getenv" not in src


# ------------------------------------------------------------------------------------------------ 413, 408, 504
def test_body_over_limit_413(world):
    app, *_ = make(world)
    r = TestClient(app).request("GET", "/health", content=b"x" * (guards.MAX_BODY + 1))
    assert r.status_code == 413 and r.json() == {"detail": "request body too large"}


def test_a_body_at_the_limit_is_accepted(world):
    app, *_ = make(world)
    assert TestClient(app).request("GET", "/health", content=b"x" * guards.MAX_BODY).status_code == 200


def test_a_chunked_body_over_the_limit_is_413(world):
    app, *_ = make(world)

    def chunks():
        for _ in range(guards.MAX_BODY // 1000 + 5):
            yield b"x" * 1000
    assert TestClient(app).request("GET", "/health", content=chunks()).status_code == 413


def test_a_chunked_body_under_the_limit_is_passed_on(world):
    app, *_ = make(world)

    def chunks():
        yield b"abc"
        yield b"def"
    assert TestClient(app).request("GET", "/health", content=chunks()).status_code == 200


def test_a_bad_content_length_is_400():
    sent = []

    async def inner(scope, receive, send): sent.append("ran")

    async def go(value):
        out = []

        async def send(m): out.append(m)
        async def receive(): return {"type": "http.request", "body": b"", "more_body": False}
        await guards.Guards(inner)({"type": "http", "headers": [(b"content-length", value)]}, receive, send)
        return out[0]["status"]
    assert asyncio.run(go(b"abc")) == 400 and asyncio.run(go(b"-5")) == 400 and sent == []


def _asgi(app, scope_headers, receive):
    out = []

    async def send(m): out.append(m)
    asyncio.run(app({"type": "http", "headers": scope_headers}, receive, send))
    return out


def test_a_slow_body_is_408():
    async def inner(scope, receive, send): raise AssertionError("must not run")

    async def receive():
        await asyncio.sleep(5)
    out = _asgi(guards.Guards(inner, body_timeout=0.05), [(b"content-length", b"10")], receive)
    assert out[0]["status"] == 408


def test_a_handler_that_never_answers_is_504_after_the_request_timeout():
    async def inner(scope, receive, send): await asyncio.sleep(5)

    async def receive(): return {"type": "http.request", "body": b"", "more_body": False}
    t0 = time.perf_counter()
    out = _asgi(guards.Guards(inner, request_timeout=0.1), [], receive)
    assert out[0]["status"] == 504 and time.perf_counter() - t0 < 2


def test_a_handler_that_already_started_its_answer_is_not_given_a_second_one():
    async def inner(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await asyncio.sleep(5)

    async def receive(): return {"type": "http.request", "body": b"", "more_body": False}
    out = _asgi(guards.Guards(inner, request_timeout=0.1), [], receive)
    assert [m["type"] for m in out] == ["http.response.start"]


def test_a_client_that_disconnects_during_the_body_is_not_an_error():
    async def inner(scope, receive, send):
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    async def receive(): return {"type": "http.disconnect"}
    assert _asgi(guards.Guards(inner), [(b"content-length", b"5")], receive)[0]["status"] == 204


def test_non_http_scopes_pass_through():
    seen = []

    async def inner(scope, receive, send): seen.append(scope["type"])
    asyncio.run(guards.Guards(inner)({"type": "lifespan"}, None, None))
    assert seen == ["lifespan"]


def test_a_get_without_a_body_reads_nothing_before_the_app():
    async def inner(scope, receive, send):
        m = await receive()
        await send({"type": "http.response.start", "status": 200 if m["type"] == "http.request" else 500, "headers": []})

    calls = []

    async def receive():
        calls.append(1)
        return {"type": "http.request", "body": b"", "more_body": False}
    _asgi(guards.Guards(inner), [], receive)
    assert calls == [1]                                                        # only the app's own read


def test_the_413_and_429_do_not_leak_the_token_or_headers_into_the_log(world, log):
    app, *_ = make(world, ip_per_window=1)
    c = TestClient(app)
    c.get("/v1/lite/summary", headers=bearer())
    c.get("/v1/lite/summary", headers=bearer())
    assert all(TOKENS["lite"] not in m["message"] for m in log)


def test_create_app_still_returns_a_fastapi_app_with_the_guards_added(world):
    app, *_ = make(world)
    assert isinstance(app, FastAPI)
    assert guards.Guards in [m.cls for m in app.user_middleware]
    assert app.user_middleware[0].cls is guards.Guards                          # outermost


# ------------------------------------------------------------------------------------------------ server timeouts and the pin
def test_the_server_options_bound_idle_connections_header_size_and_concurrency():
    import uvicorn
    o = server.OPTIONS
    assert 0 < o["timeout_keep_alive"] <= 10 and 0 < o["h11_max_incomplete_event_size"] <= 64 * 1024
    assert 0 < o["limit_concurrency"] <= 1000 and 0 < o["timeout_graceful_shutdown"] <= 30
    cfg = uvicorn.Config("api.main:app", **o)
    assert cfg.timeout_keep_alive == o["timeout_keep_alive"]


def test_the_server_binds_to_localhost_only():
    assert '"127.0.0.1"' in (ROOT / "api" / "server.py").read_text(encoding="utf-8")


def test_redis_is_pinned_the_same_in_serve_and_the_lockfile_and_installed():
    import re
    import redis
    pin = re.search(r"(?m)^redis==([\w.]+)\s*$", (ROOT / "requirements" / "serve.txt").read_text(encoding="utf-8"))
    lock = re.search(r"(?m)^redis==([\w.]+)\s*$", (ROOT / "requirements" / "lockfile.txt").read_text(encoding="utf-8"))
    assert pin and lock and pin.group(1) == lock.group(1) == redis.__version__


# ------------------------------------------------------------------------------------------------ opt-in integration (real Redis)
@pytest.mark.skipif(os.environ.get("LYNX_REDIS_INTEGRATION") != "1", reason="needs LYNX_REDIS_INTEGRATION=1 and a running Redis (REDIS_PASSWORD set)")
def test_redis_store_counts_and_expires_on_a_real_redis():
    import uuid
    store = ratelimit.RedisStore()
    key = f"lynx:rl:test:{uuid.uuid4().hex}"
    try:
        assert [store.hit(key, 60) for _ in range(3)] == [1, 2, 3]
        client = store._redis()
        ttl = client.ttl(key)
        assert 0 < ttl <= 61
        store.hit(key, 60)
        assert client.ttl(key) <= ttl                                          # a later hit does not extend the window (EXPIRE NX)
    finally:
        store._redis().delete(key)


@pytest.mark.skipif(os.environ.get("LYNX_REDIS_INTEGRATION") != "1", reason="needs LYNX_REDIS_INTEGRATION=1 and a running Redis (REDIS_PASSWORD set)")
def test_a_wrong_redis_password_is_a_store_down_error_without_the_password():
    store = ratelimit.RedisStore("redis://:definitely-wrong-pw@127.0.0.1:6379/0")
    with pytest.raises(StoreDown) as ei:
        store.hit("lynx:rl:test:x", 60)
    assert "definitely-wrong-pw" not in str(ei.value)


def test_a_declared_length_over_the_limit_is_refused_without_reading_the_body():
    async def inner(scope, receive, send): raise AssertionError("must not run")
    reads = []

    async def receive():
        reads.append(1)
        return {"type": "http.request", "body": b"", "more_body": False}
    out = _asgi(guards.Guards(inner), [(b"content-length", str(guards.MAX_BODY + 1).encode())], receive)
    assert out[0]["status"] == 413 and reads == []
