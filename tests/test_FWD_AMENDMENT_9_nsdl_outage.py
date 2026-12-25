"""Forward amendment 9 (owner, 2026-12-25): NSDL not available. The refresh may finish without NSDL from the day's final attempt on and records it
as lost; the weekly decision then goes ahead without the three FII inputs and says why; a calibration week never does. With it, the fetch of the
month before (the last figure of a month is published after that month's own last run). Fakes and temporary folders only."""
import json
from datetime import date, datetime

import numpy as np
import pandas as pd
import pytest

from scripts import refresh_record as rec
from scripts import run_data_refresh as rdr
from scripts import run_data_refresh_daily as daily
from scripts import run_forward_log as rfl
from test_DECIDE_GATE import D, NEXT, Gated, _core, why
from test_FWD_AMENDMENT_8_fii_gap import FII, SESS, T20, real  # noqa: F401 (fixture)
from test_R26_daily_refresh import IST
from vanta import forward_log as fl

NSDL = "nsdl_fpi"
MODULE = "data.ingest_nsdl_fpi"
A = _core()


@pytest.fixture
def world(tmp_path, monkeypatch):
    return Gated(tmp_path, monkeypatch)


def nsdl_down(world, how, month="2026-12-01"):
    """NSDL does not answer: the ingester exits non-zero, or exits 0 and records the month as failed (what it does today)."""
    if how == "exit":
        world.fail_step = {MODULE: 1}
        return

    write = world._write_step

    def record_failed(step, args):
        write(step, args)
        if step.name == NSDL:
            with open(world.manifests / f"{NSDL}.jsonl", "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"trade_date": month, "status": "failed", "error": "404"}) + "\n")
    world._write_step = record_failed


# ------------------------------------------------------------------------------------------------ the daily refresh
@pytest.mark.parametrize("how", ["exit", "manifest"])
def test_nsdl_is_lost_only_from_the_final_attempt_on(world, how):
    nsdl_down(world, how)
    assert world.on(D) != 0 and "no finished refresh" in why()                                 # first attempt: fails, is retried
    assert world.on(D, "--final-attempt", hour=22) == 0
    assert rec.problem(D) == (None, [NSDL]) and rec.read()["nsdl_final"] is True
    assert "flows" in world.child and world.child[-1] == "history_guard"                       # the whole chain still ran


def test_nsdl_is_lost_once_the_next_sessions_day_has_begun(world):
    nsdl_down(world, "exit")
    world.day, world.now = D, datetime(2026, 12, 10, 0, 30, tzinfo=IST)
    assert world.run() == 0 and rec.problem(D) == (None, [NSDL])


def test_every_other_source_stays_strict_on_the_final_attempt(world):
    for name in (s.name for s in rdr.STEPS if s.name not in ("fii_dii", NSDL)):
        world.fail_step = {next(s.module for s in rdr.STEPS if s.name == name): 1}
        assert world.on(D, "--final-attempt", hour=22) != 0 and "no finished refresh" in why(), name


def test_the_record_says_whether_nsdl_was_asked_on_the_final_attempt(world):
    assert world.on(D) == 0 and rec.read()["nsdl_final"] is False and rec.read()["lost"] == []
    assert world.on(NEXT, "--final-attempt", hour=22) == 0 and rec.read()["nsdl_final"] is True


def test_the_final_attempt_of_a_finished_day_asks_again_only_for_a_late_unlisted_figure(world, monkeypatch):
    """NSDL answered at 20:30 without the figure of the session before: the retry of 22:30 fetches again instead of ending at once."""
    late, listed = date(2026, 12, 7), set()
    monkeypatch.setattr(rec, "day_without_figure", lambda T, sessions, folder: late)
    monkeypatch.setattr(rec, "no_figure_days", lambda: listed)
    asked = lambda: sum(c[1] == MODULE for c in world.calls)          # noqa: E731
    assert world.on(D) == 0 and asked() == 1
    assert world.on(D) == 0 and asked() == 1                          # not the final attempt: done is done
    listed.add(str(late))
    assert world.on(D, "--final-attempt", hour=22) == 0 and asked() == 1          # proven to have none
    listed.clear()
    before = len(world.child)
    assert world.on(D, "--final-attempt", hour=22) == 0 and asked() == 2 and world.child[before:] == []          # nothing new: nothing is rebuilt
    assert why() is None and rec.read()["nsdl_final"] is True
    assert world.on(D, "--final-attempt", hour=22) == 0 and asked() == 2          # asked once on the final attempt: no loop


@pytest.fixture
def late(world, monkeypatch):
    """D is finished; the figure of the session before is on disk only once the NSDL file reads b"new"."""
    f = lambda: world.dirs[NSDL] / f"{D:%Y-%m}.parquet"          # noqa: E731
    monkeypatch.setattr(rec, "day_without_figure", lambda *a: None if f().exists() and f().read_bytes() == b"new" else date(2026, 12, 7))
    monkeypatch.setattr(rec, "no_figure_days", lambda: set())
    write = world._write_step
    world.arrives = False

    def step(s, args):
        write(s, args)
        if s.name == NSDL and world.arrives:
            f().write_bytes(b"new")
    world._write_step = step
    assert world.on(D) == 0
    world.calls.clear(), world.child.clear()
    return world


def test_a_late_figure_that_arrives_rebuilds_the_flows_block_and_nothing_else(late):
    late.arrives, late.fail_step = True, {"data.ingest_sec_list": 1}          # no other source is asked, so it cannot spoil the day
    assert late.on(D, "--final-attempt", hour=22) == 0
    assert [c[1] for c in late.calls] == [MODULE] and late.child == ["flows", "history_guard"]
    assert rec.problem(D) == (None, []) and rec.read()["nsdl_final"] is True
    assert late.on(D, "--final-attempt", hour=22) == 0 and len(late.calls) == 1


def test_a_stop_between_the_fetch_and_the_rebuild_is_found_on_the_next_start(late, monkeypatch):
    late.arrives = True
    run = daily._run_daily
    monkeypatch.setattr(daily, "_run_daily", lambda *a: (_ for _ in ()).throw(KeyboardInterrupt()))
    assert late.on(D, "--final-attempt", hour=22) == 130 and why() is None and late.child == []          # figure on disk, flows still old
    monkeypatch.setattr(daily, "_run_daily", run)
    assert late.on(D) == 0 and late.child == ["flows", "history_guard"] and why() is None
    asked = len(late.calls)
    assert late.on(D) == 0 and len(late.calls) == asked


def test_a_failed_rebuild_after_a_late_figure_is_taken_up_by_the_retry(late):
    late.arrives, late.fail_step = True, {"flows": 1}
    assert late.on(D, "--final-attempt", hour=22) != 0 and why() is not None          # the flows block may be half written
    late.fail_step = {}
    assert late.on(D, "--final-attempt", hour=23) == 0 and rec.problem(D) == (None, [])
    assert "delivery" not in late.child


def test_an_outage_on_the_second_ask_is_recorded_and_the_other_loss_kept(world, monkeypatch):
    monkeypatch.setattr(rec, "day_without_figure", lambda *a: date(2026, 12, 7))
    monkeypatch.setattr(rec, "no_figure_days", lambda: set())
    assert world.on(D) == 0
    rec.write(D, "daily", ["fii_dii"])
    nsdl_down(world, "exit")
    assert world.on(D, "--final-attempt", hour=22) == 0
    assert rec.problem(D) == (None, ["fii_dii", NSDL]) and rdr.read_state()["lost_sources"][str(D)] == ["fii_dii", NSDL]


def test_a_day_whose_figure_is_on_disk_is_not_run_again(world, monkeypatch):
    monkeypatch.setattr(rec, "day_without_figure", lambda *a: None)
    assert world.on(D) == 0 and world.on(D, "--final-attempt", hour=22) == 0
    assert sum(c[1] == MODULE for c in world.calls) == 1


# ------------------------------------------------------------------------------------------------ the month before
@pytest.mark.parametrize("day, start", [(date(2027, 1, 1), "2026-12-01"), (date(2026, 10, 1), "2026-09-01"), (date(2026, 3, 31), "2026-02-01")])
def test_the_daily_run_also_fetches_the_month_before(day, start):
    step = next(s for s in rdr.STEPS if s.name == NSDL)
    assert daily._ingest_args(step, day) == ["--start", start, "--refresh-months", "1", "--refetch-start-month"]


def test_the_month_before_failing_counts_as_lost_never_as_done(world):
    nsdl_down(world, "manifest", month="2026-11-01")          # December's page answered, November's did not
    assert world.on(D) != 0
    assert world.on(D, "--final-attempt", hour=22) == 0 and rec.problem(D) == (None, [NSDL])


# ------------------------------------------------------------------------------------------------ the weekly refresh
@pytest.mark.parametrize("how", ["exit", "manifest"])
def test_a_full_weekly_run_goes_on_without_nsdl_after_the_final_attempt_time(world, how):
    assert world.on(D) == 0
    nsdl_down(world, how)
    world.now = datetime(2026, 12, 8, 22, 0, tzinfo=IST)          # before the day's final attempt
    assert rdr.main(["--downstream"]) != 0 and "no finished refresh" in why()
    world.now = datetime(2026, 12, 9, 10, 0, tzinfo=IST)          # the holiday after D; the next session's day has not begun
    assert rdr.main(["--downstream"]) == 0
    assert rec.problem(D) == (None, [NSDL]) and rec.read()["job"] == "weekly" and rec.read()["nsdl_final"] is True


def test_a_weekly_run_without_the_downstream_chain_or_with_only_still_fails(world):
    assert world.on(D) == 0
    nsdl_down(world, "exit")
    world.now = datetime(2026, 12, 9, 10, 0, tzinfo=IST)
    assert rdr.main([]) != 0 and rdr.main(["--only", NSDL]) != 0


def test_a_weekly_run_stays_strict_for_another_source(world):
    assert world.on(D) == 0
    world.fail_step = {"data.ingest_sec_list": 1}
    world.now = datetime(2026, 12, 13, 10, 0, tzinfo=IST)
    assert rdr.main(["--downstream"]) != 0 and "no finished refresh" in why()


# ------------------------------------------------------------------------------------------------ the real provider
@pytest.fixture
def record(monkeypatch):
    r = {}
    monkeypatch.setattr(rec, "read", lambda: r)
    monkeypatch.setattr(rec, "no_figure_days", lambda: set())
    return r


def test_the_reason_is_not_available_or_not_yet_published_never_no_figure(real, record):
    names, why_ = real.nsdl_outage(T20, [NSDL])
    assert names == FII and "NSDL not available" in why_ and "2026-02-19" in why_
    record["nsdl_final"] = True
    names, why_ = real.nsdl_outage(T20, [])
    assert names == FII and "not yet published" in why_ and "no figure" not in why_


def test_a_late_figure_is_not_accepted_before_nsdl_was_asked_on_a_final_attempt(real, record):
    assert real.nsdl_outage(T20, []) == ((), "") and real.nsdl_outage(T20, ["fii_dii"]) == ((), "")


def test_nothing_is_allowed_when_the_figure_is_on_disk(real, record):
    record["nsdl_final"] = True
    real.figures("2026-02-18", "2026-02-19")
    assert real.nsdl_outage(T20, [NSDL]) == ((), "")


# ------------------------------------------------------------------------------------------------ decide, calibrate, fit
class Outage(A.FakeProvider):
    """`f2` stands for the FII inputs: empty on every date. NSDL is down; no day is listed."""

    def require_refresh(self, day=None, at_least=False, **kw):
        return [NSDL]

    def features(self, T, h, may_be_empty=()):
        return super().features(T, h).assign(f2=np.nan)

    def may_be_empty(self, T):
        return ()

    def nsdl_outage(self, T, lost):
        assert lost == [NSDL]
        return ("f2",), "NSDL not available (figure of 2027-01-07)"


@pytest.fixture
def nan_model(monkeypatch):
    monkeypatch.setattr(A.LinearModel, "predict", lambda self, X: np.nansum(np.asarray(X, float)[:, :len(self.w)] * self.w, axis=1))


def test_the_decision_goes_ahead_and_the_block_says_why(tmp_path, nan_model):
    w = A.make_world(tmp_path)
    meta = A.run_decide(w, Outage())["meta"]
    assert meta["lost_sources"] == [NSDL] and "NSDL not available" in meta["nsdl_gap"]
    text = fl.interim(w["log"])
    assert "Weeks without the NSDL figure: 1" in text and "NSDL not available" in text and "Weeks with a lost source: 1" in text


def test_an_outage_never_opens_a_calibration_week(tmp_path, nan_model):
    store = fl.ModelStore(tmp_path / "models", cols=A.COLS, loader=A.load_linear)
    store.fit(2027, lambda h, r, s, d: d.write_text(json.dumps({"w": [(s + 1) * 0.1, 0.05]}), encoding="utf-8"), A.good_panel())
    cal = fl.Calibration(tmp_path / "forward_log" / "calibration", clock=A.Clock("2027-01-03 12:00:00"))
    with pytest.raises(fl.Refused, match="f2"):
        fl.calibrate(cal, store, Outage(), [pd.Timestamp("2026-12-24")], model_year=2027)
    assert not cal.scores_path.exists()


def test_the_calibration_runs_with_nsdl_lost_when_every_figure_is_there(tmp_path):
    class Lost(A.FakeProvider):
        def require_refresh(self, *a, **k):
            return [NSDL]
    store = fl.ModelStore(tmp_path / "models", cols=A.COLS, loader=A.load_linear)
    store.fit(2027, lambda h, r, s, d: d.write_text(json.dumps({"w": [(s + 1) * 0.1, 0.05]}), encoding="utf-8"), A.good_panel())
    cal = fl.Calibration(tmp_path / "forward_log" / "calibration", clock=A.Clock("2027-01-03 12:00:00"))
    fl.calibrate(cal, store, Lost(), [pd.Timestamp("2026-12-24")], model_year=2027)
    assert cal.scores_path.exists()


def test_the_fit_needs_nsdl_files_that_reach_its_panel(monkeypatch):
    monkeypatch.setattr(rdr, "nsdl_newest_day", lambda: date(2025, 12, 30))
    rfl.assert_nsdl_reaches([], "2025-12-31")
    rfl.assert_nsdl_reaches([NSDL], "2025-12-30")
    with pytest.raises(fl.Refused, match="NSDL is recorded as a lost source"):
        rfl.assert_nsdl_reaches([NSDL], "2025-12-31")
    monkeypatch.setattr(rdr, "nsdl_newest_day", lambda: None)
    with pytest.raises(fl.Refused):
        rfl.assert_nsdl_reaches([NSDL], "2025-12-31")
