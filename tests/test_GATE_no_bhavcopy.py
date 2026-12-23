"""No bhavcopy file at all is a refusal like any other missing input, not a crash (TESTER, DECIDE-GATE)."""
import pytest

import config
from scripts import run_forward_log as rfl
from vanta import forward_log as fl


def test_no_bhavcopy_file_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "BHAVCOPY_DIR", tmp_path)
    provider = rfl.M4Provider(tmp_path / "work")
    for call in (provider.last_price_date, lambda: provider.require_refresh(newest=True)):
        with pytest.raises(fl.Refused, match="no EQ bhavcopy rows.*nothing was written"):
            call()


def test_no_bhavcopy_file_is_refused_in_the_calendar_step_too(tmp_path, monkeypatch):
    """F16: decide and calibrate ask for the sessions first."""
    from data.trading_calendar import trading_sessions
    from scripts import run_m3
    monkeypatch.setattr(run_m3, "capped_sessions", lambda cap: trading_sessions([tmp_path]))
    provider = rfl.M4Provider(tmp_path / "work")
    for upto in (None, "2026-12-31"):
        with pytest.raises(fl.Refused, match="no sessions found.*nothing was written"):
            provider.sessions(upto)
