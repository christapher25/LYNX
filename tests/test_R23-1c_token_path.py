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


@pytest.mark.parametrize("rel", ["data/x/token_hashes.json", "data/token_hashes.json", "data/a/b/c.json"])
def test_a_path_under_data_is_allowed(cfg, monkeypatch, rel):
    assert get(cfg, monkeypatch, ROOT / rel) == ROOT / rel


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
