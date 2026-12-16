"""The API tests run against v2 (signed) snapshots made with the published TEST key. Only here is the TEST key trusted: api.snapshot.ALLOW_TEST_KEYS
is False everywhere else, and tests/test_snapshot_v2.py proves a TEST- key is refused when it is."""
import sys
from pathlib import Path

import pytest

import config
from api import snapshot as snapshot_module

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))        # tests/ for snapshot_v2_support
from snapshot_v2_support import TEST_KEYS_FILE  # noqa: E402


@pytest.fixture(autouse=True)
def _trust_the_test_key(monkeypatch):
    monkeypatch.setattr(snapshot_module, "ALLOW_TEST_KEYS", True)
    monkeypatch.setattr(config, "SNAPSHOT_TRUSTED_KEYS_PATH", TEST_KEYS_FILE, raising=False)
