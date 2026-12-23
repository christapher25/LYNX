"""SEC-FIX-1: the rate limiter counts the real visitor behind a proxy. The forwarded address is read only when the peer is loopback, as one
single address; anything else falls back to the peer. uvicorn's own proxy handling is off, so there is one rule. A fake counter store."""
import pytest
from fastapi.testclient import TestClient

from api import ratelimit, server
from tests.test_R23_2b_rate_limits import bearer, make, world  # noqa: F401 - world is a fixture

pytestmark = pytest.mark.usefixtures("trust_test_key")

LOCAL, OUTSIDE = "127.0.0.1", "203.0.113.9"


@pytest.mark.parametrize("peer,forwarded,key", [
    (LOCAL, ["198.51.100.7"], "198.51.100.7"),
    ("::1", ["198.51.100.7"], "198.51.100.7"),
    ("::ffff:127.0.0.1", ["198.51.100.7"], "198.51.100.7"),
    (OUTSIDE, ["198.51.100.7"], OUTSIDE),                                   # a spoofed header from a peer that is not loopback
    (LOCAL, [], LOCAL),
    (LOCAL, ["198.51.100.7", "198.51.100.8"], LOCAL),                       # a second header
    (LOCAL, ["198.51.100.7, 198.51.100.8"], LOCAL),                         # a list
    (LOCAL, ["198.51.100.7:4444"], LOCAL),
    (LOCAL, ["[2001:db8::1]"], LOCAL),
    (LOCAL, ["fe80::1%eth0"], LOCAL),
    (LOCAL, ["localhost"], LOCAL),
    (LOCAL, ["010.0.0.1"], LOCAL),
    (LOCAL, [""], LOCAL),
    (LOCAL, ["x" * 4000], LOCAL),
    (LOCAL, ["2001:db8:1:2:aaaa::1"], "2001:db8:1:2::/64"),                 # one subscriber holds a whole /64
    (LOCAL, ["2001:DB8:0001:0002::9"], "2001:db8:1:2::/64"),
    (LOCAL, ["::ffff:198.51.100.7"], "198.51.100.7"),
    ("2001:db8:5:6::1", [], "2001:db8:5:6::/64"),
    ("testclient", ["198.51.100.7"], "testclient"),
    ("unknown", [], "unknown"),
])
def test_client_key(peer, forwarded, key):
    assert ratelimit.client_key(peer, forwarded) == key


def _status(c, *forwarded):
    return c.get("/v1/lite/summary", headers=[("Authorization", bearer()["Authorization"]), *(("X-Forwarded-For", v) for v in forwarded)]).status_code


def test_one_visitor_cannot_use_up_anothers_allowance(world):  # noqa: F811
    app, *_ = make(world, ip_per_window=2, token_per_window=100)
    c = TestClient(app, client=(LOCAL, 5000))
    assert [_status(c, "198.51.100.1") for _ in range(3)] == [200, 200, 429]
    assert _status(c, "198.51.100.2") == 200


def test_a_spoofed_header_from_outside_does_not_buy_a_fresh_allowance(world):  # noqa: F811
    app, *_ = make(world, ip_per_window=2, token_per_window=100)
    c = TestClient(app, client=(OUTSIDE, 5000))
    assert [_status(c, f"198.51.100.{i}") for i in range(3)] == [200, 200, 429]


def test_a_second_header_or_a_list_counts_as_the_proxy_itself(world):  # noqa: F811
    app, *_ = make(world, ip_per_window=2, token_per_window=100)
    c = TestClient(app, client=(LOCAL, 5000))
    assert [_status(c, "198.51.100.1", "198.51.100.2"), _status(c, "198.51.100.3, 198.51.100.4"), _status(c, "198.51.100.5", "198.51.100.6")] \
        == [200, 200, 429]


def test_the_sign_in_limit_is_per_visitor_too(world):  # noqa: F811
    app, *_ = make(world, signin_per_window=1)
    c = TestClient(app, client=(LOCAL, 5000))
    post = lambda ip: c.post("/v1/auth/login/options", headers={"X-Forwarded-For": ip}).status_code  # noqa: E731
    assert post("198.51.100.1") != 429 and post("198.51.100.1") == 429 and post("198.51.100.2") != 429


def test_uvicorns_own_proxy_handling_is_off():
    assert server.OPTIONS["proxy_headers"] is False
