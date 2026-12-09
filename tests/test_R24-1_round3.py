"""R24-1 round 3 (LEAD's security pass): a backdated go-live would let decide write permanent MISSED blocks for weeks before the log began
(no backfill, plan sections 4 and 5). go-live refuses, writing nothing, for a date before today's IST date (the log's clock) and, when the
calendar covers the date, for a date that is not a session. A date beyond the end of the calendar cannot be checked yet and is allowed (decide
re-checks T against the calendar anyway)."""
import importlib.util
from pathlib import Path

import pandas as pd
import pytest

from vanta import forward_log as fl

ROOT = Path(__file__).resolve().parents[1]


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tests" / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


A = _load("r24_core_r3", "test_R24-1_forward_log.py")
C = _load("r24_cli_r3", "test_R24-1_cli.py")
CAL = pd.bdate_range("2026-12-01", "2028-02-29")


def fresh(tmp_path, now="2027-01-04 10:00:00"):
    return A.mklog(tmp_path, A.Clock(now))


def test_yesterday_is_refused_and_nothing_is_written(tmp_path):
    log = fresh(tmp_path)
    with pytest.raises(fl.Refused, match="before today"):
        log.record_go_live(pd.Timestamp("2027-01-03"), calendar=CAL)
    assert log.blocks() == [] and log.go_live() is None and not (tmp_path / "log" / "chain.jsonl").exists()


def test_today_and_a_future_session_are_allowed(tmp_path):
    log = fresh(tmp_path / "a")
    assert log.record_go_live(pd.Timestamp("2027-01-04"), calendar=CAL)["kind"] == "golive"
    later = fresh(tmp_path / "b")
    later.record_go_live(pd.Timestamp("2027-02-01"), calendar=CAL)
    assert later.go_live() == pd.Timestamp("2027-02-01")


def test_today_is_the_ist_date_of_the_log_clock_not_the_machine_zone(tmp_path):
    log = fresh(tmp_path, now="2027-01-04 00:30:00")                      # 00:30 IST on the 4th
    log.record_go_live(pd.Timestamp("2027-01-04"), calendar=CAL)
    other = fresh(tmp_path / "o", now="2027-01-04 23:59:00")
    with pytest.raises(fl.Refused, match="before today"):
        other.record_go_live(pd.Timestamp("2027-01-03"), calendar=CAL)


def test_a_date_that_is_not_a_session_is_refused_when_the_calendar_covers_it(tmp_path):
    log = fresh(tmp_path, now="2027-01-04 10:00:00")
    with pytest.raises(fl.Refused, match="not a session"):
        log.record_go_live(pd.Timestamp("2027-01-09"), calendar=CAL)       # a Saturday
    assert log.blocks() == []


def test_a_date_beyond_the_calendar_cannot_be_checked_and_is_allowed(tmp_path):
    log = fresh(tmp_path)
    short = pd.bdate_range("2026-12-01", "2027-01-15")
    log.record_go_live(pd.Timestamp("2027-02-15"), calendar=short)          # round 4: 60 days at most after today (2027-01-04)
    assert log.go_live() == pd.Timestamp("2027-02-15")


def test_the_cli_go_live_passes_the_calendar_and_refuses_the_past(tmp_path):
    cli = C._cli()
    clock = A.Clock("2027-01-04 10:00:00")
    base = ["--root", str(tmp_path / "log")]
    kw = dict(provider=A.FakeProvider(), clock=clock, guard=None)
    assert cli.main([*base, "go-live", "--date", "2027-01-03"], **kw) == 2
    assert cli.main([*base, "go-live", "--date", "2027-01-09"], **kw) == 2
    assert not (tmp_path / "log").exists()
    assert cli.main([*base, "go-live", "--date", "2027-01-04"], **kw) == 0
