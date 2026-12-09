"""R25-1: scripts/check_v4_fit_change.py recomputes every stored M1 v4 decision with the old (np.polyfit) and the new (fsum) fit, read-only,
and reports the decision count, the largest |bound difference| and every flipped `published` flag. Synthetic stored files only."""
import importlib.util
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


K = _load("r25_check_fit", "scripts/check_v4_fit_change.py")


def stored(tmp_path, n_weeks=70, n_sym=15, seed=5):
    """A tiny M1 folder: a v4 log (published, bound) and per-symbol labels (label_end_date), as run_m1 stores them."""
    rng = np.random.default_rng(seed)
    d = tmp_path / "m1"
    (d / "labels" / "h20_cliff200_ks1.5_kt1.5").mkdir(parents=True)
    dates = pd.bdate_range("2024-01-05", periods=n_weeks * 5)[::5]
    rows = []
    for T in dates:
        for k in range(n_sym):
            rows.append(dict(decision_date=T, symbol=f"S{k}", horizon=20, score=float(rng.normal()), fill_status="FILLED", y_net=float(rng.normal(0, 0.05)),
                             label_end_date=T + pd.Timedelta(days=28)))
    df = pd.DataFrame(rows)
    sessions = pd.bdate_range("2023-12-01", "2026-12-31")
    for sym, g in df.groupby("symbol"):
        g[["symbol", "decision_date", "horizon", "label_end_date", "y_net", "fill_status"]].to_parquet(d / "labels" / "h20_cliff200_ks1.5_kt1.5" / f"{sym}_x.parquet")
    log = K.recompute_log(df, sessions, fit=K.new_fit)                          # the stored log is whatever the pipeline wrote: use the new fit
    log[["decision_date", "symbol", "horizon", "score", "fill_status", "y_net", "published", "bound"]].assign(arm="v4").to_parquet(d / "log_h20_floor_v4.parquet")
    return d, sessions


def test_the_report_counts_decisions_and_finds_no_flip_when_both_fits_agree(tmp_path):
    d, sessions = stored(tmp_path)
    rep = K.compare(d, sessions=sessions)
    assert rep["n_decisions"] == 70 and rep["n_rows"] == 70 * 15
    assert rep["max_abs_bound_diff"] < 1e-9 and rep["flipped"] == []
    assert rep["stored_inputs"] is True


def test_a_flipped_published_flag_is_listed(tmp_path):
    d, sessions = stored(tmp_path)

    def shifted(x, y):                                                                # an "old fit" that differs from the new one
        s, i = K.new_fit(x, y)
        return s + 0.05, i                                                     # (an intercept shift cancels out of the bound)
    rep = K.compare(d, sessions=sessions, old_fit=shifted)
    assert rep["max_abs_bound_diff"] > 0.01 and len(rep["flipped"]) > 0
    f = rep["flipped"][0]
    assert {"decision_date", "symbol", "horizon", "old_published", "new_published", "old_bound", "new_bound"} <= set(f)
    assert all(x["old_published"] != x["new_published"] for x in rep["flipped"])


def test_missing_inputs_are_reported_not_invented(tmp_path):
    (tmp_path / "m1").mkdir()
    rep = K.compare(tmp_path / "m1", sessions=pd.bdate_range("2024-01-01", "2024-12-31"))
    assert rep["stored_inputs"] is False and rep["n_decisions"] == 0 and "not stored" in rep["note"]
    d, sessions = stored(tmp_path / "b")
    for f in (d / "labels" / "h20_cliff200_ks1.5_kt1.5").glob("*.parquet"):
        f.unlink()
    rep = K.compare(d, sessions=sessions)
    assert rep["stored_inputs"] is False and "labels" in rep["note"]


def test_it_writes_only_under_the_log_dir_and_never_into_the_m1_folder(tmp_path):
    d, sessions = stored(tmp_path)
    before = {p: p.read_bytes() for p in d.rglob("*") if p.is_file()}
    out = tmp_path / "logs"
    code = K.main(["--m1-dir", str(d)], sessions=sessions, log_dir=out)
    assert code == 0 and {p: p.read_bytes() for p in d.rglob("*") if p.is_file()} == before
    files = list(out.glob("v4_fit_change_*.txt"))
    assert len(files) == 1 and "decisions" in files[0].read_text(encoding="utf-8")
