"""ANN-1 TESTER: crash and rerun paths of the daily announcements step, on the R26 fake world. No network, no real data."""
import sys
from datetime import date, datetime, timedelta

import pytest

from data import ingest_announcements as ia
from scripts import run_data_refresh as rdr
from tests.test_ANN1_daily_announcements import D, NEXT, ann_calls, ca_calls, chunk, run_day
from tests.test_R26_daily_refresh import IST, world  # noqa: F401 - the fixture

Y = D - timedelta(days=1)


def symbols(world):
    return [c[c.index("--symbols") + 1:] for c in ca_calls(world)]


def at_2230(day):
    return datetime(day.year, day.month, day.day, 22, 30, tzinfo=IST)


class Killed(BaseException):
    """A process kill: no `except Exception` handler sees it."""


def test_a_kill_between_the_final_fetch_and_corporate_actions_loses_nothing(world):
    world.add_ca("OLD")
    world.ann([(f"{Y} 22:00", "Bonus", "OLD")])

    def kill(args):
        if args[1:2] == ["data.ingest_announcements"] and "--provisional" in args:
            raise Killed
    world.during.append(kill)
    with pytest.raises(Killed):
        run_day(world, D)
    assert (world.dirs["announcements"] / f"announcements_{Y}_{Y}.parquet").exists()
    assert rdr.read_state()["ann_unacted_from"] == str(Y)
    world.during.clear()
    assert run_day(world, D, at_2230(D)) == 0
    assert ann_calls(world) == [(D, D, True)]                       # the final chunk is on disk and is not fetched again
    assert symbols(world) == [["OLD"]] and rdr.read_state().get("ann_unacted_from") is None


@pytest.mark.parametrize("failing", ["data.ingest_announcements", "data.ingest_corporate_actions"])
def test_a_2230_rerun_after_a_failed_2030_run_and_the_next_day_act_on_every_announcement(world, failing):
    world.add_ca("OLD", "LATE")
    world.ann([(f"{Y} 22:00", "Bonus", "OLD")])
    world.fail_step[failing] = 1
    assert run_day(world, D) == 1
    world.fail_step.clear()
    world.ann([(f"{Y} 22:00", "Bonus", "OLD"), (f"{D} 21:00", "Bonus", "LATE")])
    assert run_day(world, D, at_2230(D)) == 0
    first = sorted(s for call in symbols(world) for s in call)
    assert "OLD" in first
    assert run_day(world, NEXT) == 0
    assert "LATE" in first + [s for call in symbols(world) for s in call]


def test_a_rerun_after_midnight_for_the_previous_day_fetches_it_as_final_and_acts_on_the_late_one(world):
    world.add_ca("LATE")
    chunk(world, D - timedelta(days=2), D - timedelta(days=2))         # an earlier chunk, as on the real disk
    world.fail_step["data.ingest_announcements"] = 1
    assert run_day(world, D) == 1
    world.fail_step.clear()
    world.ann([(f"{D} 22:00", "Bonus", "LATE")])
    assert run_day(world, D, datetime(2026, 12, 9, 0, 30, tzinfo=IST)) == 0
    assert ann_calls(world) == [(Y, D, False)]
    assert symbols(world) == [["LATE"]]


def test_a_holiday_between_two_runs_keeps_the_late_announcement_and_the_one_made_on_the_holiday(world):
    world.add_ca("LATE", "HOLIDAY")
    assert run_day(world, D) == 0
    world.ann([(f"{D} 22:00", "Bonus", "LATE"), ("2026-12-09 11:00", "Bonus", "HOLIDAY")])
    assert run_day(world, date(2026, 12, 9)) == 0 and world.calls == []
    assert run_day(world, NEXT) == 0
    assert [sorted(c) for c in symbols(world)] == [["HOLIDAY", "LATE"]]


@pytest.mark.xfail(strict=True, reason="ANN-1 TESTER F1: --provisional with --out-dir can write an unfinished day into the normal folder")
def test_a_provisional_fetch_cannot_be_pointed_at_the_final_folder(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(ia, "ANNOUNCEMENTS_DIR", tmp_path / "final")
    monkeypatch.setattr(ia, "run", lambda *a, **k: seen.append(k))
    monkeypatch.setattr(ia, "build_symbol_master", lambda d: None)
    monkeypatch.setattr(ia, "LOG_DIR", tmp_path / "logs")
    monkeypatch.setattr(sys, "argv", ["x", "--days", "1", "--provisional", "--out-dir", str(tmp_path / "final")])
    try:
        ia.main()
    except SystemExit:
        pass
    assert not seen


def test_a_newer_fetch_never_moves_the_unacted_mark_forward(world):
    world.add_ca("LATE")
    chunk(world, D - timedelta(days=2), D - timedelta(days=2))
    world.ann([(f"{Y} 22:00", "Bonus", "LATE")])
    world.fail_step["data.ingest_corporate_actions"] = 1
    assert run_day(world, D) == 1
    world.ann([])                                                       # the next run's own fetch names nothing
    assert run_day(world, NEXT) == 1                                    # still failing, and its start is later than the mark
    assert rdr.read_state()["ann_unacted_from"] == str(Y)
    world.fail_step.clear()
    assert run_day(world, NEXT, at_2230(NEXT)) == 0
    assert symbols(world) == [["LATE"]]
