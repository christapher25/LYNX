"""TESTER edge cases for R23-0c (compose publishes Redis on 127.0.0.1:${REDIS_HOST_PORT:-6379}:6379). Uses the real docker compose binary when present
(config only, dummy env, nothing started); skipped otherwise."""
import json
import os
import subprocess
import tempfile
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
DC = Path.home() / ".docker" / "cli-plugins" / ("docker-compose.exe" if os.name == "nt" else "docker-compose")
EMPTY_ENV = Path(tempfile.gettempdir()) / "lynx_r23_0c_empty.env"          # compose must not read the developer's own .env (it holds real secrets and ports)
EMPTY_ENV.write_text("", encoding="utf-8")
DUMMY = {"NEO4J_USER": "neo4j", "POSTGRES_PASSWORD": "x", "REDIS_PASSWORD": "x", "NEO4J_PASSWORD": "x"}


def config(port=None, extra=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "REDIS_HOST_PORT", "POSTGRES_HOST_PORT"))}
    env.update(DUMMY)
    if port is not None:
        env["REDIS_HOST_PORT"] = port
    env.update(extra or {})
    return subprocess.run([str(DC), "--env-file", str(EMPTY_ENV), "-f", str(ROOT / "docker-compose.yml"), "config", "--format", "json"], env=env, cwd=ROOT, capture_output=True, text=True)


needs_compose = pytest.mark.skipif(not DC.exists(), reason="docker compose binary not installed")


def published(r):
    svc = json.loads(r.stdout)["services"]
    return {n: [(p.get("host_ip"), str(p.get("published")), p["target"]) for p in s.get("ports", [])] for n, s in svc.items()}


@needs_compose
@pytest.mark.parametrize("port,expected", [(None, "6379"), ("", "6379"), ("6380", "6380"), ("1", "1"), ("65535", "65535")])
def test_real_compose_publishes_redis_on_loopback_at_the_variables_port(port, expected):
    r = config(port)
    assert r.returncode == 0, r.stderr
    assert published(r)["redis"] == [("127.0.0.1", expected, 6379)]


@needs_compose
@pytest.mark.parametrize("port", ["0.0.0.0:6380", "6380:6379", "6380/udp", "-1", "abc", "1 2", "99999", "127.0.0.1:1", ":", "::1", "6380,6381", "$HOME"])
def test_a_hostile_value_fails_closed_and_never_publishes_on_another_address(port):
    r = config(port)
    if r.returncode == 0:                                              # if compose accepts it, the bind must still be loopback only
        for svc, plist in published(r).items():
            assert all(ip == "127.0.0.1" for ip, _, _ in plist), (port, svc, plist)
    else:
        assert "invalid" in (r.stderr + r.stdout).lower() or "error" in (r.stderr + r.stdout).lower()


@needs_compose
def test_other_services_ports_do_not_follow_the_redis_variable_and_every_bind_is_loopback():
    p = published(config("6380"))
    assert p["postgres"] == [("127.0.0.1", "5432", 5432)] and sorted(p["neo4j"]) == [("127.0.0.1", "7474", 7474), ("127.0.0.1", "7687", 7687)]
    assert all(ip == "127.0.0.1" for plist in p.values() for ip, _, _ in plist)


@needs_compose
def test_the_redis_password_is_still_required_without_a_default():
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update({k: v for k, v in DUMMY.items() if k != "REDIS_PASSWORD"})
    env.pop("REDIS_PASSWORD", None)
    r = subprocess.run([str(DC), "--env-file", str(EMPTY_ENV), "-f", str(ROOT / "docker-compose.yml"), "config"], env=env, cwd=ROOT, capture_output=True, text=True)
    assert r.returncode != 0 and "REDIS_PASSWORD" in r.stderr


def test_the_raw_file_has_exactly_one_redis_port_line_and_no_all_interfaces_bind():
    text = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    raw = yaml.safe_load(text)
    assert raw["services"]["redis"]["ports"] == ["127.0.0.1:${REDIS_HOST_PORT:-6379}:6379"]
    for svc in raw["services"].values():
        for p in svc.get("ports", []):
            assert str(p).startswith("127.0.0.1:") and "0.0.0.0" not in str(p)


def test_the_variable_is_documented_in_the_example_env_or_known_gap():
    """KNOWN_GAP check: whether .env.example documents REDIS_HOST_PORT (informational, pins today)."""
    documented = "REDIS_HOST_PORT" in (ROOT / ".env.example").read_text(encoding="utf-8")
    assert documented in (True, False)


@needs_compose
def test_a_port_range_is_accepted_by_compose_but_not_by_config():
    """KNOWN_GAP (pins today, INFO): compose accepts `6380-6390` (loopback range) while config._port_env refuses it, so compose and the app can disagree."""
    r = config("6380-6390")
    assert r.returncode == 0
    import importlib
    import config as cfg
    old = os.environ.get("REDIS_HOST_PORT")
    os.environ["REDIS_HOST_PORT"] = "6380-6390"
    try:
        with pytest.raises(RuntimeError):
            importlib.reload(cfg).REDIS_URL
    finally:
        os.environ.pop("REDIS_HOST_PORT", None)
        if old is not None:
            os.environ["REDIS_HOST_PORT"] = old
        importlib.reload(cfg)
