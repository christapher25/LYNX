"""R23-0b: ports that go into a URL are validated; the root .gitignore covers more secret file names and anchors the token-hash rule to data/; .env.example
warns about change-me and `$`."""
import importlib
import shutil
import subprocess
import urllib.parse
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def git(*a, cwd, stdin=None):
    return subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True, input=stdin)


@pytest.fixture
def cfg(monkeypatch):
    monkeypatch.setenv("REDIS_PASSWORD", "secret")
    import config
    return importlib.reload(config)


# ---------------------------------------------------------------------------------------------------------------- ports
@pytest.mark.parametrize("bad", ["1@evil.example", "0", "70000", "65536", "abc", "", "  ", "-1", "80.5", "8 0", "٣٣٣", "1e3", "0x50", "6379/../x"])
def test_an_invalid_redis_port_is_refused_and_the_value_is_not_in_the_error(cfg, monkeypatch, bad):
    monkeypatch.setenv("REDIS_HOST_PORT", bad)
    with pytest.raises(RuntimeError) as e:
        cfg.REDIS_URL
    msg = str(e.value)
    assert "REDIS_HOST_PORT" in msg and "65535" in msg
    if bad.strip():
        assert bad not in msg


@pytest.mark.parametrize("ok,expect", [("1", 1), ("6379", 6379), ("65535", 65535), (" 6380 ", 6380)])
def test_a_valid_redis_port_goes_into_the_url(cfg, monkeypatch, ok, expect):
    monkeypatch.setenv("REDIS_HOST_PORT", ok)
    u = urllib.parse.urlsplit(cfg.REDIS_URL)
    assert u.port == expect and u.hostname == "127.0.0.1"


def test_an_unset_redis_port_uses_the_default(cfg, monkeypatch):
    monkeypatch.delenv("REDIS_HOST_PORT", raising=False)
    assert urllib.parse.urlsplit(cfg.REDIS_URL).port == 6379


# ---------------------------------------------------------------------------------------------------------------- .gitignore
@pytest.fixture
def temp_repo(tmp_path):
    repo = tmp_path / "r"
    repo.mkdir()
    assert git("init", "-q", cwd=repo).returncode == 0
    shutil.copy(ROOT / ".gitignore", repo / ".gitignore")
    (repo / ".git" / "info").mkdir(parents=True, exist_ok=True)
    (repo / ".git" / "info" / "exclude").write_text("", encoding="utf-8")
    return repo


def ignored(repo, path):
    return git("check-ignore", "-q", "--no-index", path, cwd=repo).returncode == 0


@pytest.mark.parametrize("path", ["prod.env", "deploy/prod.env", "keystore.p12", "a/b/cert.pfx", "id_rsa", "home/.ssh/id_rsa", "id_ed25519", "x/id_ed25519",
                                  "credentials.json", "cloud/credentials.json"])
def test_each_new_secret_pattern_ignores_its_sample(temp_repo, path):
    assert ignored(temp_repo, path), path


@pytest.mark.parametrize("path", ["data/token_hashes.json", "data/api/token_hashes.json", "data/api/prod_token_hashes.json", "data/a/b/token_hashes"])
def test_the_token_hash_file_is_ignored_under_data(temp_repo, path):
    assert ignored(temp_repo, path), path


@pytest.mark.parametrize("path", ["api/token_hashes.py", "tests/test_token_hashes.py", "docs/token_hashes.md", "scripts/make_token_hashes.py"])
def test_source_files_with_token_hashes_in_the_name_stay_trackable(temp_repo, path):
    assert not ignored(temp_repo, path), path


@pytest.mark.parametrize("path", ["id_rsa.pub", "id_ed25519.pub", "docs/credentials.md", "credentials.json.example", ".env.example"])
def test_public_or_example_files_are_not_hidden_by_the_new_patterns(temp_repo, path):
    assert not ignored(temp_repo, path), path


def test_no_tracked_file_is_ignored_by_the_root_gitignore(temp_repo):
    tracked = [t for t in git("ls-files", "-z", cwd=ROOT).stdout.split("\0") if t and t != ".gitignore"]
    got = git("check-ignore", "--no-index", "--stdin", "-z", cwd=temp_repo, stdin="\0".join(tracked) + "\0")
    assert [x for x in got.stdout.split("\0") if x] == [], got.stdout


def test_the_gitignore_says_which_path_the_token_hash_rule_covers():
    text = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "/data/**/*token_hashes*" in text and "\n*token_hashes*" not in text


# ---------------------------------------------------------------------------------------------------------------- .env.example
def test_env_example_warns_about_change_me_and_dollar_signs():
    lines = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    for key in ("POSTGRES_PASSWORD", "REDIS_PASSWORD", "NEO4J_PASSWORD"):
        i = next(k for k, l in enumerate(lines) if l.startswith(key + "="))
        near = "\n".join(lines[max(0, i - 4):i + 2]).lower()
        assert "change-me" in near and "must be changed" in near, key
    text = "\n".join(lines)
    assert "$$" in text and "interpolat" in text.lower() and "quote" in text.lower()


# ---------------------------------------------------------------------------------------------------------------- LEAD: *.env
@pytest.mark.parametrize("path", ["prod.env", "local.env", "deploy/local.env", "secrets.env", "a/b/staging.env", ".env", ".env.local"])
def test_any_file_ending_in_dot_env_is_ignored(temp_repo, path):
    assert ignored(temp_repo, path), path


def test_env_example_stays_trackable_and_is_tracked():
    assert ".env.example" in git("ls-files", cwd=ROOT).stdout.split("\n")


@pytest.mark.parametrize("path", [".env.example", "sub/.env.example", "docs/env.md", "environment.py", "env/README.md".replace("env/", "envs/")])
def test_example_and_env_like_names_are_not_hidden(temp_repo, path):
    assert not ignored(temp_repo, path), path
