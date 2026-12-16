"""R27-P2 round 1 TESTER: the new --resume, --run-dir, later-fold training set (new + replay) and checkpoint paths. CPU, synthetic, tmp_path only."""
from __future__ import annotations

import importlib
import json
from datetime import date, timedelta

import numpy as np
import pytest
torch = pytest.importorskip("torch")        # CI has no torch: skip the file cleanly

from prism import lineage, train, windows

T = importlib.import_module("tests.test_R27-P2_tester")
script = T.script                                      # the fixture: patched calendar, one synthetic series, dummy tracker, tmp out root


def _with_root(base, root):
    b = list(base)
    b[b.index("--out-root") + 1] = str(root)
    return b


def _runs(out, kind="smoke"):
    return sorted(p for p in (out / kind).iterdir() if p.is_dir()) if (out / kind).exists() else []


def test_resume_of_a_finished_run_changes_nothing(script):
    pp, base, out = script
    assert pp.main(["--smoke", "--max-steps", "3", *base]) == 0
    (run,) = _runs(out)
    w = (run / "prism_fold2015.pt").read_bytes()
    assert pp.main(["--smoke", "--max-steps", "3", "--resume", *base]) == 0
    assert len(_runs(out)) == 1 and (run / "prism_fold2015.pt").read_bytes() == w
    json.loads((run / "prism_fold2015.pt.manifest.json").read_text())


def test_an_interrupted_run_resumed_through_the_script_equals_an_uninterrupted_one(script, monkeypatch):
    pp, base, out = script
    real = train.train_fold
    monkeypatch.setattr(pp.train, "train_fold", lambda *a, **k: real(*a, **{**k, "stop_after_steps": 4 if not k.get("resume") else None}))
    assert pp.main(["--smoke", "--max-steps", "7", *base]) == 0              # stops after 4 steps, checkpointed
    assert pp.main(["--smoke", "--max-steps", "7", "--resume", *base]) == 0
    monkeypatch.setattr(pp.train, "train_fold", real)
    assert pp.main(["--smoke", "--max-steps", "7", *_with_root(base, out.parent / "ref")]) == 0
    a = torch.load(_runs(out)[0] / "prism_fold2015.pt", weights_only=True)
    ref = [p for p in (out.parent / "ref").rglob("prism_fold2015.pt")][0]
    b = torch.load(ref, weights_only=True)
    assert all(torch.equal(a[k], b[k]) for k in a)


def test_resume_with_nothing_to_resume_is_refused_and_creates_nothing(script):
    pp, base, out = script
    assert pp.main(["--smoke", "--resume", *base]) == 2
    assert not out.exists() or not any(out.rglob("*"))


def test_run_dir_without_resume_is_refused(script, tmp_path):
    pp, base, out = script
    (tmp_path / "x").mkdir()
    assert pp.main(["--smoke", "--run-dir", str(tmp_path / "x"), *base]) == 2
    assert not out.exists()


def test_run_dir_that_does_not_exist_or_has_no_checkpoint_is_refused(script, tmp_path):
    pp, base, out = script
    assert pp.main(["--smoke", "--resume", "--run-dir", str(tmp_path / "nope"), *base]) == 2
    (tmp_path / "empty").mkdir()
    assert pp.main(["--smoke", "--resume", "--run-dir", str(tmp_path / "empty"), *base]) == 2


def test_resume_with_a_changed_step_budget_is_refused_not_silently_continued(script):
    pp, base, out = script
    assert pp.main(["--smoke", "--max-steps", "3", *base]) == 0
    with pytest.raises(RuntimeError):
        pp.main(["--smoke", "--max-steps", "5", "--resume", *base])


def test_run_dir_may_name_an_older_run_while_a_newer_one_exists(script):
    pp, base, out = script
    assert pp.main(["--smoke", "--max-steps", "3", *base]) == 0
    assert pp.main(["--smoke", "--max-steps", "3", *base]) == 0
    old, new = _runs(out)
    (new / "checkpoint.pt").unlink()
    assert pp.main(["--smoke", "--max-steps", "3", "--resume", "--run-dir", str(old), *base]) == 0
    assert len(_runs(out)) == 2


def test_resume_picks_the_newest_folder_even_if_it_has_no_checkpoint_and_says_so(script, capsys):
    """INFO pin: the newest folder wins; an older folder with a checkpoint is not used (the refusal is the safe side)."""
    pp, base, out = script
    assert pp.main(["--smoke", "--max-steps", "3", *base]) == 0
    (out / "smoke" / "99999999_999999").mkdir()
    assert pp.main(["--smoke", "--max-steps", "3", "--resume", *base]) == 2
    assert "no run folder with a checkpoint" in capsys.readouterr().err


def test_a_resumed_run_in_a_folder_from_another_fold_is_refused(script):
    pp, base, out = script
    assert pp.main(["--smoke", "--max-steps", "3", *base]) == 0
    (run,) = _runs(out)
    with pytest.raises(RuntimeError):
        pp.main(["--smoke", "--max-steps", "3", "--batch", "8", "--resume", "--run-dir", str(run), *[a for a in base if a != "4" and a != "--batch"]])


def test_a_checkpoint_with_a_pickled_object_is_refused_by_weights_only_load(tmp_path):
    import pickle

    class Boom:
        def __reduce__(self):
            return (open, (str(tmp_path / "pwned"), "w"))
    from prism.model import PrismEncoder
    m = PrismEncoder()
    ck = train.save_checkpoint
    cfg = T._cfg()
    opt = torch.optim.AdamW(m.parameters())
    sc = torch.amp.GradScaler(device="cuda", enabled=False)
    rng = np.random.default_rng(0)
    p = tmp_path / "checkpoint.pt"
    ck(p, m, opt, sc, 1, rng, cfg, 10)
    blob = torch.load(p, weights_only=True)
    blob["evil"] = Boom()
    torch.save(blob, p)
    with pytest.raises(Exception):
        train.load_checkpoint(p, m, opt, sc, rng, cfg, 10)
    assert not (tmp_path / "pwned").exists()


# ---- the later-fold training set ----------------------------------------------------------------------------------------------
def _fold_world(script, monkeypatch):
    pp, base, out = script
    monkeypatch.setattr(train, "FIRST_FOLD_EPOCHS", 1)
    monkeypatch.setattr(train, "LATER_FOLD_EPOCHS", 1)
    seen = {}
    real = train.train_fold

    def spy(series, idx, cfg, od, **k):
        seen.update(idx=idx, cfg=cfg)
        return real(series, idx, cfg, od, **k)
    monkeypatch.setattr(pp.train, "train_fold", spy)
    assert pp.main(["--fold", "2015", "--i-am-lead", *base]) == 0
    parent = _runs(out, "fold2015")[0]
    first = seen.copy()
    seen.clear()
    assert pp.main(["--fold", "2016", "--i-am-lead", "--parent-dir", str(parent), *base]) == 0
    return pp, out, parent, first, seen


def test_the_later_fold_trains_on_new_windows_plus_twenty_percent_replay_all_before_the_cutoff(script, monkeypatch):
    pp, out, parent, first, seen = _fold_world(script, monkeypatch)
    idx, cfg = seen["idx"], seen["cfg"]
    from data.trading_calendar import trading_sessions
    sessions = trading_sessions(())
    prev = windows.fold_cutoff(2015, sessions)
    assert np.all(idx.end_date < np.datetime64(cfg.cutoff, "D"))
    old = idx.end_date < np.datetime64(prev, "D")
    new = ~old
    n_old_total = int((first["idx"].end_date < np.datetime64(prev, "D")).sum())
    assert old.sum() == int(round(0.2 * n_old_total)) and new.sum() > 0
    keys = list(zip(idx.series_id.tolist(), idx.end.tolist()))
    assert len(keys) == len(set(keys)), "a window appears twice (replay overlaps the new windows)"
    assert cfg.first_fold is False and cfg.lr_peak() == train.LATER_FOLD_LR


def test_the_later_fold_manifest_chains_to_the_parent_and_verifies(script, monkeypatch):
    pp, out, parent, first, seen = _fold_world(script, monkeypatch)
    child = _runs(out, "fold2016")[0] / "prism_fold2016.pt.manifest.json"
    rec = json.loads(child.read_text())
    assert rec["parent_manifest"] and rec["fold"] == 2016
    sessions = [date(2011, 1, 3) + timedelta(days=i) for i in range(4800)]
    lineage.verify_chain(child, date(2016, 1, 1), sessions)
    assert rec["eligible_count"] == len(seen["idx"])


def test_a_later_fold_with_a_parent_dir_holding_no_weights_fails_loudly_before_writing(script, tmp_path, monkeypatch):
    pp, base, out = script
    empty = tmp_path / "emptyparent"
    empty.mkdir()
    with pytest.raises(Exception):
        pp.main(["--fold", "2016", "--i-am-lead", "--parent-dir", str(empty), *base])
    assert not list(out.rglob("*.pt")) if out.exists() else True


def test_concat_keeps_order_and_dtypes():
    a = windows.WindowIndex(np.array([0, 1], np.int32), np.array([300, 310], np.int32), np.array(["2013-01-01", "2013-01-08"], "datetime64[D]"))
    b = windows.WindowIndex(np.array([2], np.int32), np.array([400], np.int32), np.array(["2014-01-01"], "datetime64[D]"))
    c = windows.concat(a, b)
    assert c.series_id.tolist() == [0, 1, 2] and c.series_id.dtype == np.int32 and c.end_date.dtype == np.dtype("datetime64[D]")
    assert len(windows.concat(a, windows.WindowIndex(np.empty(0, np.int32), np.empty(0, np.int32), np.empty(0, "datetime64[D]")))) == 2


def test_masked_mse_still_matches_the_plain_formula_on_clean_inputs():
    g = torch.Generator().manual_seed(0)
    p, t = torch.randn(3, 250, 6, generator=g), torch.randn(3, 250, 6, generator=g)
    m = torch.rand(3, 250, 5, generator=g) < 0.3
    want = ((p[..., :5] - t[..., :5]) ** 2)[m].mean()
    assert float(train.masked_mse(p, t, m)) == pytest.approx(float(want), rel=1e-6)
