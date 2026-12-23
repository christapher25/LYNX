"""Shared fixtures. R26: the data refresh keeps a lock and a state file under data/processed (data/ is linked to the main checkout in a worktree), so
every test redirects them to its own temporary folder through LYNX_REFRESH_STATE_DIR."""
import pytest


@pytest.fixture(autouse=True)
def _refresh_state_in_tmp(tmp_path_factory, monkeypatch):
    monkeypatch.setenv("LYNX_REFRESH_STATE_DIR", str(tmp_path_factory.mktemp("refresh_state")))


@pytest.fixture(autouse=True)
def _refused_actions_in_tmp(tmp_path_factory, monkeypatch):
    """CA-FOLLOW-UP: the list of refused corporate actions lives under data/; every test gets its own."""
    import config
    monkeypatch.setattr(config, "CORP_ACTIONS_REFUSED_PATH", tmp_path_factory.mktemp("refused") / "refused.json", raising=False)


class _NeverLimits:
    """R23-2b: the default rate limiter of create_app() reads Redis through config.REDIS_URL. Tests must not depend on (or fill the counters of) a Redis
    that happens to run on the machine, so unless a test passes its own limiter, the default store counts nothing."""

    def hit(self, key, window_s):
        return 1


@pytest.fixture(autouse=True)
def _no_real_redis_for_the_default_limiter(monkeypatch):
    import api.ratelimit
    monkeypatch.setattr(api.ratelimit, "_default_store", lambda: _NeverLimits())


@pytest.fixture
def trust_test_key(monkeypatch):
    """P-EXPORT: the committed API fixtures are signed with the published TEST key. A test (or a whole test module through pytestmark) that serves one asks
    for this fixture; nothing else trusts the TEST key (api.snapshot.ALLOW_TEST_KEYS stays False)."""
    import config
    from api import snapshot as snapshot_module
    from pathlib import Path
    monkeypatch.setattr(snapshot_module, "ALLOW_TEST_KEYS", True)
    monkeypatch.setattr(config, "SNAPSHOT_TRUSTED_KEYS_PATH", Path(__file__).parent / "fixtures" / "snapshots" / "TEST_PUBLIC_KEY.json", raising=False)


@pytest.fixture(autouse=True)
def _owner_file_in_tmp(tmp_path_factory, monkeypatch):
    """DECIDE-GATE: a failed refresh writes a notice to the owner's file, weekly runs too; no test may reach the real one."""
    from scripts import run_data_refresh_daily as daily
    owner = tmp_path_factory.mktemp("owner") / "OWNER.md"
    owner.write_text("# OWNER NOTES\n", encoding="utf-8")
    monkeypatch.setattr(daily, "OWNER_FILE", str(owner))
    # DECIDE-SCHED: the daily run reads the forward log for missed weeks; a test never reads the real one through it
    from scripts import forward_decide_scheduled as sched
    no_log = tmp_path_factory.mktemp("no_forward_log")
    monkeypatch.setattr(sched, "_log_root", lambda: no_log)
    # and once a real head file is committed, an empty stand-in log must not read as a lost chain
    monkeypatch.setattr(sched, "_head_file", lambda: no_log / "forward_log_head.txt")
