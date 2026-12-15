"""R27-P2 TESTER: edge cases for the PRISM trainer, the gates and the pretrain script. CPU, synthetic series, tmp_path only: no data/, no GPU,
no real fold. The script tests drive scripts.prism_pretrain.main with synthetic corpora and a dummy tracker."""
from __future__ import annotations

import json
import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pytest
import torch

from prism import corpus, gates, lineage, normalise, train, windows

DEFECT = lambda why: pytest.mark.xfail(strict=True, reason=why)   # flips to a failure when DEV fixes it: then remove the mark


def _series(n=330, start="2012-01-02", seed=0):
    rng = np.random.default_rng(seed)
    dates = (np.datetime64(start) + np.arange(n)).astype("datetime64[D]")
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    return corpus.build_series(dates, c * 0.999, c * 1.01, c * 0.99, c, rng.integers(1000, 5000, n).astype(float), "s")


def _cfg(**kw):
    base = dict(fold=0, cutoff=date(2030, 1, 1), first_fold=True, batch=4, epochs=2, max_steps=6)
    base.update(kw)
    return train.FoldConfig(**base)


def _index(series):
    return windows.build_index(series)


# ---- schedule and loss edges --------------------------------------------------------------------------------------
def test_lr_never_negative_never_above_peak_and_ends_near_zero():
    for total in (1, 2, 3, 20, 1000):
        lrs = [train.lr_at(s, total, 3e-4) for s in range(total)]
        assert min(lrs) >= 0 and max(lrs) <= 3e-4 + 1e-12
        assert lrs[-1] <= 3e-4 * 0.05 or total < 20


def test_lr_warmup_is_linear_and_reaches_the_peak():
    total = 1000
    warm = int(round(0.05 * total))
    assert train.lr_at(0, total, 1.0) == pytest.approx(1 / warm)
    assert train.lr_at(warm - 1, total, 1.0) == pytest.approx(1.0)


def test_masked_mse_with_nothing_masked_is_zero_not_nan():
    p, t = torch.randn(2, 250, 6), torch.randn(2, 250, 6)
    assert float(train.masked_mse(p, t, torch.zeros(2, 250, 5, dtype=torch.bool))) == 0.0


@DEFECT("TESTER F4 (defensive): masked_mse multiplies the error by the mask, so a NaN target at an unmasked or flagged position gives 0*NaN = NaN and poisons "
        "the loss and the gradients; the pipeline keeps NaN out of the windows today, so this is not reachable now (use torch.where)")
def test_masked_mse_ignores_an_unmasked_target_even_if_it_is_huge_or_nan():
    p, t = torch.zeros(1, 250, 6), torch.zeros(1, 250, 6)
    m = torch.zeros(1, 250, 5, dtype=torch.bool)
    m[0, :5] = True
    t[0, 100:110] = float("nan")
    t[0, 200, 0] = 1e9
    assert torch.isfinite(train.masked_mse(p, t, m))


def test_the_flag_column_is_never_a_target():
    p, t = torch.zeros(1, 250, 6), torch.zeros(1, 250, 6)
    t[..., 5] = 100.0
    m = torch.ones(1, 250, 5, dtype=torch.bool)
    assert float(train.masked_mse(p, t, m)) == 0.0


# ---- determinism and resume --------------------------------------------------------------------------------------------
def _weights(path):
    return torch.load(path, map_location="cpu", weights_only=True)


def test_same_seed_same_weights_and_a_different_seed_differs(tmp_path):
    s = [_series()]
    idx = _index(s)
    a = train.train_fold(s, idx, _cfg(), tmp_path / "a")
    b = train.train_fold(s, idx, _cfg(), tmp_path / "b")
    c = train.train_fold(s, idx, _cfg(seed=1), tmp_path / "c")
    wa, wb, wc = (_weights(r.weights_path) for r in (a, b, c))
    assert all(torch.equal(wa[k], wb[k]) for k in wa)
    assert any(not torch.equal(wa[k], wc[k]) for k in wa)


def test_a_training_run_with_one_window_and_a_batch_larger_than_the_data_works(tmp_path):
    s = [_series(n=251)]
    idx = _index(s)
    assert len(idx) == 1
    r = train.train_fold(s, idx, _cfg(batch=8, epochs=1, max_steps=2), tmp_path / "x")
    assert r.steps >= 1 and np.isfinite(r.loss_last)


def test_no_eligible_windows_refuses_and_writes_no_manifest(tmp_path):
    s = [_series(n=300)]
    idx = windows.eligible(_index(s), date(2000, 1, 1))
    with pytest.raises(ValueError):
        train.train_fold(s, idx, _cfg(), tmp_path / "x")
    assert not list((tmp_path / "x").glob("*.manifest.json"))


@DEFECT("TESTER F2: the checkpoint is checked against the fold config only; a checkpoint written with a different window index (other corpus, other "
        "length) is accepted on resume and continues with a wrong epoch order and step mapping")
def test_a_checkpoint_from_a_different_window_index_is_refused_on_resume(tmp_path):
    a, b = [_series(n=400, seed=1)], [_series(n=330, seed=1)]
    cfg = _cfg(epochs=3, max_steps=None)
    train.train_fold(a, _index(a), cfg, tmp_path / "r", stop_after_steps=2)
    assert len(_index(a)) != len(_index(b))
    with pytest.raises(Exception):
        train.train_fold(b, _index(b), cfg, tmp_path / "r", resume=True)


def test_a_corrupt_checkpoint_is_an_error_not_a_silent_restart(tmp_path):
    s = [_series()]
    idx = _index(s)
    train.train_fold(s, idx, _cfg(epochs=3, max_steps=None), tmp_path / "r", stop_after_steps=2)
    (tmp_path / "r" / "checkpoint.pt").write_bytes(b"not a checkpoint")
    with pytest.raises(Exception):
        train.train_fold(s, idx, _cfg(epochs=3, max_steps=None), tmp_path / "r", resume=True)


def test_resume_with_a_changed_config_is_refused(tmp_path):
    s = [_series()]
    idx = _index(s)
    train.train_fold(s, idx, _cfg(epochs=3, max_steps=None), tmp_path / "r", stop_after_steps=2)
    with pytest.raises(RuntimeError):
        train.train_fold(s, idx, _cfg(epochs=3, max_steps=None, seed=5), tmp_path / "r", resume=True)


def test_a_warm_start_changes_the_result_and_never_loads_the_optimiser(tmp_path):
    s = [_series()]
    idx = _index(s)
    first = train.train_fold(s, idx, _cfg(), tmp_path / "f1")
    cold = train.train_fold(s, idx, _cfg(fold=1, first_fold=False), tmp_path / "cold")
    warm = train.train_fold(s, idx, _cfg(fold=1, first_fold=False), tmp_path / "warm", parent_weights=first.weights_path,
                            parent_manifest=first.manifest_path)
    wc, ww = _weights(cold.weights_path), _weights(warm.weights_path)
    assert any(not torch.equal(wc[k], ww[k]) for k in wc)
    lineage.verify_chain(warm.manifest_path, date(2031, 1, 1), [date(2012, 1, 1) + timedelta(days=i) for i in range(9000)])


def test_a_parent_weights_file_that_is_a_pickle_with_code_is_refused(tmp_path):
    import pickle

    class Boom:
        def __reduce__(self):
            return (Path(tmp_path / "pwned").write_text, ("x",))
    bad = tmp_path / "bad.pt"
    bad.write_bytes(pickle.dumps({"a": Boom()}))
    s = [_series()]
    with pytest.raises(Exception):
        train.train_fold(s, _index(s), _cfg(), tmp_path / "o", parent_weights=bad)
    assert not (tmp_path / "pwned").exists()


def test_the_manifest_cutoff_and_max_window_end_are_consistent(tmp_path):
    s = [_series(n=400)]
    idx = _index(s)
    cut = date(2013, 1, 1)
    r = train.train_fold(s, windows.eligible(idx, cut), _cfg(cutoff=cut), tmp_path / "m")
    rec = json.loads(Path(r.manifest_path).read_text())
    assert date.fromisoformat(rec["max_window_end"]) < cut and rec["cutoff"] == cut.isoformat()


# ---- gates -----------------------------------------------------------------------------------------------------------------------
OK = dict(job_state=lambda n: None, gpu_other_mb=lambda: 0.0, free_ram_gb=lambda: 8.0)


def test_gates_boundaries_exactly_at_the_limits_pass_and_just_over_refuse():
    gates.check_gates(**{**OK, "gpu_other_mb": lambda: 512.0, "free_ram_gb": lambda: 3.0})
    with pytest.raises(gates.GateRefusal):
        gates.check_gates(**{**OK, "gpu_other_mb": lambda: 512.1})
    with pytest.raises(gates.GateRefusal):
        gates.check_gates(**{**OK, "free_ram_gb": lambda: 2.99})


@pytest.mark.parametrize("state", ["running", "starting"])
@pytest.mark.parametrize("name", ["data_refresh", "data_refresh_daily"])
def test_either_data_job_running_or_starting_refuses(name, state):
    with pytest.raises(gates.GateRefusal):
        gates.check_gates(**{**OK, "job_state": lambda n: state if n == name else None})


@pytest.mark.parametrize("state", ["succeeded", "failed", "died", None])
def test_a_finished_or_unknown_data_job_does_not_refuse(state):
    gates.check_gates(**{**OK, "job_state": lambda n: state})


def test_the_gpu_probe_is_skipped_on_cpu_and_a_missing_nvidia_smi_does_not_pass_a_gpu_run():
    def boom():
        raise FileNotFoundError("nvidia-smi")
    gates.check_gates(**{**OK, "gpu_other_mb": boom}, need_gpu=False)
    with pytest.raises(Exception):
        gates.check_gates(**{**OK, "gpu_other_mb": boom}, need_gpu=True)


# ---- the script -------------------------------------------------------------------------------------------------------------------
class _Tracker:
    def __init__(self, *a, **k): pass
    def log(self, *a, **k): pass
    def end(self, *a, **k): pass


@pytest.fixture
def script(tmp_path, monkeypatch):
    from scripts import prism_pretrain as pp
    import data.trading_calendar as tc
    sessions = [date(2011, 1, 3) + timedelta(days=i) for i in range(0, 4800)]
    monkeypatch.setattr(tc, "trading_sessions", lambda *a, **k: sessions)
    series = [_series(n=1500, start="2011-01-03")]
    monkeypatch.setattr(pp, "_load", lambda limit: (series, []))
    monkeypatch.setattr(pp.tracking, "require_mlflow", lambda: None)
    monkeypatch.setattr(pp.tracking, "Tracker", _Tracker)
    stamps = iter(f"20261216_00000{i}" for i in range(10))
    monkeypatch.setattr(pp.time, "strftime", lambda fmt: next(stamps))
    base = ["--device", "cpu", "--skip-gates", "--out-root", str(tmp_path / "out"), "--mlflow-uri", (tmp_path / "ml").as_uri(), "--batch", "4"]
    return pp, base, tmp_path / "out"


def test_a_real_fold_without_i_am_lead_is_refused_before_anything_happens(script, capsys):
    pp, base, out = script
    assert pp.main(["--fold", "2016", *base]) == 2
    assert not out.exists()


def test_without_mlflow_the_script_refuses_and_writes_nothing(script, monkeypatch):
    pp, base, out = script
    def no(): raise RuntimeError("mlflow is not installed")
    monkeypatch.setattr(pp.tracking, "require_mlflow", no)
    with pytest.raises(RuntimeError):
        pp.main(["--smoke", "--max-steps", "2", *base])
    assert not out.exists()


def test_a_smoke_run_writes_only_under_the_given_root_and_prints_the_summary(script, capsys):
    pp, base, out = script
    assert pp.main(["--smoke", "--max-steps", "3", *base]) == 0
    assert "SUMMARY steps=3" in capsys.readouterr().out
    files = [p for p in out.rglob("*") if p.is_file()]
    assert files and all("smoke" in p.parts for p in files)


@DEFECT("TESTER F1: --resume cannot resume: every invocation makes a NEW run folder from the clock, so the checkpoint of the interrupted run is never "
        "found and training silently restarts from step 0")
def test_resume_continues_in_the_same_run_folder(script):
    pp, base, out = script
    assert pp.main(["--smoke", "--max-steps", "3", *base]) == 0
    assert pp.main(["--smoke", "--max-steps", "3", "--resume", *base]) == 0
    assert len([p for p in (out / "smoke").iterdir()]) == 1


@DEFECT("TESTER F3: a later fold started without --parent-dir trains from scratch with the later-fold settings and writes a ROOT manifest that verify_chain "
        "accepts, so a missing parent goes unnoticed; the 20% replay it computes is only logged, never added to the training windows")
def test_a_later_fold_without_a_parent_is_refused(script):
    pp, base, out = script
    with pytest.raises(SystemExit) as ei:
        rc = pp.main(["--fold", "2016", "--i-am-lead", *base])
        raise SystemExit(rc)
    assert ei.value.code not in (0, None)
