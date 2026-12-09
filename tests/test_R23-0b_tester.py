"""TESTER edge cases for R23-0b (port parsing, new .gitignore patterns, .env.example wording). Temp repos with GIT_* cleared; nothing real."""
import importlib
import os
import shutil
import subprocess
import urllib.parse
from pathlib import Path

import pytest

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "config.py").exists())


def git(*args, cwd):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, env=env)


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "r"
    r.mkdir()
    assert git("init", "-q", cwd=r).returncode == 0
    shutil.copy(ROOT / ".gitignore", r / ".gitignore")
    (r / ".git" / "info").mkdir(parents=True, exist_ok=True)
    (r / ".git" / "info" / "exclude").write_text("", encoding="utf-8")
    return r


def ignored(repo, path):
    return git("check-ignore", "-q", "--no-index", path, cwd=repo).returncode == 0


@pytest.mark.parametrize("path", ["prod.env", "deploy/local.env", "a/b/secrets.env", "x.env", "keystore.p12", "d/cert.pfx", "id_rsa", "home/.ssh/id_ed25519",
                                  "credentials.json", "cfg/credentials.json", "data/token_hashes.json", "data/a/b/c/api_token_hashes.json", "tokens.json"])
def test_secret_shapes_are_ignored_at_any_depth(repo, path):
    assert ignored(repo, path), path


@pytest.mark.parametrize("path", [".env.example", "sub/.env.example", "id_rsa.pub", "id_ed25519.pub", "api/token_hashes.py", "tests/test_token_hashes.py",
                                  "docs/token_hashes.md", "datax/token_hashes.json", "mydata/token_hashes.json", "credentials.json.example", "env.md",
                                  "docs/environment.md", "src/envelope.py", "config.py"])
def test_look_alikes_and_public_files_stay_trackable(repo, path):
    assert not ignored(repo, path), path


def test_every_tracked_file_is_still_visible_to_git(repo):
    tracked = git("ls-files", "-z", cwd=ROOT).stdout.split("\0")
    tracked = [t for t in tracked if t and t != ".gitignore"]
    got = git("check-ignore", "--no-index", "--stdin", "-z", cwd=repo)
    got = subprocess.run(["git", "check-ignore", "--no-index", "--stdin", "-z"], cwd=repo, capture_output=True, text=True,
                         input="\0".join(tracked) + "\0", env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")})
    assert [x for x in got.stdout.split("\0") if x] == []


# ---------------------------------------------------------------------------------------------------------------- the port
@pytest.fixture
def cfg(monkeypatch):
    import config
    for name in ("REDIS_HOST_PORT", "REDIS_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("REDIS_PASSWORD", "pw")
    return importlib.reload(config)


@pytest.mark.parametrize("value,port", [("6379", 6379), ("1", 1), ("65535", 65535), (" 6380 ", 6380), ("06379", 6379), ("6379\n", 6379), ("00080", 80)])
def test_valid_ports_are_accepted_and_the_url_carries_the_integer(cfg, monkeypatch, value, port):
    monkeypatch.setenv("REDIS_HOST_PORT", value)
    u = urllib.parse.urlsplit(cfg.REDIS_URL)
    assert u.hostname == "127.0.0.1" and u.port == port


def test_an_unset_port_gives_6379(cfg):
    assert urllib.parse.urlsplit(cfg.REDIS_URL).port == 6379


@pytest.mark.parametrize("value", ["1@evil.example", "0", "65536", "70000", "abc", "", "   ", "-1", "+80", "1e3", "80.0", "6379/0", "6379:1", "٦٣٧٩",
                                   "６３７９", "0x1BEB", "123456", "1 2", "6379@evil", "http://evil", "%36379", "NaN", "inf"])
def test_every_hostile_port_value_is_refused_and_the_message_never_contains_it(cfg, monkeypatch, value):
    monkeypatch.setenv("REDIS_HOST_PORT", value)
    with pytest.raises(RuntimeError) as exc:
        cfg.REDIS_URL
    text = str(exc.value)
    assert "REDIS_HOST_PORT" in text and "65535" in text
    if value.strip():
        assert value.strip() not in text


def test_a_bad_port_does_not_stop_the_import_of_config_nor_the_other_credentials(cfg, monkeypatch):
    monkeypatch.setenv("REDIS_HOST_PORT", "1@evil.example")
    monkeypatch.setenv("NEO4J_USER", "neo4j")
    monkeypatch.setenv("NEO4J_PASSWORD", "pw")
    assert cfg.NEO4J_USER == "neo4j" and cfg.NEO4J_URI == "bolt://127.0.0.1:7687"
    with pytest.raises(RuntimeError):
        cfg.REDIS_URL


def test_the_port_cannot_move_the_host_even_with_a_url_special_password(cfg, monkeypatch):
    monkeypatch.setenv("REDIS_PASSWORD", "p@ss:w/rd?#")
    monkeypatch.setenv("REDIS_HOST_PORT", "6390")
    u = urllib.parse.urlsplit(cfg.REDIS_URL)
    assert u.hostname == "127.0.0.1" and u.port == 6390 and urllib.parse.unquote(u.password) == "p@ss:w/rd?#"


# ---------------------------------------------------------------------------------------------------------------- .env.example
def test_the_env_example_warns_about_change_me_and_dollar_signs_and_has_no_real_looking_secret():
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    for name in ("POSTGRES_PASSWORD", "REDIS_PASSWORD", "NEO4J_PASSWORD"):
        assert f"{name} must be changed" in text
    assert "single quotes" in text and "$$" in text
    values = [l.split("=", 1)[1].strip() for l in text.splitlines() if "=" in l and not l.lstrip().startswith("#")]
    assert not [v for v in values if len(v) >= 24 and v.replace("-", "").isalnum()]


def test_INFO_a_token_hash_file_kept_inside_the_repo_but_outside_data_is_no_longer_ignored(repo):
    """INFO (DEV-A noted it). API_TOKEN_HASHES_PATH has no default and the rule is anchored at /data/: a hash file at the repository root or under
    another folder is visible to `git add`. Only the owner's choice of path prevents it; a guard in `_api_token_hashes_path` (refuse a path inside
    the repository outside data/) would close it."""
    assert not ignored(repo, "api_token_hashes.json") and not ignored(repo, "secrets/token_hashes.json")
