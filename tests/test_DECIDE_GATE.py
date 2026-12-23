"""DECIDE-GATE (owner, 2026-12-23): decide refuses unless that day's refresh AND history guard passed; a skipped trading day raises a clear
alert. Fakes only (the R26 World): temporary folders, no child process, no real data."""
import json
import os
import time
from datetime import date, datetime, timedelta

import pandas as pd
import pytest

import config
from scripts import refresh_record as rec
from scripts import run_data_refresh as rdr
from scripts import run_data_refresh_daily as daily
from scripts import run_forward_log as rfl
from test_R26_daily_refresh import IST, World
from vanta import forward_log as fl

D = date(2026, 12, 8)                                     # Tuesday; 09 and 25 December are holidays of the test list
NEXT, AFTER = date(2026, 12, 10), date(2026, 12, 11)


class Gated(World):
    """The R26 world whose downstream steps write the block files the record must cover."""

    def __init__(self, tmp, monkeypatch):
        super().__init__(tmp, monkeypatch)
        self.built = 0

    def _child(self, cmd, timeout):
        rc, lines = super()._child(cmd, timeout)
        name = self.child[-1]
        if rc == 0 and name in rec.OUTPUT_DIRS:
            self.built += 1
            folder = self.state_dir / rec.OUTPUT_DIRS[name]
            folder.mkdir(parents=True, exist_ok=True)
            if name == "circuits":          # forward amendment 6: problem() reads these two marks and the band flag
                pd.DataFrame({"date": [pd.Timestamp(self.day)], "hit_upper_circuit": [0.0], "hit_lower_circuit": [0.0],
                              "is_missing_circuit_band": [False], "built": [f"{name} {self.day} {self.built}"]}).to_parquet(folder / "AAA.parquet")
            else:
                (folder / "AAA.parquet").write_bytes(f"{name} {self.day} {self.built}".encode())
        elif rc == 0 and name in ("adjust_prices", "universe"):
            folder = self.state_dir / rec.INPUT_DIRS["adjusted" if name == "adjust_prices" else "universe"]
            folder.mkdir(exist_ok=True)
            (folder / "AAA.parquet").write_bytes(f"{name} {self.day}".encode())
        return rc, lines

    def on(self, day, *extra, hour=20):
        self.day, self.now = day, datetime(day.year, day.month, day.day, hour, 30, tzinfo=IST)
        return self.run(*extra)


@pytest.fixture
def world(tmp_path, monkeypatch):
    return Gated(tmp_path, monkeypatch)


def why(day=D, at_least=False):
    return rec.problem(day, at_least)[0]


def test_only_a_finished_refresh_of_the_day_is_evidence(world):
    assert "no finished refresh" in why()
    assert world.on(D) == 0 and why() is None
    assert set(rec.read()["files"]) == {"adjusted", "universe", "delivery", "pledging", "circuits", "fno", "flows", "breadth"}
    assert str(NEXT) in why(NEXT) and why(date(2026, 12, 7)) and why(date(2026, 12, 7), at_least=True) is None


def test_a_half_finished_chain_and_a_guard_failure_leave_no_record(world):
    for step in ("circuits", "history_guard"):
        world.fail_step = {step: 1}
        assert world.on(D) != 0 and "no finished refresh" in why()
        assert world.on(D) != 0          # still failing: nothing claims success
    world.fail_step = {}
    assert world.on(D) == 0 and why() is None


def test_a_later_failed_run_removes_the_record_and_a_holiday_run_neither_makes_nor_breaks_one(world):
    assert world.on(date(2026, 12, 9)) == 0 and "no finished refresh" in why(date(2026, 12, 9))          # holiday
    assert world.on(D) == 0 and world.on(date(2026, 12, 9)) == 0 and why() is None
    world.fail_step = {"data.ingest_fno_ban": 3}
    assert world.on(NEXT) != 0 and "no finished refresh" in why() and str(NEXT) in why()


def test_a_killed_run_leaves_no_record(world):
    assert world.on(D) == 0

    def die(args):
        raise SystemExit(9)
    world.during.append(die)
    with pytest.raises(SystemExit):
        world.on(NEXT)
    assert "no finished refresh" in why()


def test_a_block_file_changed_added_or_gone_after_the_run_is_refused_and_a_retry_really_rebuilds(world):
    assert world.on(D) == 0
    block = world.state_dir / rec.OUTPUT_DIRS["delivery"]
    good = (block / "AAA.parquet").read_bytes()
    for spoil in (lambda: (block / "AAA.parquet").write_bytes(b"half"), lambda: (block / "BBB.parquet").write_bytes(b"new"),
                  lambda: (block / "AAA.parquet").unlink()):
        spoil()
        assert "delivery" in why()
        (block / "BBB.parquet").unlink(missing_ok=True)
        (block / "AAA.parquet").write_bytes(good)
    (block / "AAA.parquet").write_bytes(b"half")
    before = len(world.child)
    assert world.on(D) == 0 and why() is None
    assert "delivery" in world.child[before:]                        # not skipped by the day's checkpoint (G2)


def test_an_empty_block_is_never_evidence(world):
    assert world.on(D) == 0
    for f in (world.state_dir / rec.OUTPUT_DIRS["fno"]).iterdir():
        f.unlink()
    record = rec.read()
    record["files"]["fno"] = {}
    rdr.atomic_write_text(world.state_dir / rec.RECORD_NAME, json.dumps(record))
    assert "fno" in why() and "no file" in why()


def test_a_complete_day_with_an_intact_record_is_not_run_again(world):
    assert world.on(D) == 0
    before = len(world.calls)
    assert world.on(D) == 0 and len(world.calls) == before


def test_a_hole_in_the_middle_is_never_appended_over_and_the_repair_succeeds(world):
    assert world.on(D) == 0
    before = len(world.child)
    assert world.on(AFTER) != 0          # 10 December was never ingested
    assert world.child[before:] == [] and str(NEXT) in world.owner_text() and world.owner_text().index("2026-12-10") < 600
    assert "no finished refresh" in why(AFTER)
    assert world.on(NEXT) == 0
    assert world.on(AFTER) == 0 and why(AFTER) is None
    (world.dirs["bhavcopy"] / f"{NEXT}.parquet").unlink()          # the hole is also seen by the gate itself
    assert str(NEXT) in why(AFTER)


def test_two_runs_at_once(world):
    assert world.on(date(2026, 12, 7)) == 0
    lock = daily.RefreshLock("weekly")
    assert lock.acquire(600)
    before = len(world.calls)
    assert world.on(D) == 0 and len(world.calls) == before          # the other refresh is working: nothing runs beside it
    lock.release()
    assert str(D) in why(D) and world.on(NEXT) != 0 and str(D) in world.owner_text()          # and a skipped day is named


def test_a_daily_run_waits_for_a_reader_and_complains_when_it_cannot_get_in(world, monkeypatch):
    lock = daily.RefreshLock("decide")
    assert lock.acquire(600)
    waits = []
    monkeypatch.setattr(daily, "_sleep", lambda s: (waits.append(s), lock.release()))
    assert world.on(D) == 0 and waits and why() is None
    lock = daily.RefreshLock("mature")
    assert lock.acquire(600)
    monkeypatch.setattr(daily, "_sleep", lambda s: None)
    monkeypatch.setattr(daily, "READER_WAIT_SECONDS", 120)
    assert world.on(NEXT) != 0 and "mature" in world.owner_text()
    lock.release()


def test_only_the_lost_fii_dii_capture_may_pass_and_the_loss_is_written_down(world):
    world.late = {"fii_dii"}
    assert world.on(D) != 0 and "no finished refresh" in why()          # first attempt on the day itself: retry later
    assert world.on(D, "--final-attempt", hour=22) == 0 and rec.problem(D) == (None, ["fii_dii"])
    world.late = {"sec_list"}
    assert world.on(NEXT, "--final-attempt", hour=22) != 0          # every other source stays strict
    world.late = {"fii_dii"}
    world.day, world.now = NEXT, datetime(2026, 12, 12, 10, 0, tzinfo=IST)
    assert world.run() == 0 and rec.problem(NEXT) == (None, ["fii_dii"])          # a later date: the capture is gone for good


def test_a_failed_weekly_run_writes_the_notice_and_a_good_one_restores_the_record(world, monkeypatch):
    assert world.on(D) == 0
    monkeypatch.setattr(rdr, "_run", lambda args: (world.during and None) or 7)
    assert rdr.main(["--downstream"]) == 7
    assert "no finished refresh" in why() and "Data refresh failed" in world.owner_text()
    monkeypatch.setattr(rdr, "_run", lambda args: 0)
    assert rdr.main(["--downstream"]) == 0 and why() is None and rec.read()["job"] == "weekly"
    assert rdr.main([]) == 0 and "no finished refresh" in why()          # raw data only: the blocks were not rebuilt


def test_a_retry_of_the_day_after_a_weekly_run_redoes_the_rebuilds(world, monkeypatch):
    world.fail_step = {"history_guard": 1}
    assert world.on(D) != 0
    monkeypatch.setattr(rdr, "_run", lambda args: 1)
    rdr.main(["--downstream"])
    world.fail_step = {}
    before = len(world.child)
    assert world.on(D) == 0 and "delivery" in world.child[before:]


def test_the_forward_log_asks_the_record_before_it_reads(world, monkeypatch):
    provider = rfl.M4Provider(world.tmp / "work")
    with pytest.raises(fl.Refused, match="no finished refresh.*nothing was written"):
        provider.require_refresh(pd.Timestamp(D))
    assert world.on(D) == 0 and provider.require_refresh(pd.Timestamp(D)) == []


@pytest.mark.parametrize("command", [["decide", "--date", "2026-12-04"], ["mature"], ["mature-calibration"], ["recheck"],
                                     ["calibrate", "--to", "2026-12-04"]])
def test_every_reading_command_is_refused_while_a_refresh_runs(world, tmp_path, command, capsys):
    lock = daily.RefreshLock("daily", str(D))
    assert lock.acquire(600)
    code = rfl.main(["--root", str(tmp_path / "log"), *command], provider=object(), guard=None)
    lock.release()
    assert code == rfl.EXIT_REFUSED and "refresh" in capsys.readouterr().err and not (tmp_path / "log").exists()


def test_the_lock_is_held_while_reading_and_released(world, tmp_path, monkeypatch):
    seen = []

    def look(log, provider):
        seen.append(json.loads((world.state_dir / rdr.LOCK_NAME).read_text(encoding="utf-8"))["job"])
        raise fl.Refused("stop here")
    monkeypatch.setattr(fl, "mature", look)
    assert rfl.main(["--root", str(tmp_path / "log"), "mature"], provider=object(), guard=None) == rfl.EXIT_REFUSED
    assert seen == ["mature"] and not (world.state_dir / rdr.LOCK_NAME).exists()


# ---------------------------------------------------------------------------------------------- TESTER's three minors
def _stale(lock, content):
    lock.path.parent.mkdir(parents=True, exist_ok=True)
    lock.path.write_bytes(content)
    old = time.time() - 3600
    os.utime(lock.path, (old, old))


def test_a_lock_with_a_text_pid_does_not_crash_the_run(world):
    lock = daily.RefreshLock("daily")
    _stale(lock, b'{"pid": "abc"}')
    assert lock.acquire(600)
    lock.release()


def test_only_one_of_two_runs_breaking_the_same_stale_lock_gets_it(world, monkeypatch):
    from pathlib import Path
    first, second = daily.RefreshLock("daily"), daily.RefreshLock("weekly")
    _stale(first, b'{"pid": 999999999}')
    real, got = Path.unlink, []

    def between(self, *a, **kw):                     # the other run tries while this one is about to remove the stale lock
        if self == second.path and not got:
            got.append(None)
            monkeypatch.setattr(Path, "unlink", real)
            got[0] = first.acquire(600)
        return real(self, *a, **kw)

    monkeypatch.setattr(Path, "unlink", between)
    assert [second.acquire(600), *got].count(True) == 1
    assert json.loads(second.path.read_text(encoding="utf-8"))["job"] in ("daily", "weekly")


def test_an_unreadable_state_file_is_kept_aside_and_named(world):
    from loguru import logger
    rdr.update_state(ann_unacted_from="2026-12-01")
    path = rdr.state_dir() / rdr.STATE_NAME
    path.write_bytes(b"\x00" * 20)
    said = []
    sink = logger.add(said.append, level="WARNING", format="{message}")
    rdr.update_state(last_complete_day="2026-12-08")
    logger.remove(sink)
    assert any("unreadable" in s for s in said)
    assert [p.read_bytes() for p in path.parent.glob(path.name + ".bad-*")] == [b"\x00" * 20]


def _real_bhavcopy(tmp_path, monkeypatch, world, *extra):
    """The real provider reads the files' rows: a copy of the world's days with one EQ row each."""
    folder = tmp_path / "real_bhavcopy"
    folder.mkdir(exist_ok=True)
    for day in [*(f.stem for f in world.dirs["bhavcopy"].glob("*.parquet")), *extra]:
        pd.DataFrame({"SERIES": ["EQ"], "DATE": [pd.Timestamp(str(day))]}).to_parquet(folder / f"{day}.parquet")
    monkeypatch.setattr(config, "BHAVCOPY_DIR", folder)


def test_a_half_rebuilt_adjusted_folder_stops_maturing_and_the_verdict(world, tmp_path, monkeypatch):
    """The newest date of ANY adjusted file passes the date guard, so only the refresh's record can tell (VERIFIER, 2026-12-23)."""
    assert world.on(D) == 0
    (world.state_dir / "adjusted" / "BBB.parquet").write_bytes(b"old")
    rec.write(D, "daily")
    rec.invalidate("the daily run for the next day started")
    (world.state_dir / "adjusted" / "AAA.parquet").write_bytes(b"rebuilt, then the run died")
    _real_bhavcopy(tmp_path, monkeypatch, world)
    provider = rfl.M4Provider(tmp_path / "work")
    log = type("Log", (), {"require_clean": lambda self: None})()
    for call in (lambda: fl.mature(log, provider), lambda: fl.mature_calibration(None, provider),
                 lambda: fl.verdict_rows(log, provider, 20)):
        with pytest.raises(fl.Refused, match="no finished refresh"):
            call()


# ------------------------------------------------------------------------------------------ the weekly decision itself
def _core():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("r24_core_for_gate", Path(__file__).with_name("test_R24-1_forward_log.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_decide_is_refused_without_evidence_writes_nothing_and_succeeds_on_retry_with_the_loss_in_the_block(tmp_path):
    A = _core()
    w = A.make_world(tmp_path)

    class Gate(A.FakeProvider):
        answer = None

        def require_refresh(self, day=None, at_least=False):
            if self.answer is None:
                raise fl.Refused(f"no finished refresh for {day.date()}")
            return self.answer

    provider = Gate()
    with pytest.raises(fl.Refused, match=f"no finished refresh for {A.T.date()}"):
        A.run_decide(w, provider)
    assert w["log"].blocks()[-1]["kind"] != "missed" and not w["log"]._of("decision")          # retryable
    provider.answer = ["fii_dii"]
    assert A.run_decide(w, provider)["meta"]["lost_sources"] == ["fii_dii"]


def test_calibrate_asks_for_the_record_of_its_last_week_before_it_writes(tmp_path):
    seen = []

    class Gate:
        def require_refresh(self, day=None, at_least=False):
            seen.append((day, at_least))
            raise fl.Refused("no finished refresh")

    cal = fl.Calibration(tmp_path / "cal")
    weeks = [pd.Timestamp("2026-12-18"), pd.Timestamp("2026-12-24")]
    with pytest.raises(fl.Refused, match="no finished refresh"):
        fl.calibrate(cal, None, Gate(), weeks, model_year=2027)
    assert seen == [(pd.Timestamp("2026-12-24"), True)] and not (tmp_path / "cal").exists()


def test_a_lock_taken_between_judging_and_breaking_is_left_alone(world, monkeypatch):
    lock = daily.RefreshLock("daily")
    _stale(lock, b'{"pid": 999999999}')
    fresh = json.dumps({"pid": os.getpid(), "job": "weekly"}).encode()
    real = os.open

    def other_run_got_there_first(path, *a, **kw):
        if str(path).endswith(".breaking"):
            lock.path.write_bytes(fresh)
        return real(path, *a, **kw)
    monkeypatch.setattr(daily.os, "open", other_run_got_there_first)
    assert not lock.acquire(600) and lock.path.read_bytes() == fresh


# ---------------------------------------------------------------------------------------------- review round (VERIFIER, TESTER, LEAD)
def test_the_rehearsal_view_alone_accepts_a_later_record_and_still_needs_one(world, tmp_path, monkeypatch):
    from scripts import rehearse_forward_log as reh
    real = rfl.M4Provider(tmp_path / "work")
    view = reh.ClockView(real, reh.at(pd.Timestamp("2026-12-04"), "20:00"))
    past = pd.Timestamp("2026-12-04")
    with pytest.raises(fl.Refused, match="no finished refresh"):
        view.require_refresh(past)
    assert world.on(D) == 0 and view.require_refresh(past) == []
    with pytest.raises(fl.Refused, match="not for 2026-12-04"):          # the real decide stays at exactly T
        real.require_refresh(past)


def test_maturing_needs_the_record_of_the_newest_session_on_disk(world, tmp_path, monkeypatch):
    provider = rfl.M4Provider(tmp_path / "work")
    assert world.on(D) == 0
    _real_bhavcopy(tmp_path, monkeypatch, world)
    assert provider.require_refresh(newest=True) == []
    _real_bhavcopy(tmp_path, monkeypatch, world, NEXT)          # a newer session on disk than the record's
    with pytest.raises(fl.Refused, match=f"not for {NEXT}"):
        provider.require_refresh(newest=True)
    assert provider.require_refresh() == []


def test_recheck_and_fit_models_need_the_record(tmp_path, capsys):
    class Gate:
        def require_refresh(self, *a, **k):
            raise fl.Refused("no finished refresh")

    log = type("Log", (), {"require_clean": lambda self: None, "_of": lambda self, *a: []})()
    with pytest.raises(fl.Refused, match="no finished refresh"):
        fl.recheck(log, Gate())

    def trainer(*a):
        raise AssertionError("fitted without evidence")
    code = rfl.main(["--root", str(tmp_path / "log"), "fit-models", "--year", "2027"], provider=Gate(), guard=None, trainer=trainer,
                    training_panel=pd.DataFrame())
    assert code == rfl.EXIT_REFUSED and "no finished refresh" in capsys.readouterr().err


def test_fii_dii_is_not_lost_while_it_can_still_be_had(world):
    world.late = {"fii_dii"}
    world.day, world.now = NEXT, datetime(2026, 12, 10, 23, 0, tzinfo=IST)
    assert world.run() != 0                                      # not the final attempt, same day
    world.now = datetime(2026, 12, 10, 23, 59, tzinfo=IST)
    assert world.run() != 0
    world.now = datetime(2026, 12, 11, 0, 5, tzinfo=IST)          # the next session's day has begun
    assert world.run() == 0 and rec.problem(NEXT) == (None, ["fii_dii"])


def test_fii_dii_of_a_friday_is_not_lost_on_saturday(world):
    world.late = {"fii_dii"}
    world.day, world.now = AFTER, datetime(2026, 12, 12, 10, 0, tzinfo=IST)          # Saturday; next session is Monday the 14th
    assert world.run() != 0


def test_a_weekly_run_that_cannot_give_evidence_names_the_source(world, monkeypatch):
    world.late = {"sec_list"}
    assert world.on(D) != 0
    monkeypatch.setattr(rdr, "_run", lambda args: 0)
    assert rdr.main(["--downstream"]) == 0 and why() is not None
    assert "weekly record" in world.owner_text() and "sec_list" in world.owner_text().split("weekly record")[1]


def test_the_interim_counts_weeks_with_a_lost_source(tmp_path):
    A = _core()
    w = A.make_world(tmp_path)

    class Gate(A.FakeProvider):
        def require_refresh(self, *a, **k):
            return ["fii_dii"]
    assert "Weeks with a lost source: 0" in fl.interim(w["log"])
    A.run_decide(w, Gate())
    assert "Weeks with a lost source: 1" in fl.interim(w["log"])


@pytest.mark.parametrize("gone", ["sec_list", "announcements"])
def test_a_weekly_run_stays_strict_after_the_next_session_has_begun(world, monkeypatch, gone):
    assert world.on(D) == 0
    for folder in (world.dirs[gone], world.provisional if gone == "announcements" else world.dirs[gone]):
        for f in folder.glob("*.parquet"):
            f.unlink()
    world.now = datetime(2026, 12, 13, 10, 0, tzinfo=IST)          # Sunday after: only FII/DII may be written off
    monkeypatch.setattr(rdr, "_run", lambda args: 0)
    assert rdr.main(["--downstream"]) == 0
    assert "no finished refresh" in why() and gone in world.owner_text()


def test_a_weekly_rerun_that_skipped_a_step_gives_no_record_and_says_what_to_run(world, monkeypatch):
    """It may have ingested late data and then skipped the rebuild that uses it (VERIFIER, 2026-12-23)."""
    assert world.on(D) == 0
    world.fail_step = {"flows": 1}
    assert rdr.main(["--downstream"]) != 0
    world.fail_step = {}
    before = len(world.child)
    assert rdr.main(["--downstream"]) == 0 and "delivery" not in world.child[before:]          # really resumed
    assert "no finished refresh" in why()
    said = world.owner_text().split("weekly record")[1]
    assert "skipped" in said and "delivery" in said and f"run_data_refresh_daily --date {D}" in said
    assert world.on(D) == 0 and why() is None


def test_a_weekly_run_with_nothing_skipped_still_gives_the_record(world):
    assert world.on(D) == 0
    assert rdr.main(["--downstream"]) == 0 and rec.read()["job"] == "weekly" and why() is None
