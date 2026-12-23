"""SEC-FIX-2 (APP-2): security headers on every API response, early refusals and unhandled errors included; HSTS only in production AND over HTTPS."""
import pytest
from fastapi.testclient import TestClient

import config
from tests.test_R23_2b_rate_limits import bearer, make, world  # noqa: F401 - world is a fixture

pytestmark = pytest.mark.usefixtures("trust_test_key")

ALWAYS = {"x-content-type-options": "nosniff", "x-frame-options": "DENY", "referrer-policy": "same-origin",
          "content-security-policy": "default-src 'none'; frame-ancestors 'none'"}
HSTS = "max-age=63072000; includeSubDomains"


def check(r):
    for name, value in ALWAYS.items():
        assert r.headers.get_list(name) == [value], (r.status_code, name)


def app_in(world, monkeypatch, env, **limits):
    monkeypatch.setenv("LYNX_ENV", env)
    return make(world, **limits)[0]


def test_every_kind_of_response_carries_them(world, monkeypatch):  # noqa: F811
    c = TestClient(app_in(world, monkeypatch, "development", ip_per_window=6, token_per_window=100), client=("127.0.0.1", 1))
    seen = [c.get("/health"), c.get("/v1/lite/summary", headers=bearer()), c.get("/v1/lite/summary"), c.get("/nope"),
            c.post("/health"), c.post("/v1/auth/logout", content=b"x" * (70 * 1024)), c.get("/health"), c.get("/health")]
    assert {r.status_code for r in seen} >= {200, 401, 404, 405, 413, 429}
    for r in seen:
        check(r)


def test_an_unhandled_error_carries_them(world, monkeypatch):  # noqa: F811
    app = app_in(world, monkeypatch, "production")

    @app.get("/boom")
    def boom():
        raise ValueError("x")

    r = TestClient(app, raise_server_exceptions=False, client=("127.0.0.1", 1)).get("/boom", headers={"X-Forwarded-Proto": "https"})
    assert r.status_code == 500
    check(r)
    assert r.headers["strict-transport-security"] == HSTS


@pytest.mark.parametrize("env,base,peer,proto,expected", [
    ("production", "http://api.test", "127.0.0.1", ["https"], True),
    ("production", "https://api.test", "203.0.113.9", [], True),
    ("production", "http://api.test", "127.0.0.1", [], False),
    ("production", "http://api.test", "127.0.0.1", ["http"], False),
    ("production", "http://api.test", "127.0.0.1", ["https", "http"], False),
    ("production", "http://api.test", "203.0.113.9", ["https"], False),
    ("development", "http://api.test", "127.0.0.1", ["https"], False),
    ("development", "https://api.test", "127.0.0.1", [], False),
    ("test", "https://api.test", "127.0.0.1", [], False),
])
def test_hsts_only_in_production_over_https(world, monkeypatch, env, base, peer, proto, expected):  # noqa: F811
    c = TestClient(app_in(world, monkeypatch, env), base_url=base, client=(peer, 1))
    r = c.get("/health", headers=[("X-Forwarded-Proto", v) for v in proto])
    assert r.headers.get("strict-transport-security") == (HSTS if expected else None)


def test_an_unknown_environment_still_raises(world, monkeypatch):  # noqa: F811
    with pytest.raises(RuntimeError, match="LYNX_ENV"):
        app_in(world, monkeypatch, "prod")
    monkeypatch.setenv("LYNX_ENV", "development")
    assert config.LYNX_ENV == "development"
