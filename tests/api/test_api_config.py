"""APP-1: the three config settings. Importing config never needs them; the token-hash path has no default (unset -> None, and the API
then answers 503, never open access); allowed origins default to none."""
import subprocess
import sys
from pathlib import Path

import config

REPO = Path(__file__).resolve().parents[2]


def test_snapshot_path():
    assert config.SIGNAL_SNAPSHOT_PATH == config.PROCESSED_DATA_DIR / "signal_snapshot" / "latest.json"


def test_token_hashes_path_unset_is_none(monkeypatch):
    monkeypatch.delenv("API_TOKEN_HASHES_PATH", raising=False)
    assert config.API_TOKEN_HASHES_PATH is None
    monkeypatch.setenv("API_TOKEN_HASHES_PATH", "")
    assert config.API_TOKEN_HASHES_PATH is None


def test_token_hashes_path_set(monkeypatch, tmp_path):
    monkeypatch.setenv("API_TOKEN_HASHES_PATH", str(tmp_path / "t.json"))
    assert config.API_TOKEN_HASHES_PATH == tmp_path / "t.json"


def test_allowed_origins(monkeypatch):
    monkeypatch.delenv("API_ALLOWED_ORIGINS", raising=False)
    assert config.API_ALLOWED_ORIGINS == []
    monkeypatch.setenv("API_ALLOWED_ORIGINS", " https://a.example , https://b.example ,")
    assert config.API_ALLOWED_ORIGINS == ["https://a.example", "https://b.example"]


def test_wildcard_origin_is_refused(monkeypatch):
    monkeypatch.setenv("API_ALLOWED_ORIGINS", "*")
    import pytest
    with pytest.raises(RuntimeError, match="wildcard"):
        config.API_ALLOWED_ORIGINS


def test_import_config_needs_none_of_them():
    env = {k: v for k, v in __import__("os").environ.items() if not k.startswith("API_")}
    r = subprocess.run([sys.executable, "-c", "import config"], cwd=REPO, capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr
