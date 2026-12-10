"""Shared fixtures. R26: the data refresh keeps a lock and a state file under data/processed (data/ is linked to the main checkout in a worktree), so
every test redirects them to its own temporary folder through LYNX_REFRESH_STATE_DIR."""
import pytest


@pytest.fixture(autouse=True)
def _refresh_state_in_tmp(tmp_path_factory, monkeypatch):
    monkeypatch.setenv("LYNX_REFRESH_STATE_DIR", str(tmp_path_factory.mktemp("refresh_state")))
