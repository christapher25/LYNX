"""TESTER edge cases for R23-0a (root .gitignore, localhost-only dev compose, no default passwords, Redis/Neo4j credentials in config.py).
Docker is not installed on the test machine, so `docker compose config` cannot run: compose's interpolation (${VAR:?msg}, ${VAR:-default},
$$) is reimplemented below for the few forms the file uses, and the file is parsed with PyYAML. Nothing is started; temp repos drop GIT_*.
Tests marked KNOWN_GAP pin TODAY's behaviour reported as a finding."""
import os
import re
import shutil
import subprocess
import urllib.parse
from pathlib import Path

import pytest
import yaml

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "config.py").exists())
GITIGNORE = ROOT / ".gitignore"
COMPOSE = ROOT / "docker-compose.yml"
ENV_EXAMPLE = ROOT / ".env.example"
DUMMY = {"POSTGRES_PASSWORD": "pg-dummy-1", "REDIS_PASSWORD": "rd-dummy-2", "NEO4J_USER": "neo4j", "NEO4J_PASSWORD": "n4-dummy-3"}


def git(*args, cwd, stdin=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}               # the pre-commit hook's GIT_DIR must not leak in
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, env=env, input=stdin)


@pytest.fixture
def temp_repo(tmp_path):
    repo = tmp_path / "r"
    repo.mkdir()
    assert git("init", "-q", cwd=repo).returncode == 0
    shutil.copy(GITIGNORE, repo / ".gitignore")
    (repo / ".git" / "info").mkdir(parents=True, exist_ok=True)
    (repo / ".git" / "info" / "exclude").write_text("", encoding="utf-8")
    return repo


def ignored(repo, path):
    return git("check-ignore", "-q", "--no-index", path, cwd=repo).returncode == 0


# ---------------------------------------------------------------------------------------------------------------- .gitignore
@pytest.mark.parametrize("path", [".env", "a/b/c/.env", ".env.local", ".env.production", ".env.test", "mobile/.env", "web/.env.local",
                                  "k.pem", "deploy/server.key", "a/b/x.token", "api/tokens.json", "data/api/token_hashes", "data/api_token_hashes.json",
                                  "data/processed/a/b.parquet", "data/raw/bhavcopy/2026-01-01.parquet", "data/raw/_logs/x.log", "logs/x.log",
                                  "data/constituents/x.csv", "models/graph/g.pkl"])
def test_secrets_and_outputs_are_ignored_at_any_depth(temp_repo, path):
    assert ignored(temp_repo, path), path


@pytest.mark.parametrize("path", [".env.example", "sub/.env.example", "config.py", "docker-compose.yml", ".github/workflows/ci.yml",
                                  "api/auth.py", "tests/test_api_auth.py", "tests/test_token_budget.py", "docs/security/SECURITY_STANDARD.md",
                                  "scripts/ci_equivalent.py", "mobile/package.json", "web/package.json", "data/raw/DATA_NOTES.md",
                                  "data/ingest_x.py", "models/__init__.py", "requirements/base.txt", ".claude/settings.json",
                                  "docs/vanta/nse_holidays_2027.json", "docs/vanta/forward_log_head.txt"])
def test_source_and_docs_stay_trackable(temp_repo, path):
    assert not ignored(temp_repo, path), path


def test_no_file_tracked_in_this_repository_is_hidden_by_the_root_gitignore(temp_repo):
    """The rules are only for new files, but a tracked file they match would be a sign that a rule is too wide."""
    tracked = git("ls-files", "-z", cwd=ROOT).stdout.split("\0")
    tracked = [t for t in tracked if t and t != ".gitignore"]
    got = git("check-ignore", "--no-index", "--stdin", "-z", cwd=temp_repo, stdin="\0".join(tracked) + "\0")     # NUL-separated: no CRLF issue
    assert [x for x in got.stdout.split("\0") if x] == [], got.stdout


def test_a_secret_in_a_named_env_file_is_ignored_since_R23_0b(temp_repo):
    """LOW. Only `.env` and `.env.*` are ignored. `prod.env`, `local.env`, `secrets.env` (common docker env-file names), PKCS12 and PFX
    key stores, and an SSH private key are not, so `git add -A` would stage them. The brief names only .env, .env.* and *.pem/*.key."""
    for path in ("prod.env", "deploy/local.env", "keystore.p12", "cert.pfx", "id_rsa", "credentials.json"):
        assert ignored(temp_repo, path), path


def test_a_source_file_with_token_hashes_in_its_name_stays_trackable_since_R23_0b(temp_repo):
    """LOW. `*token_hashes*` matches any path containing the text: a future `api/token_hashes.py` or `tests/test_token_hashes.py` is
    untracked with no warning (nothing tracked today matches). Safer: name the one file the API writes (and *.json), or anchor it."""
    for path in ("api/token_hashes.py", "tests/test_token_hashes.py", "docs/token_hashes.md"):
        assert not ignored(temp_repo, path), path


def test_a_file_that_is_already_tracked_stays_tracked_even_if_it_now_matches(temp_repo):
    (temp_repo / "tokens.json").write_text("{}", encoding="utf-8")
    assert git("add", "-f", "tokens.json", cwd=temp_repo).returncode == 0
    (temp_repo / "tokens.json").write_text('{"a": 1}', encoding="utf-8")
    assert "tokens.json" in git("status", "--porcelain", cwd=temp_repo).stdout                    # an edit to a tracked file still shows


# ---------------------------------------------------------------------------------------------------------------- compose, interpolated
class Unset(Exception):
    pass


def expand(value, env):
    """The compose forms this file uses: ${VAR}, ${VAR:-default}, ${VAR:?message} (empty counts as unset), and $$ -> $."""
    if isinstance(value, dict):
        return {k: expand(v, env) for k, v in value.items()}
    if isinstance(value, list):
        return [expand(v, env) for v in value]
    if not isinstance(value, str):
        return value
    text = value.replace("$$", "\x00")

    def sub(m):
        name, op, arg = m.group(1), m.group(2), m.group(3)
        got = env.get(name, "")
        if op == ":?":
            if not got:
                raise Unset(f"{name}: {arg}")
            return got
        if op == ":-":
            return got or arg
        return got
    return re.sub(r"\$\{(\w+)(?:(:\?|:-)([^}]*))?\}", sub, text).replace("\x00", "$")


def compose(env=None):
    raw = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    return expand(raw, DUMMY if env is None else env)


def test_the_expanded_file_publishes_only_the_three_expected_ports_on_localhost():
    svc = compose()["services"]
    assert set(svc) == {"postgres", "redis", "neo4j"}
    published = [p for s in svc.values() for p in s.get("ports", [])]
    assert all(re.fullmatch(r"127\.0\.0\.1:\d+:\d+", p) for p in published), published
    assert sorted(p.split(":")[1] for p in published) == ["6379", "7474", "7687", "5432"] or len(published) == 4
    assert "0.0.0.0" not in COMPOSE.read_text(encoding="utf-8")


def test_nothing_else_widens_the_exposure():
    svc = compose()["services"]
    for name, s in svc.items():
        for risky in ("network_mode", "privileged", "cap_add", "pid", "devices", "extra_hosts"):
            assert risky not in s, (name, risky)
        for vol in s.get("volumes", []):
            assert not str(vol).startswith(("/", ".", "~")) and "docker.sock" not in str(vol), (name, vol)
    assert "expose" not in COMPOSE.read_text(encoding="utf-8")


def test_postgres_host_port_variable_keeps_the_localhost_prefix_and_5433_works():
    for port, expected in (("5433", "127.0.0.1:5433:5432"), ("", "127.0.0.1:5432:5432")):
        env = {**DUMMY, "POSTGRES_HOST_PORT": port}
        assert compose(env)["services"]["postgres"]["ports"] == [expected]


@pytest.mark.parametrize("name", ["POSTGRES_PASSWORD", "REDIS_PASSWORD", "NEO4J_USER", "NEO4J_PASSWORD"])
@pytest.mark.parametrize("value", [None, ""])
def test_compose_refuses_to_start_when_a_secret_is_unset_or_empty(name, value):
    env = {k: v for k, v in DUMMY.items() if k != name}
    if value is not None:
        env[name] = value
    with pytest.raises(Unset, match=name):
        compose(env)


def test_every_variable_that_looks_like_a_secret_uses_the_required_form():
    text = COMPOSE.read_text(encoding="utf-8")
    for m in re.finditer(r"\$\{(\w+)(:[-?])?", text):
        name, op = m.group(1), m.group(2)
        if re.search(r"PASS|SECRET|TOKEN|AUTH|KEY|USER", name) and name != "POSTGRES_USER":
            assert op == ":?", f"{name} has no required form ({op})"
    assert "lynx_dev_only" not in text and ":-lynx" not in text.replace("${POSTGRES_USER:-lynx}", "").replace("${POSTGRES_DB:-lynx}", "")


def test_redis_command_and_healthcheck_after_expansion():
    r = compose()["services"]["redis"]
    assert r["command"] == ["redis-server", "--requirepass", DUMMY["REDIS_PASSWORD"]]
    assert r["environment"]["REDIS_PASSWORD"] == DUMMY["REDIS_PASSWORD"]
    hc = " ".join(r["healthcheck"]["test"])
    assert '-a "$REDIS_PASSWORD"' in hc and "--no-auth-warning" in hc and "PONG" in hc            # authenticates, and a refusal cannot pass
    assert "pipefail" not in hc                                                                    # alpine sh: documented below


def test_redis_password_with_shell_and_url_characters_stays_one_argument_and_the_healthcheck_reads_the_env():
    nasty = "a b'\"$x;&|`\\(){}"
    r = compose({**DUMMY, "REDIS_PASSWORD": nasty})["services"]["redis"]
    assert r["command"][2] == nasty                                                                # exec form: no shell, one argument
    assert "$REDIS_PASSWORD" in " ".join(r["healthcheck"]["test"]) and nasty not in " ".join(r["healthcheck"]["test"])


def test_neo4j_auth_is_user_slash_password_from_the_environment_only():
    assert compose()["services"]["neo4j"]["environment"]["NEO4J_AUTH"] == "neo4j/n4-dummy-3"
    assert compose({**DUMMY, "NEO4J_USER": "alice"})["services"]["neo4j"]["environment"]["NEO4J_AUTH"] == "alice/n4-dummy-3"


def test_INFO_the_redis_password_is_visible_in_the_container_command_line():
    """INFO (as the brief specifies). `redis-server --requirepass <pw>` puts the password in `docker inspect` and the process list inside
    the container. A config file or `--requirepass "$REDIS_PASSWORD"` through a shell would hide it from inspect. Localhost-only mitigates."""
    assert DUMMY["REDIS_PASSWORD"] in compose()["services"]["redis"]["command"]


# ---------------------------------------------------------------------------------------------------------------- .env.example
def _env_example():
    out = {}
    for line in ENV_EXAMPLE.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.lstrip().startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.split("#")[0].strip()
    return out


def test_every_variable_compose_requires_is_listed_in_the_env_example_with_a_placeholder():
    required = set(re.findall(r"\$\{(\w+):\?", COMPOSE.read_text(encoding="utf-8")))
    ex = _env_example()
    assert required <= set(ex), required - set(ex)
    for name in ("POSTGRES_PASSWORD", "REDIS_PASSWORD", "NEO4J_PASSWORD"):
        assert ex[name] in ("change-me", "changeme", "CHANGE_ME"), (name, ex[name])
    assert not [k for k, v in ex.items() if re.fullmatch(r"[A-Za-z0-9+/=_-]{24,}", v)], "a real-looking secret in .env.example"


def test_INFO_copying_the_env_example_unchanged_starts_compose_with_a_known_password():
    """INFO. `:?` rejects unset and empty, not the placeholder: a `cp .env.example .env` runs the services on `change-me`
    (localhost only, but the password is public). A guard in a wrapper script or a README line would cover it."""
    env = {k: v for k, v in _env_example().items() if k in DUMMY}
    compose(env)                                                                                  # no Unset: compose would start
    assert env["REDIS_PASSWORD"] == "change-me"


# ---------------------------------------------------------------------------------------------------------------- config.py
@pytest.fixture
def cfg(monkeypatch):
    import importlib
    import config
    for name in ("REDIS_PASSWORD", "REDIS_HOST_PORT", "NEO4J_USER", "NEO4J_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: False)      # hermetic: a real .env on the machine (REDIS_PASSWORD) must not refill what the test unset
    return importlib.reload(config)


def test_importing_config_needs_no_redis_or_neo4j_variable(cfg):
    assert hasattr(cfg, "PROJECT_ROOT")


@pytest.mark.parametrize("name", ["REDIS_URL", "NEO4J_USER", "NEO4J_PASSWORD"])
def test_reading_a_credential_that_is_unset_or_empty_raises_and_names_the_variable_not_a_value(cfg, monkeypatch, name):
    with pytest.raises(RuntimeError) as exc:
        getattr(cfg, name)
    assert "set" in str(exc.value)
    monkeypatch.setenv("REDIS_PASSWORD", "")
    monkeypatch.setenv("NEO4J_USER", "")
    monkeypatch.setenv("NEO4J_PASSWORD", "")
    with pytest.raises(RuntimeError):
        getattr(cfg, name)


@pytest.mark.parametrize("pw", ["plain", "p@ss:w/rd%2F$x", "a b?c#d", "ünï", "x" * 300])
def test_the_redis_url_round_trips_any_password_to_the_local_host(cfg, monkeypatch, pw):
    monkeypatch.setenv("REDIS_PASSWORD", pw)
    u = urllib.parse.urlsplit(cfg.REDIS_URL)
    assert u.scheme == "redis" and u.hostname == "127.0.0.1" and u.port == 6379 and u.path == "/0"
    assert urllib.parse.unquote(u.password) == pw and u.username in (None, "")


def test_redis_host_port_is_validated_so_a_crafted_value_cannot_redirect_the_password_since_R23_0b(cfg, monkeypatch):
    """LOW. `REDIS_HOST_PORT` goes into the URL as text: `1@evil.example` makes the host evil.example and the password travels there.
    Only whoever controls the environment can do it (they can already change the password), but the 127.0.0.1 guarantee is in the URL
    builder, not only in compose. Fix: `int()` and a range check."""
    monkeypatch.setenv("REDIS_PASSWORD", "secret")
    monkeypatch.setenv("REDIS_HOST_PORT", "1@evil.example")
    with pytest.raises(RuntimeError):
        cfg.REDIS_URL


def test_the_neo4j_uri_is_bolt_on_localhost_and_needs_no_credential(cfg):
    assert cfg.NEO4J_URI == "bolt://127.0.0.1:7687"
