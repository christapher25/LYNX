"""GOLIVE-CAL, TESTER: refusals leave nothing behind and a later run works; unreadable adjusted files; the file is built once; the one case
the check does not cover (--to is today, mid-week). Synthetic only; the fixture is the developer's."""
import importlib.util
from pathlib import Path

import pandas as pd
import pytest

import config

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("golive_dev", ROOT / "tests" / "test_GOLIVE_calibrate_end.py")
D = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(D)
run = D.run                                                           # the developer's fixture


def test_a_refused_run_leaves_nothing_and_the_rerun_after_the_data_arrives_builds_the_file(run):
    code, _, cal = run(sessions=pd.bdate_range("2026-12-01", "2026-12-23"), adjusted_to="2026-12-23")
    assert code == 2 and D.nothing_written(cal)
    code, out, cal = run()
    assert code == 0 and (cal / "manifest.json").exists()


def test_a_built_file_is_not_rebuilt(run):
    code, _, cal = run()
    before = {p.name: p.read_bytes() for p in cal.iterdir()}
    code, out, cal = run()
    assert code == 2 and "never rebuilt" in out.err
    assert {p.name: p.read_bytes() for p in cal.iterdir()} == before


def test_an_adjusted_file_with_no_dates_does_not_count(run):
    empty = pd.DataFrame({"DATE": pd.Series([], dtype="datetime64[ns]")})
    empty.to_parquet(config.ADJUSTED_PRICES_DIR / "EMPTY.parquet")
    code, out, cal = run(adjusted_to=None)
    assert code == 2 and D.nothing_written(cal) and "no adjusted price file" in out.err


def test_bhavcopy_present_but_adjusted_a_day_behind_is_refused_at_the_holiday_shortened_week(run):
    code, out, cal = run(adjusted_to="2026-12-23")
    assert code == 2 and D.nothing_written(cal) and "end on 2026-12-23" in out.err


@pytest.mark.xfail(strict=True, reason="LOW: --to equal to the newest day on disk is accepted even when its week is not over")
def test_a_to_date_equal_to_today_in_an_unfinished_week_is_refused(run):
    code, _, _ = run(sessions=pd.bdate_range("2026-12-01", "2026-12-22"), adjusted_to="2026-12-22", to="2026-12-22")
    assert code == 2
