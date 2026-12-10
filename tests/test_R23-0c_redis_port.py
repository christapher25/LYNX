"""R23-0c: the compose Redis host port follows REDIS_HOST_PORT (default 6379), on 127.0.0.1 only. config.REDIS_URL already uses REDIS_HOST_PORT (R23-0b),
so a fixed 6379 in compose would point LYNX at the wrong port. Compose interpolation is expanded in Python (docker is not installed on the test machine)."""
import re
from pathlib import Path

import pytest
import yaml

COMPOSE = Path(__file__).resolve().parents[1] / "docker-compose.yml"
DUMMY = {"POSTGRES_PASSWORD": "p", "REDIS_PASSWORD": "r", "NEO4J_USER": "neo4j", "NEO4J_PASSWORD": "n"}


def expand(value, env):
    if isinstance(value, dict):
        return {k: expand(v, env) for k, v in value.items()}
    if isinstance(value, list):
        return [expand(v, env) for v in value]
    if not isinstance(value, str):
        return value

    def sub(m):
        got = env.get(m.group(1), "")
        if m.group(2) == ":-":
            return got or m.group(3)
        return got
    return re.sub(r"\$\{(\w+)(?:(:\?|:-)([^}]*))?\}", sub, value)


def ports(env):
    raw = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    return {name: s.get("ports", []) for name, s in expand(raw, {**DUMMY, **env})["services"].items()}


def test_the_redis_mapping_references_redis_host_port_with_default_6379():
    raw = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    assert raw["services"]["redis"]["ports"] == ["127.0.0.1:${REDIS_HOST_PORT:-6379}:6379"]


@pytest.mark.parametrize("env,expected", [({}, "127.0.0.1:6379:6379"), ({"REDIS_HOST_PORT": ""}, "127.0.0.1:6379:6379"),
                                          ({"REDIS_HOST_PORT": "6380"}, "127.0.0.1:6380:6379"), ({"REDIS_HOST_PORT": "16379"}, "127.0.0.1:16379:6379")])
def test_the_expanded_redis_port_follows_the_variable(env, expected):
    assert ports(env)["redis"] == [expected]


@pytest.mark.parametrize("value", ["", "6380", "1"])
def test_every_published_port_of_every_service_still_binds_127_0_0_1(value):
    for name, plist in ports({"REDIS_HOST_PORT": value}).items():
        assert plist, name
        assert all(p.startswith("127.0.0.1:") for p in plist), (name, plist)


def test_the_container_side_of_redis_stays_6379_and_other_services_are_unchanged():
    p = ports({"REDIS_HOST_PORT": "6380"})
    assert p["redis"][0].endswith(":6379") and p["postgres"] == ["127.0.0.1:5432:5432"] and p["neo4j"] == ["127.0.0.1:7474:7474", "127.0.0.1:7687:7687"]


def test_the_compose_port_variable_is_the_one_config_reads():
    import config
    assert "REDIS_HOST_PORT" in Path(config.__file__).read_text(encoding="utf-8")
