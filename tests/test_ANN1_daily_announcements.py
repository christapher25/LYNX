"""ANN-1: the daily run never stores an unfinished announcements day as final. No network, no real data (the R26 fake world)."""
import sys
from datetime import date, datetime, timedelta, timezone

import pandas as pd
import pytest

import config
from data import ingest_announcements as ia
from data import ist_clock
from scripts import run_data_refresh as rdr
from scripts import run_data_refresh_daily as daily
from tests.test_ingest_announcements import MASTER, raw
from tests.test_R26_daily_refresh import IST, world  # noqa: F401 - the fixture

D = date(2026, 12, 8)                   # Tuesday; the 9th is a holiday of the fake calendar
NEXT = date(2026, 12, 10)


def ann_calls(world):
    out = []
    for c in world.calls:
        if c[1] == "data.ingest_announcements":
            start, end = date.fromisoformat(c[c.index("--start") + 1]), date.fromisoformat(c[c.index("--end") + 1])
            out.append((start, end, "--provisional" in c))
    return out


def chunk(world, a, b, rows=()):
    frame = pd.DataFrame(list(rows), columns=["PUBLISHED_DATE", "CATEGORY", "TICKER"])
    frame["PUBLISHED_DATE"] = pd.to_datetime(frame["PUBLISHED_DATE"])
    frame.to_parquet(world.dirs["announcements"] / f"announcements_{a}_{b}.parquet")


def run_day(world, day, now=None):
    world.day = day
    world.now = now or datetime(day.year, day.month, day.day, 20, 30, tzinfo=IST)
    world.calls.clear()
    return daily.main(["--date", str(day)])


def ca_calls(world):
    return [c for c in world.calls if c[1] == "data.ingest_corporate_actions"]


def test_the_evening_run_requests_no_final_day_later_than_yesterday(world):
    assert run_day(world, D) == 0
    assert ann_calls(world) == [(D - timedelta(days=1), D - timedelta(days=1), False), (D, D, True)]
    assert not any(p.name.endswith(f"_{D}.parquet") for p in world.dirs["announcements"].glob("*.parquet"))
    assert (world.provisional / f"announcements_{D}_{D}.parquet").exists()


def test_a_hole_of_several_days_is_filled(world):
    chunk(world, D - timedelta(days=9), D - timedelta(days=6))
    assert run_day(world, D) == 0
    assert ann_calls(world)[0] == (D - timedelta(days=5), D - timedelta(days=1), False)


def test_nothing_new_to_fetch_is_a_success(world):
    chunk(world, D - timedelta(days=3), D - timedelta(days=1))
    assert run_day(world, D) == 0
    assert ann_calls(world) == [(D, D, True)]


@pytest.mark.parametrize("now, end, provisional", [
    (datetime(2026, 12, 8, 23, 59, tzinfo=IST), D - timedelta(days=1), True),
    (datetime(2026, 12, 9, 0, 1, tzinfo=IST), D, False),
])
def test_the_day_turns_over_at_ist_midnight(world, now, end, provisional):
    assert run_day(world, D, now) == 0
    calls = ann_calls(world)
    assert calls[0] == (end, end, False) and [c for c in calls if c[2]] == ([(D, D, True)] if provisional else [])


def test_a_bonus_announced_late_is_acted_on_by_the_next_run(world):
    world.add_ca("LATE")
    assert run_day(world, D) == 0
    assert ca_calls(world) == []                                                     # not published yet at 20:30
    world.ann([(f"{D} 22:00", "Bonus", "LATE")])
    assert run_day(world, NEXT) == 0
    assert [c[c.index("--symbols") + 1:] for c in ca_calls(world)] == [["LATE"]]


def test_an_announcement_seen_in_the_evening_is_acted_on_the_same_evening(world):
    world.add_ca("SOON")
    world.ann([(f"{D} 15:00", "Bonus", "SOON")])
    assert run_day(world, D) == 0
    assert [c[c.index("--symbols") + 1:] for c in ca_calls(world)] == [["SOON"]]


def test_a_failed_corporate_actions_step_keeps_the_announcements_for_the_next_run(world):
    world.add_ca("LATE")
    chunk(world, D - timedelta(days=4), D - timedelta(days=4))
    world.ann([(f"{D - timedelta(days=1)} 22:00", "Bonus", "LATE")])
    world.fail_step["data.ingest_corporate_actions"] = 1
    assert run_day(world, D) == 1
    world.fail_step.clear()
    world.ann([])
    assert run_day(world, NEXT) == 0
    assert [c[c.index("--symbols") + 1:] for c in ca_calls(world)] == [["LATE"]]
    assert rdr.read_state().get("ann_unacted_from") is None


def test_an_unpublished_final_day_fails_the_run(world):
    world.late.add("announcements")
    assert run_day(world, D) == 1
    assert "failed step: announcements" in world.owner.read_text(encoding="utf-8")


def test_a_stale_provisional_file_does_not_hide_a_failed_fetch(world):
    chunk(world, D - timedelta(days=1), D - timedelta(days=1))
    pd.DataFrame(columns=["PUBLISHED_DATE", "CATEGORY", "TICKER"]).to_parquet(world.provisional / f"announcements_{D}_{D}.parquet")
    world.late.add("announcements")
    assert run_day(world, D) == 1


def test_the_weekly_run_and_the_checks_ignore_the_provisional_folder(world):
    assert run_day(world, D) == 0
    step = next(s for s in rdr.STEPS if s.name == "announcements")
    assert rdr.effective_start(step, D - timedelta(days=30), D + timedelta(days=1))[1] == D - timedelta(days=1)
    assert not daily._has_file(step, D)
    assert config.ANNOUNCEMENTS_PROVISIONAL_DIR.parent == config.ANNOUNCEMENTS_DIR.parent
    assert config.ANNOUNCEMENTS_PROVISIONAL_DIR.name.startswith("_")


# ---------------------------------------------------------------- the ingester
def at_utc(monkeypatch, *parts):
    monkeypatch.setattr(ist_clock, "_utcnow", lambda: datetime(*parts, tzinfo=timezone.utc))


def ingest(tmp_path, a, b, rows=1, **kw):
    def fetch(s, e):
        return [raw(an_dt=f"{s:%d-%b-%Y} 10:00:0{i}", diss=f"{s:%d-%b-%Y} 10:00:09", seq_id=str(i)) for i in range(rows)], 10
    return ia.run(a, b, out_dir=tmp_path / "out", manifest_path=tmp_path / "m.jsonl", master=MASTER, fetch_fn=fetch, delay=0, **kw)


@pytest.mark.parametrize("utc, allowed", [((2031, 3, 10, 18, 29), False), ((2031, 3, 10, 18, 31), True)])
def test_the_ingester_refuses_a_day_that_is_not_over_in_ist(tmp_path, monkeypatch, utc, allowed):
    at_utc(monkeypatch, *utc)                                       # 23:59 and 00:01 IST around 2031-03-10
    day = date(2031, 3, 10)
    if allowed:
        assert ingest(tmp_path, day, day)["ok"] == 1
    else:
        with pytest.raises(ValueError, match="not over"):
            ingest(tmp_path, day, day)
        assert not list(tmp_path.glob("out/*.parquet"))


def test_the_provisional_mode_fetches_today_and_overwrites(tmp_path, monkeypatch):
    at_utc(monkeypatch, 2031, 3, 10, 15, 0)
    day = date(2031, 3, 10)
    assert ingest(tmp_path, day, day, rows=1, provisional=True)["ok"] == 1
    assert ingest(tmp_path, day, day, rows=2, provisional=True)["ok"] == 1
    assert len(pd.read_parquet(tmp_path / "out" / f"announcements_{day}_{day}.parquet")) == 2


@pytest.mark.parametrize("flag", [False, True])
def test_the_cli_sends_the_provisional_fetch_to_its_own_folder_and_manifest(tmp_path, monkeypatch, flag):
    seen = {}
    monkeypatch.setattr(ia, "run", lambda start, end, **kw: seen.update(kw, start=start, end=end))
    monkeypatch.setattr(ia, "build_symbol_master", lambda d: None)
    monkeypatch.setattr(ia, "LOG_DIR", tmp_path / "logs")
    at_utc(monkeypatch, 2031, 3, 10, 15, 0)
    monkeypatch.setattr(sys, "argv", ["x", "--days", "1"] + (["--provisional"] if flag else []))
    ia.main()
    today = date(2031, 3, 10)
    assert seen["end"] == (today if flag else today - timedelta(days=1))
    assert seen["out_dir"] == (config.ANNOUNCEMENTS_PROVISIONAL_DIR if flag else config.ANNOUNCEMENTS_DIR)
    assert seen.get("provisional", False) is flag
    assert (seen["manifest_path"].parent == config.ANNOUNCEMENTS_PROVISIONAL_DIR) is flag


def test_a_missing_final_chunk_fails_a_rerun_of_a_past_day(world):
    """No provisional fetch here (D is over), so only the coverage check can catch it."""
    world.late.add("announcements")
    assert run_day(world, D, datetime(2026, 12, 9, 0, 1, tzinfo=IST)) == 1
    assert "failed step: announcements" in world.owner.read_text(encoding="utf-8")
