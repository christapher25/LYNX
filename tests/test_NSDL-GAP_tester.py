"""TESTER, fix/nsdl-gap: the second run of a finished day, checkpoint resume, boundaries. Fakes and temporary folders only (TEST DATA)."""
from datetime import date, datetime

import pandas as pd
import pytest

from scripts import refresh_record as rec
from scripts import run_data_refresh_daily as daily
from test_DECIDE_GATE import D, Gated, why
from test_FWD_AMENDMENT_8_fii_gap import FII, real  # noqa: F401 (fixture)
from test_R26_daily_refresh import IST

NSDL = "nsdl_fpi"
MODULE = "data.ingest_nsdl_fpi"


@pytest.fixture
def world(tmp_path, monkeypatch):
    w = Gated(tmp_path, monkeypatch)
    monkeypatch.setattr(rec, "day_without_figure", lambda *a: date(2026, 12, 7))          # NSDL has not published 7 December
    monkeypatch.setattr(rec, "no_figure_days", lambda: set())
    return w


def asked(w):
    return sum(c[1] == MODULE for c in w.calls)


# ------------------------------------------------------------------------------- the second run of a finished day must not lose it
@pytest.mark.parametrize("broken", ["data.ingest_sec_list", "flows"])
def test_a_failed_second_run_leaves_the_finished_day_usable(world, broken):
    assert world.on(D) == 0 and why() is None
    world.fail_step = {broken: 1}
    world.on(D, "--final-attempt", hour=22)
    assert why() is None


# ------------------------------------------------------------------------------- the command the warning names
def test_the_named_command_asks_nsdl_again_after_a_holiday_run(world):
    """T = 8 December; 9 December is a holiday whose daily run does nothing but moves last_complete_day."""
    assert world.on(D) == 0 and world.on(date(2026, 12, 9)) == 0
    world.day, world.now = D, datetime(2026, 12, 9, 21, 0, tzinfo=IST)
    assert world.run("--final-attempt") == 0
    assert asked(world) == 2 and rec.read()["nsdl_final"] is True


def test_that_command_keeps_a_recorded_loss_after_a_holiday_run(world):
    world.late = {"fii_dii"}
    assert world.on(D, "--final-attempt", hour=22) == 0 and rec.problem(D) == (None, ["fii_dii"])
    assert world.on(date(2026, 12, 9)) == 0
    world.day, world.now = D, datetime(2026, 12, 9, 21, 0, tzinfo=IST)
    assert world.run("--final-attempt") == 0 and rec.problem(D) == (None, ["fii_dii"])


# ------------------------------------------------------------------------------- checkpoint resume
def test_a_final_attempt_that_resumes_still_asks_nsdl(world):
    """20:30: NSDL answers without the figure, a later step fails. 22:30 resumes from the checkpoint."""
    world.fail_step = {"flows": 1}
    assert world.on(D) != 0
    world.fail_step = {}
    assert world.on(D, "--final-attempt", hour=22) == 0
    assert asked(world) == 2 and rec.read()["nsdl_final"] is True


def test_a_loss_is_asked_again_when_the_final_run_is_retried(world):
    world.fail_step = {MODULE: 1, "flows": 1}
    assert world.on(D, "--final-attempt", hour=22) != 0
    world.fail_step = {MODULE: 1}
    assert world.on(D, "--final-attempt", hour=23) == 0
    assert rec.problem(D) == (None, [NSDL]) and rec.read()["nsdl_final"] is True and asked(world) == 2


def test_nsdl_back_on_the_second_run_clears_nothing_it_should_keep(world):
    world.late = {"fii_dii"}
    assert world.on(D, "--final-attempt", hour=22) == 0
    world.fail_step = {MODULE: 1}
    world.now = datetime(2026, 12, 8, 23, 0, tzinfo=IST)
    assert world.run("--final-attempt") == 0 and rec.problem(D) == (None, ["fii_dii"])          # nsdl_final: no second run


# ------------------------------------------------------------------------------- locks
def test_a_reader_holding_the_lock_leaves_the_finished_day(world, monkeypatch):
    assert world.on(D) == 0
    lock = daily.RefreshLock("decide")
    assert lock.acquire(600)
    monkeypatch.setattr(daily, "_sleep", lambda s: None)
    monkeypatch.setattr(daily, "READER_WAIT_SECONDS", 60)
    assert world.on(D, "--final-attempt", hour=22) == 0 and why() is None and asked(world) == 1
    lock.release()


# ------------------------------------------------------------------------------- the figure on disk
def _figures(folder, month, rows):
    pd.DataFrame({"DATE": pd.to_datetime([d for d, _ in rows]), "ASSET": "Equity", "ROUTE": "Sub-total",
                  "NET_CR": [v for _, v in rows]}).to_parquet(folder / f"{month}.parquet")


@pytest.mark.parametrize("T, before", [("2027-01-04", "2027-01-01"), ("2027-01-01", "2026-12-31"), ("2026-12-01", "2026-11-30")])
def test_month_and_year_boundaries(tmp_path, T, before):
    sessions = pd.DatetimeIndex(["2026-11-30", "2026-12-01", "2026-12-31", "2027-01-01", "2027-01-04"])
    _figures(tmp_path, "2026-10", [("2026-10-30", 1.0)])
    assert rec.day_without_figure(T, sessions, tmp_path) == pd.Timestamp(before).date()
    _figures(tmp_path, before[:7], [(before, 0.0)])                      # a figure of zero is a figure
    assert rec.day_without_figure(T, sessions, tmp_path) is None


def test_an_empty_value_is_no_figure_and_a_weekend_report_is_one(tmp_path):
    sessions = pd.DatetimeIndex(["2027-01-01", "2027-01-04"])
    _figures(tmp_path, "2027-01", [("2027-01-01", float("nan"))])
    assert rec.day_without_figure("2027-01-04", sessions, tmp_path) == date(2027, 1, 1)
    _figures(tmp_path, "2027-01", [("2027-01-01", float("nan")), ("2027-01-02", 5.0)])
    assert rec.day_without_figure("2027-01-04", sessions, tmp_path) is None
