"""R23-0a (SUP-1, SUP-6; gaps G1 and G2 of docs/security/SECURITY_STANDARD.md): the root .gitignore is committed and keeps .env, keys and
the API's token-hash files out of git; the dev compose file publishes Postgres, Redis and Neo4j on 127.0.0.1 only, takes every password from
.env with no default, starts Redis with requirepass, and config.py reads the Redis and Neo4j credentials. Nothing here starts a container."""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "config.py").exists())
GITIGNORE = ROOT / ".gitignore"
COMPOSE = ROOT / "docker-compose.yml"
ENV_EXAMPLE = ROOT / ".env.example"


def git(*args, cwd, isolated=False):
    """isolated: a throwaway repo; the pre-commit hook's GIT_DIR / GIT_INDEX_FILE must not leak into it."""
    env = {k: v for k, v in os.environ.items() if not (isolated and k.startswith("GIT_"))}
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, env=env)


# ------------------------------------------------------------------------------------------------------------------ SUP-1
def test_root_gitignore_is_tracked():
    got = git("ls-files", "--error-unmatch", ".gitignore", cwd=ROOT)
    assert got.returncode == 0, "the root .gitignore is not tracked: a fresh clone would not ignore .env"


@pytest.fixture
def temp_repo(tmp_path):
    repo = tmp_path / "r"
    repo.mkdir()
    assert git("init", "-q", cwd=repo, isolated=True).returncode == 0
    shutil.copy(GITIGNORE, repo / ".gitignore")
    # the repo's own local exclude list must not be what ignores the files: an empty one here
    (repo / ".git" / "info").mkdir(parents=True, exist_ok=True)
    (repo / ".git" / "info" / "exclude").write_text("", encoding="utf-8")
    return repo


def ignored(repo, path):
    return git("check-ignore", "-q", "--no-index", path, cwd=repo, isolated=True).returncode == 0


@pytest.mark.parametrize("path", [".env", ".env.local", ".env.production", ".env.staging", "sub/.env", "keys/server.pem", "id.key",
                                  "deploy/tls/private.key", "data/api_token_hashes.json", "data/secrets/token_hashes.json", "tokens.json",
                                  "data/processed/x.parquet", "logs/a.log", "models/checkpoints/m.pt", "__pycache__/a.pyc"])
def test_root_gitignore_ignores_env_and_keys(temp_repo, path):
    assert ignored(temp_repo, path), f"{path} is not ignored by the root .gitignore"


@pytest.mark.parametrize("path", [".env.example", "config.py", "docker-compose.yml", "data/raw/DATA_NOTES.md", "docs/security/SECURITY_STANDARD.md",
                                  "scripts/run_forward_log.py"])
def test_root_gitignore_does_not_hide_source(temp_repo, path):
    assert not ignored(temp_repo, path), f"{path} must stay trackable"


def test_root_gitignore_has_no_duplicate_tail_block():
    text = GITIGNORE.read_text(encoding="utf-8")
    assert "Append to LYNX_V1" not in text
    rules = [l.strip() for l in text.splitlines() if l.strip() and not l.lstrip().startswith("#")]
    assert len(rules) == len(set(rules)), [r for r in rules if rules.count(r) > 1]


# ------------------------------------------------------------------------------------------------------------------ SUP-6
def compose():
    return yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))


def env_of(svc) -> dict:
    e = svc.get("environment", {})
    return e if isinstance(e, dict) else dict(x.split("=", 1) for x in e)


def test_compose_binds_localhost_and_has_no_default_passwords():
    c = compose()
    services = c["services"]
    assert {"postgres", "redis", "neo4j"} <= set(services)
    for name, svc in services.items():
        for port in svc.get("ports", []):
            assert str(port).startswith("127.0.0.1:"), f"{name}: port {port!r} is not bound to 127.0.0.1"
    for name, svc in services.items():
        for key, value in env_of(svc).items():
            if re.search(r"PASSWORD|AUTH|SECRET|TOKEN", key.upper()):
                assert ":-" not in str(value), f"{name}.{key} has a default: {value!r}"
                assert ":?" in str(value), f"{name}.{key} must be required with ${{VAR:?message}}: {value!r}"
    text = COMPOSE.read_text(encoding="utf-8")
    assert "lynx_dev_only" not in text
    for var in re.findall(r"\$\{([A-Z0-9_]*(?:PASSWORD|SECRET|TOKEN)[A-Z0-9_]*)([^}]*)\}", text):
        assert var[1].startswith(":?"), f"{var[0]} is used without the required form: {var}"


def test_compose_keeps_the_postgres_host_port_override_and_the_data_volume():
    c = compose()
    ports = c["services"]["postgres"]["ports"]
    assert ports == ["127.0.0.1:${POSTGRES_HOST_PORT:-5432}:5432"]
    assert "postgres_data" in c["volumes"] and "postgres_data:/var/lib/postgresql/data" in c["services"]["postgres"]["volumes"]
    assert {"redis_data", "neo4j_data"} <= set(c["volumes"])


def test_neo4j_ports_are_the_browser_and_bolt_ports_on_localhost():
    assert sorted(compose()["services"]["neo4j"]["ports"]) == ["127.0.0.1:7474:7474", "127.0.0.1:7687:7687"]
    assert compose()["services"]["redis"]["ports"] == ["127.0.0.1:${REDIS_HOST_PORT:-6379}:6379"]     # R23-0c: follows REDIS_HOST_PORT, default 6379


def test_redis_requires_password():
    r = compose()["services"]["redis"]
    cmd = r["command"] if isinstance(r["command"], str) else " ".join(r["command"])
    assert "--requirepass" in cmd and "${REDIS_PASSWORD:?" in cmd
    hc = " ".join(r["healthcheck"]["test"]) if isinstance(r["healthcheck"]["test"], list) else r["healthcheck"]["test"]
    assert "redis-cli" in hc and ("-a " in hc or "REDISCLI_AUTH" in hc or "--pass" in hc), f"the Redis healthcheck does not authenticate: {hc}"
    assert "REDIS_PASSWORD" in " ".join(f"{k}={v}" for k, v in env_of(r).items()) or "REDISCLI_AUTH" in hc


def test_neo4j_auth_and_postgres_password_come_only_from_env():
    s = compose()["services"]
    assert "${NEO4J_PASSWORD:?" in env_of(s["neo4j"])["NEO4J_AUTH"] and "${NEO4J_USER:?" in env_of(s["neo4j"])["NEO4J_AUTH"]
    assert env_of(s["postgres"])["POSTGRES_PASSWORD"].startswith("${POSTGRES_PASSWORD:?")


def test_compose_refuses_to_start_without_the_passwords_when_docker_is_there(tmp_path):
    docker = shutil.which("docker")
    if docker is None:
        pytest.skip("no docker CLI here; the static tests above pin the same rule")
    env = {k: v for k, v in os.environ.items() if k not in ("POSTGRES_PASSWORD", "REDIS_PASSWORD", "NEO4J_PASSWORD", "NEO4J_USER")}
    got = subprocess.run([docker, "compose", "-f", str(COMPOSE), "--env-file", os.devnull, "config", "-q"], capture_output=True, text=True,
                         env=env, cwd=tmp_path, timeout=60)
    if "docker compose" in got.stderr and "unknown" in got.stderr:
        pytest.skip("docker compose plugin not available")
    assert got.returncode != 0 and "PASSWORD" in got.stderr


# ------------------------------------------------------------------------------------------------------------------ clients read config.py
@pytest.fixture
def clean_env(monkeypatch):
    for k in ("REDIS_PASSWORD", "NEO4J_USER", "NEO4J_PASSWORD", "REDIS_HOST_PORT"):
        monkeypatch.delenv(k, raising=False)


def test_importing_config_never_needs_the_redis_or_neo4j_credentials(clean_env):
    got = subprocess.run([sys.executable, "-c", "import config"], cwd=ROOT, capture_output=True, text=True,
                         env={k: v for k, v in os.environ.items() if k not in ("REDIS_PASSWORD", "NEO4J_PASSWORD", "NEO4J_USER")})
    assert got.returncode == 0, got.stderr


def test_config_redis_url_needs_the_password_and_carries_it(clean_env, monkeypatch):
    import config
    with pytest.raises(RuntimeError, match="REDIS_PASSWORD"):
        config.REDIS_URL
    monkeypatch.setenv("REDIS_PASSWORD", "p@ss/word")
    url = config.REDIS_URL
    assert url.startswith("redis://:") and "@127.0.0.1:6379" in url and "p%40ss%2Fword" in url       # quoted, localhost


def test_config_neo4j_settings_need_the_credentials(clean_env, monkeypatch):
    import config
    with pytest.raises(RuntimeError, match="NEO4J_PASSWORD"):
        config.NEO4J_PASSWORD
    with pytest.raises(RuntimeError, match="NEO4J_USER"):
        config.NEO4J_USER
    monkeypatch.setenv("NEO4J_USER", "neo4j")
    monkeypatch.setenv("NEO4J_PASSWORD", "x")
    assert (config.NEO4J_USER, config.NEO4J_PASSWORD) == ("neo4j", "x") and config.NEO4J_URI == "bolt://127.0.0.1:7687"


def test_config_has_no_default_password():
    src = (ROOT / "config.py").read_text(encoding="utf-8")
    assert "lynx_dev_only" not in src
    for name in ("REDIS_PASSWORD", "NEO4J_PASSWORD", "NEO4J_USER"):
        assert not re.search(rf'getenv\(\s*"{name}"\s*,\s*"[^"]+"', src), f"{name} has a default in config.py"


def test_env_example_lists_the_new_variables_with_placeholders_only():
    text = ENV_EXAMPLE.read_text(encoding="utf-8")
    values = {}
    for line in text.splitlines():
        m = re.match(r"#?\s*([A-Z][A-Z0-9_]*)=(.*)$", line.strip())
        if m:
            values[m.group(1)] = m.group(2).split("#")[0].strip()
    for name in ("POSTGRES_PASSWORD", "REDIS_PASSWORD", "NEO4J_USER", "NEO4J_PASSWORD"):
        assert name in values, f"{name} is missing from .env.example"
    for name in ("POSTGRES_PASSWORD", "REDIS_PASSWORD", "NEO4J_PASSWORD"):
        assert values[name] in ("change-me", "<set-a-long-random-password>"), f"{name} must be a placeholder, got {values[name]!r}"
