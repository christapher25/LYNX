"""R27-P2 round 3/4 TESTER: the throughput watchdog's boundaries and rolling window, pause/resume equality mid-epoch, a last batch of one window, the script's
exit codes. CPU, tiny synthetic corpus, injected clock; no GPU, no data, no .env. Collects without torch and skips by name."""
from __future__ import annotations

import importlib

import numpy as np
import pytest

D = importlib.import_module("tests.invariants.test_prism_train")
train, torch, windows = D.train, D.torch, D.windows
pytestmark = pytest.mark.skipif(torch is None, reason="torch is not installed (CI installs requirements/base.txt only)")


def _timed_fn(monkeypatch, clock, dt_of_call):
    real = train.make_batch
    n = {"i": 0}

    def mb(s, i, rows, rng):
        clock.t += dt_of_call(n["i"])
        n["i"] += 1
        return real(s, i, rows, rng)
    monkeypatch.setattr(train, "make_batch", mb)


def _wps(dt, batch=2):
    return batch / dt


def test_a_throughput_exactly_at_the_floor_is_not_paused_and_just_above_it_is(tmp_path, monkeypatch):
    for floor, paused in ((_wps(60.0) - 1e-6, False), (_wps(60.0) + 1e-6, True)):
        clock = D._Clock()
        _timed_fn(monkeypatch, clock, lambda i: 60.0)
        r = D._run(tmp_path, clock, train.Monitor(clock=clock, min_windows_per_s=floor), name=f"f{paused}")
        assert r.paused is paused, (floor, paused)


def test_the_watchdog_judges_the_last_hour_not_the_whole_run(tmp_path, monkeypatch):
    """100 fast steps then slow ones: the whole-run mean stays above the floor, the last hour does not. A whole-run mean would let it run on."""
    clock = D._Clock()
    _timed_fn(monkeypatch, clock, lambda i: 1.0 if i < 100 else 100.0)
    r = D._run(tmp_path, clock, train.Monitor(clock=clock, min_windows_per_s=0.05), epochs=16, n=20)
    assert r.paused
    assert r.windows_seen / clock.t > 0.05            # the whole-run mean at the stop was still above the floor


def test_a_slow_start_that_recovers_is_not_paused_once_the_last_hour_is_fast(tmp_path, monkeypatch):
    clock = D._Clock()
    _timed_fn(monkeypatch, clock, lambda i: 120.0)     # 0.0167 windows/s against a floor of 0.01: slow, but above the floor
    r = D._run(tmp_path, clock, train.Monitor(clock=clock, min_windows_per_s=0.01), epochs=6, n=20)
    assert not r.paused and r.manifest_path is not None


def test_a_run_paused_in_the_middle_of_an_epoch_resumes_to_the_identical_weights(tmp_path, monkeypatch):
    straight_clock = D._Clock()
    straight = D._run(tmp_path, straight_clock, None, name="straight")
    clock = D._Clock()
    _timed_fn(monkeypatch, clock, lambda i: 100.0)     # the hour is reached at step 36: inside the 4th epoch of 10 steps
    part = D._run(tmp_path, clock, train.Monitor(clock=clock), name="paused")
    assert part.paused and part.steps % 10 != 0
    monkeypatch.undo()
    done = D._run(tmp_path, D._Clock(), None, name="paused", resume=True)
    a, b = torch.load(straight.weights_path, weights_only=True), torch.load(done.weights_path, weights_only=True)
    assert straight.steps == done.steps and all(torch.equal(a[k], b[k]) for k in a)


def test_a_pause_leaves_no_weights_and_no_manifest_and_a_resume_run_is_not_paused_again_at_once(tmp_path, monkeypatch):
    clock = D._Clock()
    _timed_fn(monkeypatch, clock, lambda i: 120.0)
    part = D._run(tmp_path, clock, train.Monitor(clock=clock), name="p")
    assert part.paused and part.weights_path is None and part.manifest_path is None
    again = D._run(tmp_path, clock, train.Monitor(clock=clock), name="p", resume=True)    # a fresh hour must pass before the watchdog may judge again
    assert again.steps > part.steps


def test_a_last_batch_of_a_single_window_trains_without_error_and_every_window_is_seen_once_per_epoch(tmp_path):
    ss, idx = D._corpus()
    sub = D._small_index(windows.eligible(idx, D.CUTOFF), 9)               # batch 4: batches of 4, 4, 1
    r = train.train_fold(ss, sub, D._cfg(epochs=2, batch=4), tmp_path / "x", device="cpu")
    assert r.steps == 6 and r.windows_seen == 18 and np.isfinite(r.loss_last)


def test_the_monitor_defaults_and_the_exit_code_are_the_owners_numbers():
    m = train.Monitor()
    assert (m.ckpt_every_min, m.log_every_min, m.watchdog_min, m.min_windows_per_s, train.EXIT_PAUSED_THROUGHPUT) == (30.0, 15.0, 60.0, 848.0, 75)


def test_the_wall_clock_log_interval_is_respected_and_not_per_step(tmp_path, monkeypatch):
    clock = D._Clock()
    _timed_fn(monkeypatch, clock, lambda i: 60.0)      # one step a minute: 15 minutes is every 15th step
    r = D._run(tmp_path, clock, train.Monitor(clock=clock, watchdog_min=1e9), max_steps=46, n=40)
    wall = [x["step"] for x in r.log if x.get("wall_clock")]
    assert wall == [15, 30, 45]
