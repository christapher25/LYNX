"""R25-1: read-only check of what the closed-form fsum fit changes in M1's stored v4 results.

    python -m scripts.check_v4_fit_change [--m1-dir data/processed/m1]

For every stored v4 log (log_h<h>_<impact>_v4.parquet) it rebuilds the calibration table from the log's own rows (score, y_net) and the stored
labels (label_end_date, hence matured_at), then recomputes every decision twice: with the old np.polyfit fit and with the new fsum fit. Reports the
number of decisions, the largest |bound difference|, and every flipped `published` flag. Writes only logs/v4_fit_change_<time>.txt. If the logs or
the labels are not stored it says so and recomputes nothing."""
from __future__ import annotations

import argparse
import contextlib
import sys
from datetime import datetime
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

import config
from vanta import m1

_ORIGINAL_FIT = m1.ols_fsum                                  # kept: recompute_log patches m1.ols_fsum while it runs
MIN_CAL = 20                                                  # run_arms' min_cal_v4 default


def new_fit(x, y):
    return _ORIGINAL_FIT(x, y)


def old_fit(x, y):
    """The fit as it was before R25-1 (np.polyfit through LAPACK)."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    if np.ptp(x) > 0:
        slope, icpt = np.polyfit(x, y, 1)
        return float(slope), float(icpt)
    return 0.0, float(y.mean())


def recompute_log(df: pd.DataFrame, sessions, *, fit, q: float = m1.Q, cap: int = m1.CAP) -> pd.DataFrame:
    """df: decision_date, symbol, horizon, score, fill_status, y_net, label_end_date. Returns df with `published` and `bound` per row, every
    decision date walked as run_arms does (calibration = every row, the gate keeps only matured_at <= T)."""
    df = df.reset_index(drop=True)
    cal = pd.DataFrame({"decision_date": df["decision_date"], "symbol": df["symbol"], "horizon": df["horizon"], "score": df["score"],
                        "model_version": m1.MODEL_VERSION, "fold_id": "m1", "is_oos": True, "regime_posterior": [[1 / 3] * 3] * len(df),
                        "hmm_version": "x", "y_net": df["y_net"], "matured_at": m1.matured_at(df["label_end_date"], pd.DatetimeIndex(sessions)),
                        "candidate_filter_version": m1.FILTER_VERSION})
    parts = []
    with mock.patch.object(m1, "ols_fsum", fit):
        for T, g in df.groupby("decision_date"):
            v = m1.v4_gate_reconstruction(g[["symbol", "score"]], cal, T, model_version=m1.MODEL_VERSION,
                                          candidate_filter_version=m1.FILTER_VERSION, q=q, cap=cap, min_cal=MIN_CAL)
            parts.append(g.assign(published=v["published"].to_numpy(), bound=v["bound"].to_numpy()))
    return pd.concat(parts, ignore_index=True) if parts else df.assign(published=False, bound=np.nan)


def _labels(m1_dir: Path, h: int) -> pd.DataFrame | None:
    files = sorted((m1_dir / "labels").glob(f"h{h}_cliff*/*.parquet")) if (m1_dir / "labels").is_dir() else []
    if not files:
        return None
    return pd.concat([pd.read_parquet(f, columns=["symbol", "decision_date", "label_end_date"]) for f in files], ignore_index=True)


def compare(m1_dir, *, sessions=None, old_fit=old_fit) -> dict:
    m1_dir = Path(m1_dir)
    rep = dict(stored_inputs=False, n_decisions=0, n_rows=0, max_abs_bound_diff=0.0, flipped=[], stored_mismatch_old=0, stored_mismatch_new=0, note="")
    logs = sorted(m1_dir.glob("log_h*_*_v4.parquet"))
    if not logs:
        rep["note"] = f"the v4 logs are not stored under {m1_dir}; nothing was recomputed"
        return rep
    if sessions is None:
        from data.trading_calendar import trading_sessions
        sessions = pd.DatetimeIndex(pd.to_datetime(trading_sessions()))
    ok = True
    for f in logs:
        h = int(f.name.split("_")[1][1:])
        lab = _labels(m1_dir, h)
        if lab is None:
            rep["note"] += f"the labels of h{h} are not stored (label_end_date, hence matured_at, is needed); {f.name} was not recomputed. "
            ok = False
            continue
        log = pd.read_parquet(f)
        log["decision_date"] = pd.to_datetime(log["decision_date"])
        lab["decision_date"] = pd.to_datetime(lab["decision_date"])
        df = log.merge(lab, on=["symbol", "decision_date"], how="left")
        old = recompute_log(df, sessions, fit=old_fit).set_index(["decision_date", "symbol"])
        new = recompute_log(df, sessions, fit=new_fit).set_index(["decision_date", "symbol"])
        new = new.reindex(old.index)
        d = (old["bound"] - new["bound"]).abs()
        rep["n_decisions"] += int(df["decision_date"].nunique())
        rep["n_rows"] += int(len(df))
        rep["max_abs_bound_diff"] = max(rep["max_abs_bound_diff"], float(d.max()) if d.notna().any() else 0.0)
        st = log.set_index(["decision_date", "symbol"])["published"].reindex(old.index).astype(bool)
        rep["stored_mismatch_old"] += int((st != old["published"].astype(bool)).sum())
        rep["stored_mismatch_new"] += int((st != new["published"].astype(bool)).sum())
        flips = old["published"].astype(bool) != new["published"].astype(bool)
        for (T, sym) in old.index[flips.to_numpy()]:
            rep["flipped"].append(dict(file=f.name, decision_date=str(pd.Timestamp(T).date()), symbol=sym, horizon=h,
                                       old_published=bool(old.loc[(T, sym), "published"]), new_published=bool(new.loc[(T, sym), "published"]),
                                       old_bound=float(old.loc[(T, sym), "bound"]), new_bound=float(new.loc[(T, sym), "bound"])))
    rep["stored_inputs"] = ok
    return rep


def render(rep: dict, m1_dir) -> str:
    L = [f"v4 fit change check, {datetime.now().isoformat(timespec='seconds')}", f"folder: {m1_dir}",
         f"stored inputs available: {rep['stored_inputs']}", f"decisions: {rep['n_decisions']}  rows: {rep['n_rows']}",
         f"max |bound difference| old vs new: {rep['max_abs_bound_diff']:.3e}", f"flipped published flags: {len(rep['flipped'])}"]
    L += [f"  {f['file']} {f['decision_date']} {f['symbol']}: published {f['old_published']} -> {f['new_published']} "
          f"(bound {f['old_bound']:.6g} -> {f['new_bound']:.6g})" for f in rep["flipped"]]
    L += [f"stored published differs from the old-fit recompute in {rep['stored_mismatch_old']} rows, from the new-fit recompute in "
          f"{rep['stored_mismatch_new']} rows (a nonzero old count means the stored logs came from a different input state)"]
    if rep["note"]:
        L.append("note: " + rep["note"].strip())
    return "\n".join(L) + "\n"


def main(argv=None, *, sessions=None, log_dir=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--m1-dir", default=str(config.PROCESSED_DATA_DIR / "m1"))
    args = ap.parse_args(argv)
    rep = compare(args.m1_dir, sessions=sessions)
    text = render(rep, args.m1_dir)
    out = Path(log_dir) if log_dir else config.LOG_DIR
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"v4_fit_change_{datetime.now().strftime('%Y%m%dT%H%M%S')}.txt"
    path.write_text(text, encoding="utf-8")
    print(text)
    print(f"report: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
