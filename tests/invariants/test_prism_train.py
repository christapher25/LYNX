"""R27-P2: PRISM model, loss, loop, gates, resume, lineage. CPU, tiny synthetic corpus: no GPU, no data, no .env."""
from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pytest

from prism import corpus, lineage, normalise, windows

try:                                         # CI installs requirements/base.txt only (no torch): the file must still COLLECT, and every test skip by name
    import torch
    from prism import train
    from prism.model import PrismEncoder, n_parameters
except ImportError:
    torch = train = PrismEncoder = n_parameters = None

pytestmark = pytest.mark.skipif(torch is None, reason="torch is not installed (CI installs requirements/base.txt only)")

SESSIONS = [date(2012, 1, 1) + timedelta(days=i) for i in range(6000)]
CUTOFF = date(2021, 6, 1)


def _series(n=700, seed=0, start="2019-01-01"):
    rng = np.random.default_rng(seed)
    d = (np.datetime64(start) + np.arange(n)).astype("datetime64[D]")
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    return corpus.build_series(d, c * 0.999, c * 1.01, c * 0.99, c, rng.integers(1000, 5000, n).astype(float), name=f"S{seed}")


def _corpus(k=2, n=700):
    ss = [_series(n, seed=i) for i in range(k)]
    idx = windows.build_index(ss)
    return ss, idx


def _cfg(**kw):
    base = dict(fold=2020, cutoff=CUTOFF, first_fold=True, seed=0, batch=4, epochs=2)
    base.update(kw)
    return train.FoldConfig(**base)


def _small_index(idx, n=20):
    return idx.take(np.arange(n))


# ---- model ------------------------------------------------------------------------------------------------
def test_parameter_count_is_about_4_8_million():
    n = n_parameters(PrismEncoder())
    assert 4_700_000 <= n <= 4_900_000, n


def test_the_mask_token_replaces_masked_patches_so_their_content_cannot_reach_the_output():
    torch.manual_seed(0)
    m = PrismEncoder().eval()
    x = torch.randn(2, 250, 6)
    mask = torch.zeros(2, 50, dtype=torch.bool)
    mask[:, 3] = True
    x2 = x.clone()
    x2[:, 15:20] += 10.0                                  # patch 3 covers rows 15-19
    assert torch.allclose(m(x, mask), m(x2, mask), atol=1e-6)
    assert not torch.allclose(m(x, None), m(x2, None), atol=1e-3)


# ---- loss -------------------------------------------------------------------------------------------------
def test_loss_is_over_masked_patches_only():
    w = _series(251).values[:250].astype(np.float32)
    mask = normalise.draw_mask(np.random.default_rng(0))
    x, lm = normalise.normalise_window(w, mask)
    x_t, lm_t = torch.from_numpy(x)[None], torch.from_numpy(lm)[None]
    pred = torch.zeros_like(x_t)
    base = train.masked_mse(pred, x_t, lm_t)
    x2 = x_t.clone()
    vis = torch.from_numpy(np.repeat(~mask, 5))
    x2[0, vis, :5] += 7.0                                 # change the targets of unmasked patches only
    assert torch.equal(train.masked_mse(pred, x2, lm_t), base)
    x3 = x_t.clone()
    x3[0, ~vis, 0] += 7.0                                 # a masked target does change it
    assert not torch.equal(train.masked_mse(pred, x3, lm_t), base)


def test_flagged_volume_is_left_out_of_the_loss_and_never_zero_filled_into_it():
    w = _series(251).values[:250].astype(np.float32)
    w[7, 4], w[7, 5] = 0.0, 1.0
    mask = np.zeros(50, bool)
    mask[1] = True                                        # patch 1 = rows 5-9, row 7 flagged
    x, lm = normalise.normalise_window(w, mask)
    xt, lmt = torch.from_numpy(x)[None], torch.from_numpy(lm)[None]
    pred = torch.zeros_like(xt)
    base = train.masked_mse(pred, xt, lmt)
    xt2 = xt.clone()
    xt2[0, 7, 4] = 99.0
    assert torch.equal(train.masked_mse(pred, xt2, lmt), base)
    assert lm[7, :4].all() and not lm[7, 4]


def test_the_flag_column_is_never_a_loss_target():
    w = _series(251).values[:250].astype(np.float32)
    mask = normalise.draw_mask(np.random.default_rng(0))
    x, lm = normalise.normalise_window(w, mask)
    xt, lmt = torch.from_numpy(x)[None], torch.from_numpy(lm)[None]
    pred = torch.zeros_like(xt)
    base = train.masked_mse(pred, xt, lmt)
    p2 = pred.clone()
    p2[..., 5] = 50.0
    assert torch.equal(train.masked_mse(p2, xt, lmt), base)


# ---- masks ------------------------------------------------------------------------------------------------
def test_mask_is_redrawn_every_step_and_deterministic_under_the_seed():
    ss, idx = _corpus()
    rows = np.arange(4)
    r1 = np.random.default_rng(5)
    a1 = train.make_batch(ss, idx, rows, r1)[2]
    a2 = train.make_batch(ss, idx, rows, r1)[2]
    assert not torch.equal(a1, a2)                         # the next step draws a fresh mask
    r2 = np.random.default_rng(5)
    b1 = train.make_batch(ss, idx, rows, r2)[2]
    assert torch.equal(a1, b1)
    assert (a1.sum(dim=1) == 20).all()


# ---- cutoff and lineage -----------------------------------------------------------------------------------
def test_a_window_ending_on_the_cutoff_fails_the_trainer_assertion(tmp_path):
    ss, idx = _corpus()
    cut_day = idx.end_date[3]
    cut = date.fromisoformat(str(cut_day))
    upto = idx.take(idx.end_date <= cut_day)                # the latest window ends exactly ON the cutoff
    assert upto.end_date.max() == cut_day
    with pytest.raises(AssertionError, match="cutoff"):
        train.assert_before_cutoff(upto, cut)
    with pytest.raises(AssertionError, match="cutoff"):
        train.train_fold(ss, upto, _cfg(cutoff=cut), tmp_path / "r", device="cpu")
    before = windows.eligible(idx, cut_day)                 # strictly before: accepted
    assert train.assert_before_cutoff(before, cut) < cut


def test_a_finished_fold_writes_a_manifest_that_verifies(tmp_path):
    ss, idx = _corpus()
    sub = windows.eligible(idx, CUTOFF)
    sub = _small_index(sub, 8)
    f = tmp_path / "in.bin"
    f.write_bytes(b"x")
    r = train.train_fold(ss, sub, _cfg(epochs=1), tmp_path / "run", input_files=[f], code_commit="abc", device="cpu")
    rec = r.manifest_path.read_text()
    for k in ("fold", "cutoff", "weights_sha256", "eligible_count", "max_window_end", "config_hash", "seed", "code_commit"):
        assert k in rec
    lineage.verify_chain(r.manifest_path, date(2022, 1, 1), SESSIONS)
    assert r.max_window_end < CUTOFF


def test_a_second_fold_chains_to_the_first_and_does_not_carry_optimiser_state(tmp_path, monkeypatch):
    ss, idx = _corpus()
    sub = _small_index(windows.eligible(idx, CUTOFF), 8)
    f = tmp_path / "in.bin"
    f.write_bytes(b"x")
    a = train.train_fold(ss, sub, _cfg(epochs=1), tmp_path / "A", input_files=[f], device="cpu")
    made = []
    real = torch.optim.AdamW

    class Spy(real):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            made.append(self)

    monkeypatch.setattr(torch.optim, "AdamW", Spy)
    b = train.train_fold(ss, sub, _cfg(fold=2021, first_fold=False, epochs=1, max_steps=1), tmp_path / "B", input_files=[f],
                         parent_weights=a.weights_path, parent_manifest=a.manifest_path, device="cpu")
    steps = [int(s["step"]) for s in made[0].state.values()]
    assert steps and all(s == 1 for s in steps)            # a fresh optimiser: one step taken, none inherited
    lineage.verify_chain(b.manifest_path, date(2022, 1, 1), SESSIONS)


# ---- resume -----------------------------------------------------------------------------------------------
def test_resume_gives_the_identical_weights(tmp_path):
    ss, idx = _corpus()
    sub = _small_index(windows.eligible(idx, CUTOFF), 20)
    cfg = _cfg(epochs=2, ckpt_every_steps=2)
    straight = train.train_fold(ss, sub, cfg, tmp_path / "s", device="cpu")
    part = train.train_fold(ss, sub, cfg, tmp_path / "r", device="cpu", stop_after_steps=4)
    assert part.weights_path is None
    done = train.train_fold(ss, sub, cfg, tmp_path / "r", device="cpu", resume=True)
    a = torch.load(straight.weights_path, weights_only=True)
    b = torch.load(done.weights_path, weights_only=True)
    assert straight.steps == done.steps == 10
    for k in a:
        assert torch.equal(a[k], b[k]), k


def test_checkpoint_of_a_different_configuration_is_refused(tmp_path):
    ss, idx = _corpus()
    sub = _small_index(windows.eligible(idx, CUTOFF), 20)
    train.train_fold(ss, sub, _cfg(), tmp_path / "r", device="cpu", stop_after_steps=2)
    with pytest.raises(RuntimeError, match="different"):
        train.train_fold(ss, sub, _cfg(seed=1), tmp_path / "r", device="cpu", resume=True)


def test_nothing_is_written_outside_the_run_folder(tmp_path):
    ss, idx = _corpus()
    sub = _small_index(windows.eligible(idx, CUTOFF), 8)
    train.train_fold(ss, sub, _cfg(epochs=1), tmp_path / "run", device="cpu")
    assert [p.name for p in tmp_path.iterdir()] == ["run"]


# ---- schedule ---------------------------------------------------------------------------------------------
def test_lr_schedule_warmup_then_cosine_to_zero():
    total = 1000
    assert train.lr_at(0, total, 3e-4) < 3e-4 / 40
    assert train.lr_at(49, total, 3e-4) == pytest.approx(3e-4)
    assert train.lr_at(total - 1, total, 3e-4) < 1e-8 + 3e-4 * 1e-4
    assert train.lr_at(500, total, 3e-4) < 3e-4


def test_pre_registered_values_are_unchanged():
    assert (train.BATCH, train.FIRST_FOLD_LR, train.LATER_FOLD_LR, train.WEIGHT_DECAY, train.BETAS, train.CLIP_NORM) == \
           (512, 3e-4, 1e-4, 0.05, (0.9, 0.95), 1.0)
    assert (train.FIRST_FOLD_EPOCHS, train.LATER_FOLD_EPOCHS, train.WARMUP_FRAC) == (10, 5, 0.05)
    assert _cfg(epochs=None).n_epochs() == 10 and _cfg(epochs=None, first_fold=False).n_epochs() == 5


def test_concat_joins_two_indexes_in_order():
    _, idx = _corpus()
    a, b = idx.take(np.arange(3)), idx.take(np.arange(5, 9))
    c = windows.concat(a, b)
    assert len(c) == 7 and list(c.end[:3]) == list(a.end) and list(c.end[3:]) == list(b.end)


def test_the_final_state_is_checkpointed_so_resume_has_something_to_continue(tmp_path):
    ss, idx = _corpus()
    sub = _small_index(windows.eligible(idx, CUTOFF), 8)
    train.train_fold(ss, sub, _cfg(epochs=1), tmp_path / "r", device="cpu")
    assert (tmp_path / "r" / "checkpoint.pt").exists()


def test_every_window_is_seen_once_per_epoch_when_the_batch_does_not_divide_the_set(tmp_path, monkeypatch):
    ss, idx = _corpus()
    sub = _small_index(windows.eligible(idx, CUTOFF), 10)           # 10 windows, batch 4: batches of 4, 4, 2
    seen = []
    real = train.make_batch
    monkeypatch.setattr(train, "make_batch", lambda s, i, rows, rng: (seen.append(list(rows)), real(s, i, rows, rng))[1])
    r = train.train_fold(ss, sub, _cfg(epochs=2), tmp_path / "run", input_files=[], code_commit="abc", device="cpu")
    assert r.steps == 6 and [len(b) for b in seen] == [4, 4, 2, 4, 4, 2]
    for ep in (seen[:3], seen[3:]):
        assert sorted(x for b in ep for x in b) == list(range(10))


def _oom_script(tmp_path, monkeypatch):
    import torch
    from scripts import prism_pretrain as pp
    import data.trading_calendar as tc
    sessions = [date(2011, 1, 3) + timedelta(days=i) for i in range(0, 4800)]
    monkeypatch.setattr(tc, "trading_sessions", lambda *a, **k: sessions)
    monkeypatch.setattr(pp, "_load", lambda limit: ([_series(n=1500, start="2011-01-03")], []))
    monkeypatch.setattr(pp.tracking, "require_mlflow", lambda: None)

    class T:
        def __init__(self, *a, **k): pass
        def log(self, *a, **k): pass
        def end(self, *a, **k): pass
    monkeypatch.setattr(pp.tracking, "Tracker", T)
    monkeypatch.setattr(pp.time, "strftime", lambda fmt: "20261216_000000")
    tried = []

    def boom(*a, **k):
        tried.append(k.get("cfg") or a[2])
        raise RuntimeError("CUDA out of memory (simulated)")
    monkeypatch.setattr(pp.train, "train_fold", boom)
    monkeypatch.setattr(torch.cuda, "empty_cache", lambda: None)
    base = ["--device", "cpu", "--skip-gates", "--out-root", str(tmp_path / "out"), "--mlflow-uri", (tmp_path / "ml").as_uri()]
    return pp, base, tried


def test_a_real_fold_never_lowers_the_frozen_batch_on_out_of_memory(tmp_path, monkeypatch):
    pp, base, tried = _oom_script(tmp_path, monkeypatch)
    with pytest.raises(RuntimeError, match="out of memory"):
        pp.main(["--fold", "2015", "--i-am-lead", *base])
    assert len(tried) == 1 and tried[0].batch == 512


def test_the_smoke_may_halve_the_batch_down_to_128_and_then_gives_up(tmp_path, monkeypatch):
    pp, base, tried = _oom_script(tmp_path, monkeypatch)
    with pytest.raises(RuntimeError, match="out of memory"):
        pp.main(["--smoke", "--max-steps", "2", "--batch", "512", *base])
    assert [c.batch for c in tried] == [512, 256, 128]


# ---- owner's wall-clock conditions for a real fold (Monitor), driven by an injected clock ------------------------
class _Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class _Rec:
    def __init__(self):
        self.logged = []

    def log(self, metrics, step=None):
        self.logged.append((step, dict(metrics)))

    def end(self, *a, **k): pass


class _Logger:
    def __init__(self):
        self.lines = []

    def info(self, msg, *a, **k): self.lines.append(("info", msg.format(*a, **k) if (a or k) else msg))
    def error(self, msg, *a, **k): self.lines.append(("error", msg.format(*a, **k) if (a or k) else msg))
    def warning(self, msg, *a, **k): self.lines.append(("warning", msg))


def _timed(monkeypatch, clock, dt):
    """Every training step advances the injected clock by dt seconds."""
    real = train.make_batch

    def mb(s, i, rows, rng):
        clock.t += dt
        return real(s, i, rows, rng)
    monkeypatch.setattr(train, "make_batch", mb)


def _run(tmp_path, clock, monitor, *, max_steps=None, resume=False, tracker=None, logger=None, epochs=10, name="run", n=20):
    ss, idx = _corpus()
    sub = _small_index(windows.eligible(idx, CUTOFF), n)              # n windows, batch 2: n/2 steps per epoch
    return train.train_fold(ss, sub, _cfg(epochs=epochs, batch=2, max_steps=max_steps), tmp_path / name, input_files=[], code_commit="abc", device="cpu",
                            tracker=tracker, logger=logger, log_every=10_000, resume=resume, monitor=monitor)


def test_a_checkpoint_is_written_by_wall_clock_not_only_per_epoch(tmp_path, monkeypatch):
    clock = _Clock()
    _timed(monkeypatch, clock, 300.0)                                  # 5 min a step: 30 min = 6 steps
    saved = []
    real = train.save_checkpoint
    monkeypatch.setattr(train, "save_checkpoint", lambda path, model, opt, scaler, step, *a, **k: (saved.append(step), real(path, model, opt, scaler, step, *a, **k))[1])
    _run(tmp_path, clock, train.Monitor(clock=clock, watchdog_min=1e9), max_steps=15, n=40)  # 15 steps < 1 epoch (20): no per-epoch save
    assert saved == [6, 12, 15]                                        # the clock saves at 6 and 12, then the final state


def test_throughput_and_memory_are_logged_by_wall_clock_to_the_job_log_and_mlflow(tmp_path, monkeypatch):
    clock, tr, lg = _Clock(), _Rec(), _Logger()
    _timed(monkeypatch, clock, 300.0)                                  # 15 min = 3 steps of 2 windows
    _run(tmp_path, clock, train.Monitor(clock=clock, watchdog_min=1e9), max_steps=9, tracker=tr, logger=lg, n=40)
    wc = [(s, m) for s, m in tr.logged if "loss" not in m]            # the wall-clock records (the end-of-run record also carries loss and lr)
    assert [s for s, _ in wc] == [3, 6, 9]
    assert all(m["windows_per_s"] == pytest.approx(6 / 900) and {"peak_alloc_mib", "peak_reserved_mib"} <= set(m) for _, m in wc)
    assert len([1 for k, t in lg.lines if k == "info" and "wall-clock log" in t]) == 3


def test_the_watchdog_checkpoints_logs_paused_throughput_and_stops_without_a_manifest(tmp_path, monkeypatch):
    clock, lg = _Clock(), _Logger()
    _timed(monkeypatch, clock, 120.0)                                  # 2 windows per 2 minutes = 0.017 windows/s, far below 848
    r = _run(tmp_path, clock, train.Monitor(clock=clock), logger=lg)
    assert r.paused and r.steps == 30 and r.manifest_path is None and r.weights_path is None            # 60 min elapsed at step 30
    assert (tmp_path / "run" / "checkpoint.pt").exists()
    assert any(k == "error" and "PAUSED-THROUGHPUT" in t for k, t in lg.lines)


def test_a_fast_run_is_not_stopped_and_the_window_must_be_a_full_hour_first(tmp_path, monkeypatch):
    clock = _Clock()
    _timed(monkeypatch, clock, 60.0)                                   # 0.033 windows/s; an hour is 60 steps; the run has 100 steps
    r = _run(tmp_path, clock, train.Monitor(clock=clock, min_windows_per_s=0.01))
    assert not r.paused and r.steps == 100 and r.manifest_path is not None
    clock2 = _Clock()
    _timed(monkeypatch, clock2, 120.0)
    r2 = _run(tmp_path, clock2, train.Monitor(clock=clock2), max_steps=29, name="short")        # 58 min: the watchdog has not been armed yet
    assert not r2.paused and r2.steps == 29


def test_a_run_paused_by_the_watchdog_resumes_and_finishes(tmp_path, monkeypatch):
    clock = _Clock()
    _timed(monkeypatch, clock, 120.0)
    r = _run(tmp_path, clock, train.Monitor(clock=clock))
    assert r.paused
    r2 = _run(tmp_path, clock, None, resume=True)                       # same folder, no watchdog this time
    assert not r2.paused and r2.steps == 100 and r2.manifest_path is not None


def test_the_monitor_is_not_part_of_the_config_hash_so_a_resume_stays_valid(tmp_path):
    assert "monitor" not in train.FoldConfig.__dataclass_fields__
    assert (train.Monitor().ckpt_every_min, train.Monitor().log_every_min, train.Monitor().watchdog_min, train.Monitor().min_windows_per_s) == (30.0, 15.0, 60.0, 848.0)
    assert train.EXIT_PAUSED_THROUGHPUT == 75


def test_the_script_exits_75_when_the_watchdog_paused_a_real_fold_and_does_not_arm_it_for_the_smoke(tmp_path, monkeypatch, capsys):
    import torch as _t
    from scripts import prism_pretrain as pp
    import data.trading_calendar as tc
    sessions = [date(2011, 1, 3) + timedelta(days=i) for i in range(0, 4800)]
    monkeypatch.setattr(tc, "trading_sessions", lambda *a, **k: sessions)
    monkeypatch.setattr(pp, "_load", lambda limit: ([_series(n=1500, start="2011-01-03")], []))
    monkeypatch.setattr(pp.tracking, "require_mlflow", lambda: None)
    monkeypatch.setattr(pp.tracking, "Tracker", lambda *a, **k: _Rec())
    monkeypatch.setattr(pp.time, "strftime", lambda fmt: "20261216_000000")
    seen = []

    def fake(*a, **k):
        seen.append(k.get("monitor"))
        return train.RunResult(steps=7, paused=True, windows_seen=14, seconds=1.0, batch_used=512)
    monkeypatch.setattr(pp.train, "train_fold", fake)
    base = ["--device", "cpu", "--skip-gates", "--out-root", str(tmp_path / "out"), "--mlflow-uri", (tmp_path / "ml").as_uri()]
    assert pp.main(["--fold", "2015", "--i-am-lead", *base]) == 75
    assert isinstance(seen[0], train.Monitor) and "PAUSED-THROUGHPUT" in capsys.readouterr().out
    pp.main(["--smoke", "--max-steps", "2", *base])
    assert seen[1] is None
