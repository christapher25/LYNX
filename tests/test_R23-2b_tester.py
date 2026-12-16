"""R23-2b TESTER: adversarial cases for the rate limiter and the request guards. Fake store only; no Redis, no network, nothing under data/.
Strict xfail = open defect (remove the mark when fixed)."""
from __future__ import annotations

import asyncio
import importlib

import pytest
from fastapi.testclient import TestClient

from api import guards, ratelimit
from api.ratelimit import Limiter, Limits

D = importlib.import_module("tests.test_R23_2b_rate_limits")
world = D.world
DEFECT = lambda why: pytest.mark.xfail(strict=True, reason=why)


def _lim(**kw):
    return Limiter(D.FakeStore(), Limits(**kw), clock=D.Clock())


# ---- who is "one client" ----------------------------------------------------------------------------------------------------------------------
@DEFECT("TESTER F1 (security, LOW): the sign-in cap is per exact peer address. One IPv6 customer owns a whole /64 (2^64 addresses), so rotating the last 64 bits "
        "gives unlimited fresh counters and the strict sign-in limit (and the per-IP limit) is void for any IPv6 attacker. Fix: key IPv6 by its /64 prefix")
def test_addresses_in_one_ipv6_64_share_the_sign_in_counter():
    lim = _lim(signin_per_window=3)
    verdicts = [lim.check("/v1/auth/x", f"2001:db8:1:2::{i:x}", None).allowed for i in range(1, 8)]
    assert verdicts.count(True) <= 3


@DEFECT("TESTER F2 (security, LOW): an IPv4-mapped IPv6 peer (::ffff:1.2.3.4) is a different key from 1.2.3.4, so a dual-stack listener lets one client count twice. "
        "Fix: unmap such addresses before keying")
def test_an_ipv4_mapped_address_is_the_same_client_as_the_plain_ipv4():
    lim = _lim(signin_per_window=2)
    got = [lim.check("/v1/auth/x", ip, None).allowed for ip in ("1.2.3.4", "::ffff:1.2.3.4", "1.2.3.4", "::ffff:1.2.3.4")]
    assert got.count(True) <= 2


def test_distinct_ipv4_addresses_stay_distinct():
    lim = _lim(signin_per_window=1)
    assert lim.check("/v1/auth/x", "1.2.3.4", None).allowed and lim.check("/v1/auth/x", "1.2.3.5", None).allowed
    assert not lim.check("/v1/auth/x", "1.2.3.4", None).allowed


def test_a_request_with_no_peer_address_shares_one_counter_info():
    lim = _lim(ip_per_window=2)
    assert [lim.check("/health", "unknown", None).allowed for _ in range(3)] == [True, True, False]


# ---- sign-in class through the real app --------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("path", ["/v1/auth/x", "/v1/%61uth/x", "/v1/recovery/x", "/v1/%72ecovery/x", "/v1/auth/%2e%2e/lite/summary"])
def test_an_encoded_sign_in_path_is_counted_in_the_strict_class(world, path):
    app, store, *_ = D.make(world, ip_per_window=1000, signin_per_window=2)
    c = TestClient(app)
    codes = [c.get(path).status_code for _ in range(4)]
    assert 429 in codes, (path, codes)


def test_a_lookalike_path_is_not_in_the_strict_class(world):
    app, *_ = D.make(world, ip_per_window=1000, signin_per_window=1)
    c = TestClient(app)
    assert all(c.get("/v1/authx").status_code != 429 for _ in range(5))


def test_a_store_that_raises_something_unexpected_never_lets_a_sign_in_request_through(world):
    class Boom(D.FakeStore):
        def hit(self, key, window_s):
            raise RuntimeError("bug")
    app, *_ = D.make(world, store=Boom())
    c = TestClient(app, raise_server_exceptions=False)
    assert c.get("/v1/auth/x").status_code not in (200, 404)


def test_a_huge_or_odd_authorization_header_does_not_crash_and_is_counted(world):
    app, store, *_ = D.make(world)
    c = TestClient(app)
    for h in ("Bearer " + "a" * 9000, "Bearer", "bearer x", "Basic abc", "Bearer é"):
        try:
            r = c.get("/health", headers={"Authorization": h})
        except UnicodeEncodeError:
            continue
        assert r.status_code < 500, h
    assert store.calls >= 1


def test_a_429_has_no_body_detail_beyond_the_fixed_text_and_an_integer_retry_after(world):
    app, *_ = D.make(world, ip_per_window=1)
    c = TestClient(app)
    c.get("/health")
    r = c.get("/health")
    assert r.status_code == 429 and r.json() == {"detail": "rate limit exceeded"} and r.headers["retry-after"].isdigit() and int(r.headers["retry-after"]) >= 1


def test_the_window_key_changes_at_the_boundary_and_counts_restart():
    clock = D.Clock(1_000_000_000.0 - (1_000_000_000.0 % 60) + 59.5)
    lim = Limiter(D.FakeStore(), Limits(ip_per_window=1), clock=clock)
    assert lim.check("/health", "1.1.1.1", None).allowed and not lim.check("/health", "1.1.1.1", None).allowed
    clock.t += 1.0
    assert lim.check("/health", "1.1.1.1", None).allowed


def test_the_boundary_burst_is_at_most_twice_the_cap_info():
    clock = D.Clock(1_000_000_000.0 - (1_000_000_000.0 % 60) + 59.9)
    lim = Limiter(D.FakeStore(), Limits(ip_per_window=3), clock=clock)
    first = sum(lim.check("/health", "1.1.1.1", None).allowed for _ in range(5))
    clock.t += 0.2
    second = sum(lim.check("/health", "1.1.1.1", None).allowed for _ in range(5))
    assert first == 3 and second == 3                                          # fixed window: 6 in 0.2 s, i.e. 2x the cap is the documented worst case


def test_a_token_is_counted_once_per_request_and_two_tokens_do_not_share(world):
    app, store, *_ = D.make(world, ip_per_window=1000, token_per_window=2)
    c = TestClient(app)
    a, b = D.bearer("lite"), D.bearer("pro")
    assert [c.get("/v1/lite/summary", headers=a).status_code for _ in range(3)][-1] == 429
    assert c.get("/v1/lite/summary", headers=b).status_code != 429


# ---- guards ----------------------------------------------------------------------------------------------------------------------------------
def _run(headers, messages, **kw):
    out, ran = [], []

    async def inner(scope, receive, send):
        ran.append(1)
        while True:
            m = await receive()
            if m["type"] != "http.request" or not m.get("more_body"):
                break
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})
    q = list(messages)

    async def receive():
        return q.pop(0) if q else {"type": "http.disconnect"}

    async def send(m): out.append(m)
    asyncio.run(guards.Guards(inner, **kw)({"type": "http", "headers": headers}, receive, send))
    return out[0]["status"], ran


def test_a_small_declared_length_with_a_larger_real_body_is_413():
    assert _run([(b"content-length", b"5")], [{"type": "http.request", "body": b"x" * 100, "more_body": False}], max_body=50)[0] == 413


@pytest.mark.parametrize("value", [b"99999999999999999999999999", b"65537", b"1e9"])
def test_an_absurd_content_length_is_refused_without_running_the_app(value):
    status, ran = _run([(b"content-length", value)], [], max_body=65536)
    assert status in (400, 413) and ran == []


def test_the_body_total_is_counted_across_chunks_and_exactly_at_the_limit_passes():
    chunks = [{"type": "http.request", "body": b"x" * 10, "more_body": True}] * 4 + [{"type": "http.request", "body": b"x" * 10, "more_body": False}]
    assert _run([(b"transfer-encoding", b"chunked")], list(chunks), max_body=50)[0] == 200
    assert _run([(b"transfer-encoding", b"chunked")], list(chunks), max_body=49)[0] == 413


def test_both_headers_present_still_bounded():
    big = [{"type": "http.request", "body": b"x" * 100, "more_body": False}]
    assert _run([(b"content-length", b"3"), (b"transfer-encoding", b"chunked")], big, max_body=50)[0] == 413


def test_an_http_request_without_a_body_header_does_not_wait_for_a_body():
    status, ran = _run([], [], max_body=50)
    assert status == 200 and ran == [1]


def test_websocket_and_lifespan_scopes_pass_straight_through():
    seen = []

    async def inner(scope, receive, send): seen.append(scope["type"])
    for t in ("websocket", "lifespan"):
        asyncio.run(guards.Guards(inner)({"type": t, "headers": []}, None, None))
    assert seen == ["websocket", "lifespan"]
