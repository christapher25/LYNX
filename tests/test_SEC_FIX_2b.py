"""SEC-FIX-2 ported onto ACCOUNT-1 and WEB-3: the APP-2 headers on the account routes and their errors; the access log stays on (owner)."""
import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import api.main as api_main
from api import ratelimit
from api.guards import API_HEADERS, HSTS
from tests.test_ACCOUNT_1 import ROUTES, call, two  # noqa: F401 - fixtures
from tests.test_R23_2c_passkeys import (FakeStore, auth, clock, engine, enrol, login, store, svc, vault, web)  # noqa: F401 - fixtures

pytestmark = pytest.mark.usefixtures("trust_test_key")
ROOT = Path(__file__).resolve().parents[1]


def carries(response, hsts: bool):
    want = [*API_HEADERS, *([HSTS] if hsts else [])]
    for k, v in want:
        assert response.headers.get_list(k.decode()) == [v.decode()], (response.status_code, k)
    assert hsts or "strict-transport-security" not in response.headers


def production_app(svc, monkeypatch, limiter=None):  # noqa: F811
    monkeypatch.setenv("LYNX_ENV", "production")          # config resolves it lazily; setattr would leave a real attribute behind
    app = api_main.create_app(snapshot_path=None, token_hashes_path=None, allowed_origins=[], auth_service=svc,
                              limiter=limiter or ratelimit.Limiter(FakeStore()))
    return TestClient(app, base_url="https://testserver", raise_server_exceptions=False)


@pytest.mark.parametrize("method,path", ROUTES)
def test_the_account_routes_carry_the_headers_when_they_answer_and_when_they_refuse(two, svc, monkeypatch, method, path):  # noqa: F811
    _, _, [(_, _, a), _] = two
    c = production_app(svc, monkeypatch)
    ok, refused = call(c, method, path, a), call(c, method, path)
    assert refused.status_code == 401
    carries(ok, True)
    carries(refused, True)


def test_account_route_errors_carry_the_headers(two, svc, monkeypatch):  # noqa: F811
    _, _, [(_, _, a), _] = two
    c = production_app(svc, monkeypatch)
    bad = c.post("/v1/me/consent", json={"what": "nope", "version": "1"}, headers=a)
    assert bad.status_code == 422
    carries(bad, True)
    monkeypatch.setattr(svc, "export_account", lambda uid: (_ for _ in ()).throw(RuntimeError("boom")))
    broken = c.get("/v1/me/export", headers=a)
    assert broken.status_code == 500 and broken.json() == {"detail": "internal error"}
    carries(broken, True)
    none = TestClient(api_main.create_app(snapshot_path=None, token_hashes_path=None, allowed_origins=[], auth_service=None,
                                          limiter=ratelimit.Limiter(FakeStore())), base_url="https://testserver").get("/v1/me/export")
    assert none.status_code in (401, 503)
    carries(none, True)


def test_the_access_log_stays_on(web):  # noqa: F811
    assert not logging.getLogger("uvicorn.access").disabled
    for path in [*ROOT.glob("api/**/*.py"), *ROOT.glob("scripts/*.py"), *ROOT.glob("web/scripts/*.mjs"), *ROOT.glob("docker*/**/*"),
                 *ROOT.glob("Dockerfile*")]:
        if path.is_file():
            text = path.read_text(encoding="utf-8", errors="ignore")
            assert "no-access-log" not in text and "access_log=False" not in text, path
