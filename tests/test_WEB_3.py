"""WEB-3: a static token file is for test systems. With LYNX_ENV=production it is not read; in development it still works; an unknown value of
LYNX_ENV still refuses to start."""
import pytest
from fastapi.testclient import TestClient

from tests.test_R23_2b_rate_limits import bearer, make, world  # noqa: F401 - world is a fixture

pytestmark = pytest.mark.usefixtures("trust_test_key")


def _get(world):  # noqa: F811
    c = TestClient(make(world)[0])
    return c.get("/v1/lite/summary", headers=bearer()).status_code


@pytest.mark.parametrize("env", [None, "development", "test"])
def test_a_static_token_works_outside_production(world, monkeypatch, env):  # noqa: F811
    monkeypatch.delenv("LYNX_ENV", raising=False) if env is None else monkeypatch.setenv("LYNX_ENV", env)
    assert _get(world) == 200


def test_a_static_token_is_refused_in_production(world, monkeypatch):  # noqa: F811
    monkeypatch.setenv("LYNX_ENV", " Production ")
    assert _get(world) in (401, 503)          # 503 when no user sign-in is configured either: nothing could be accepted


def test_an_unknown_environment_still_raises(world, monkeypatch):  # noqa: F811
    monkeypatch.setenv("LYNX_ENV", "prod")
    with pytest.raises(RuntimeError, match="LYNX_ENV"):
        make(world)
