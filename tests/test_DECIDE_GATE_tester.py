"""DECIDE-GATE, TESTER: ways to get evidence that should not exist, and kills at every write. Fakes only (the developer's world)."""
import os
import subprocess
import time
from datetime import datetime

import pytest

from test_DECIDE_GATE import AFTER, D, NEXT, Gated, IST, daily, rec, rdr, why


@pytest.fixture
def world(tmp_path, monkeypatch):
    w = Gated(tmp_path, monkeypatch)
    assert rdr.state_dir() != rdr.PROCESSED_DATA_DIR and rdr.CHECKPOINT_PATH.parent == w.state_dir          # nothing real is written
    return w


def test_a_weekly_run_cannot_turn_a_day_with_a_missing_strict_source_into_evidence(world, monkeypatch):
    world.late = {"sec_list"}
    assert world.on(D) != 0
    assert world.on(D, "--final-attempt", hour=22) != 0 and why() is not None
    real = subprocess.run          # the developer's fake needs --end for announcements; a weekly child gives none
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: real(
        [*cmd, "--end", str(D)] if "data.ingest_announcements" in cmd and "--end" not in cmd else cmd, **kw))
    assert rdr.main(["--downstream"]) == 0
    assert why() is not None


def test_a_weekly_run_keeps_a_loss_it_did_not_repair(world):
    world.late = {"fii_dii"}
    assert world.on(D, "--final-attempt", hour=22) == 0 and rec.problem(D) == (None, ["fii_dii"])
    assert rdr.main(["--downstream"]) == 0
    assert rec.problem(D) == (None, ["fii_dii"])


def test_a_resumed_weekly_run_rebuilds_what_a_killed_daily_run_touched(world):
    assert world.on(D) == 0
    world.fail_step = {"flows": 1}
    assert rdr.main(["--downstream"]) != 0
    world.fail_step = {}
    block = world.state_dir / rec.OUTPUT_DIRS["delivery"] / "AAA.parquet"

    def die(args):
        if args[1] == "scripts.build_delivery_features" or "delivery" in args[1] and "features" in args[1]:
            block.write_bytes(b"half")
            raise SystemExit(9)
    world.during.append(die)
    with pytest.raises(SystemExit):
        world.on(D)
    world.during.clear()
    assert rdr.main(["--downstream"]) == 0
    assert why() is not None or block.read_bytes() != b"half"


def test_a_kill_at_every_state_write_never_leaves_false_evidence_and_a_retry_succeeds(world, monkeypatch):
    real = rdr.atomic_write_text
    assert world.on(D) == 0
    for n in range(1, 200):
        count = []

        def write(path, text, n=n):
            count.append(1)
            if len(count) == n:
                raise KeyboardInterrupt
            return real(path, text)

        for sub in rec.OUTPUT_DIRS.values():
            (world.state_dir / sub / "AAA.parquet").write_bytes(b"the day before")
        rec.write(D, "daily")                      # evidence for the day before, to be removed by the next run
        monkeypatch.setattr(rdr, "atomic_write_text", write)
        try:
            world.on(NEXT)
        except KeyboardInterrupt:
            pass
        monkeypatch.setattr(rdr, "atomic_write_text", real)
        if len(count) < n:
            break
        if why(NEXT) is None:                      # evidence: then every block is this day's
            for sub in rec.OUTPUT_DIRS.values():
                assert str(NEXT).encode() in (world.state_dir / sub / "AAA.parquet").read_bytes(), n
        assert world.on(NEXT) == 0 and why(NEXT) is None, n
        for f in world.dirs["bhavcopy"].glob(f"{NEXT}*"):
            f.unlink()
        rec.invalidate("next round")
        rec.drop_daily_checkpoint()
        rdr.update_state(last_complete_day=str(D))
    assert n > 10


def test_a_stale_lock_and_a_stale_breaking_guard_left_by_a_crash_still_let_the_run_in(world):
    lock = daily.RefreshLock("daily")
    lock.path.parent.mkdir(parents=True, exist_ok=True)
    old = time.time() - 86400
    for p, body in ((lock.path, b'{"pid": 999999999}'), (lock.path.with_name(lock.path.name + ".breaking"), b"")):
        p.write_bytes(body)
        os.utime(p, (old, old))
    assert lock.acquire(600)
    lock.release()


def test_a_fresh_breaking_guard_stops_a_second_breaker(world):
    lock = daily.RefreshLock("daily")
    lock.path.parent.mkdir(parents=True, exist_ok=True)
    lock.path.write_bytes(b'{"pid": 999999999}')
    lock.path.with_name(lock.path.name + ".breaking").write_bytes(b"")
    assert not lock.acquire(600) and lock.path.exists()


@pytest.mark.parametrize("also", ["sec_list", "fno_ban", "bhavcopy"])
def test_a_lost_capture_does_not_carry_another_lost_source_through(world, also):
    world.late = {"fii_dii", also}
    assert world.on(D, "--final-attempt", hour=22) != 0 and why() is not None
