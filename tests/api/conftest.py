"""The API tests run against v2 (signed) snapshots made with the published TEST key. Only here is the TEST key trusted: api.snapshot.ALLOW_TEST_KEYS
is False everywhere else, and tests/test_snapshot_v2.py proves a TEST- key is refused when it is."""
import pytest


@pytest.fixture(autouse=True)
def _trust_the_test_key(trust_test_key):
    pass
