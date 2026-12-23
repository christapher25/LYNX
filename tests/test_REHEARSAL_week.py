"""The rehearsal's default --calibration-to must pass the real week-end rule (GOLIVE-CAL). Made-up calendar, no real data."""
import pandas as pd
import pytest

import config
from scripts import rehearse_forward_log as R
from scripts import run_forward_log as rfl
from vanta import forward_log as fl

SUNDAY = pd.Timestamp("2026-02-01")          # a Sunday session, as in 2026
CAL = pd.bdate_range("2026-01-01", "2026-03-13").drop([pd.Timestamp("2026-01-26")]).append(pd.DatetimeIndex([SUNDAY])).sort_values()


@pytest.fixture
def provider(tmp_path, monkeypatch):
    """The real provider's week rule on the made-up calendar; only the two readers of files are stood in for."""
    bhavcopy = tmp_path / "bhavcopy"
    bhavcopy.mkdir()
    for d in CAL:
        (bhavcopy / f"{d.date()}.parquet").write_bytes(b"")
    monkeypatch.setattr(config, "BHAVCOPY_DIR", bhavcopy)
    p = rfl.M4Provider(tmp_path / "work")
    p._sessions = CAL
    p.adjusted_last_date = lambda: CAL[-1]
    return p


def check(provider, start, end):
    weeks = provider.calibration_weeks(start, end)
    rfl.assert_calibration_reaches(provider, weeks, end)
    return weeks


def test_the_default_calibration_end_is_a_week_end_by_the_real_rule(provider):
    args = R._parser().parse_args([])
    weeks = check(provider, args.calibration_from, args.calibration_to)
    assert weeks[-1] == SUNDAY
    assert [str(w.date()) for w in weeks] == ["2026-01-02", "2026-01-09", "2026-01-16", "2026-01-23", "2026-02-01"]


def test_the_friday_before_a_sunday_session_is_still_refused(provider):
    with pytest.raises(fl.Refused, match="not the last session of its week"):
        check(provider, "2026-01-02", "2026-01-30")


def test_a_wrong_end_date_is_refused_before_fit_models_runs(provider, tmp_path, monkeypatch):
    """The whole run: exit 2, nothing is called, the report says why."""
    ran = []
    monkeypatch.setattr(R.rfl, "main", lambda argv, **kw: ran.append(argv) or 0)
    monkeypatch.setattr(config, "FORWARD_LOG_DIR", tmp_path / "data" / "forward_log")
    monkeypatch.setattr(R, "choose_weeks", lambda *a: ([(pd.Timestamp("2026-03-06"), pd.Timestamp("2026-03-09"), [])], False))
    code = R.main(["--out-base", str(tmp_path / "base"), "--calibration-to", "2026-01-30"], provider_factory=lambda work: provider)
    report = next((tmp_path / "base").glob("*/rehearsal_report.md")).read_text(encoding="utf-8")
    assert code == R.EXIT_REFUSED and ran == []
    assert "| 0 | preflight |" in report and "calibrate would refuse" in report and "not the last session of its week" in report


def test_the_default_dates_pass_the_preflight(provider):
    args = R._parser().parse_args([])
    assert R.calibration_problems(provider, args.calibration_from, args.calibration_to) == []
