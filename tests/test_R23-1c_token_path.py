"""R23-1c item 4: API_TOKEN_HASHES_PATH inside the repository must be under data/ (the only place .gitignore covers); outside the repository is fine.
The error names the variable, not the value."""
import importlib

import pytest

ROOT = __import__("pathlib").Path(__file__).resolve().parents[1]


@pytest.fixture
def cfg(monkeypatch):
    import config
    return importlib.reload(config)


def get(cfg, monkeypatch, value):
    monkeypatch.setenv("API_TOKEN_HASHES_PATH", str(value))
    return cfg.API_TOKEN_HASHES_PATH


@pytest.mark.parametrize("rel", ["token_hashes.json", "api/token_hashes.json", "docs/x.json", "data_other/x.json", "datax/token_hashes.json", "tests/t.json"])
def test_a_path_inside_the_repository_outside_data_is_refused(cfg, monkeypatch, rel):
    with pytest.raises(RuntimeError) as e:
        get(cfg, monkeypatch, ROOT / rel)
    msg = str(e.value)
    assert "API_TOKEN_HASHES_PATH" in msg and rel not in msg and str(ROOT) not in msg


ALLOWED = ["data/x/token_hashes.json", "data/token_hashes.json", "data/api_tokens_token_hashes.json", "data/a/b/my_token_hashes.txt",
           "data/processed/a.json", "data/processed/x/y/z.json", "data/raw/a.json", "data/raw/sub/b.json"]
REFUSED_UNDER_DATA = ["data/x/foo.json", "data/a/b/c.json", "data/foo.json", "data/api_tokens.json", "data/constituents/a.json",
                      "data/rawish/a.json", "data/processed_old/a.json", "data/x/token_hash.json"]


@pytest.mark.parametrize("rel", ALLOWED)
def test_an_allowed_path_is_allowed(cfg, monkeypatch, rel):
    assert get(cfg, monkeypatch, ROOT / rel) == ROOT / rel


@pytest.mark.parametrize("rel", REFUSED_UNDER_DATA)
def test_a_path_under_data_that_gitignore_does_not_cover_is_refused(cfg, monkeypatch, rel):
    with pytest.raises(RuntimeError) as e:
        get(cfg, monkeypatch, ROOT / rel)
    assert "API_TOKEN_HASHES_PATH" in str(e.value) and rel not in str(e.value)


def _ignored(rel):
    import subprocess
    r = subprocess.run(["git", "check-ignore", "-q", "--no-index", rel], cwd=ROOT, capture_output=True)
    return r.returncode == 0


@pytest.mark.parametrize("rel", ALLOWED)
def test_every_allowed_sample_is_ignored_by_git_so_the_guard_and_gitignore_cannot_drift(rel):
    assert _ignored(rel), rel


@pytest.mark.parametrize("rel", ["data/x/foo.json", "data/foo.json", "data/rawish/a.json", "data/processed_old/a.json"])
def test_the_refused_samples_that_are_trackable_are_not_ignored(rel):
    assert not _ignored(rel), rel


def test_a_path_outside_the_repository_is_allowed(cfg, monkeypatch, tmp_path):
    assert get(cfg, monkeypatch, tmp_path / "token_hashes.json") == tmp_path / "token_hashes.json"


def test_a_dotdot_that_climbs_out_of_data_is_refused(cfg, monkeypatch):
    with pytest.raises(RuntimeError):
        get(cfg, monkeypatch, ROOT / "data" / ".." / "api" / "t.json")


def test_a_relative_path_is_judged_from_the_working_directory(cfg, monkeypatch, tmp_path):
    monkeypatch.chdir(ROOT)
    with pytest.raises(RuntimeError):
        get(cfg, monkeypatch, "api/t.json")
    assert get(cfg, monkeypatch, "data/x/t.json").as_posix() == "data/x/t.json"
    monkeypatch.chdir(tmp_path)
    assert get(cfg, monkeypatch, "t.json").as_posix() == "t.json"


def test_unset_or_blank_stays_none(cfg, monkeypatch):
    monkeypatch.delenv("API_TOKEN_HASHES_PATH", raising=False)
    assert cfg.API_TOKEN_HASHES_PATH is None
    monkeypatch.setenv("API_TOKEN_HASHES_PATH", "   ")
    assert cfg.API_TOKEN_HASHES_PATH is None


def test_the_repository_root_itself_is_refused(cfg, monkeypatch):
    with pytest.raises(RuntimeError):
        get(cfg, monkeypatch, ROOT)
