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
