"""R25-4: read-only check of what the exact Kish ESS changes in stored gate logs.

    python -m scripts.check_ess_change LOG.parquet [LOG.parquet ...] [--floor 200]

Each log needs the columns effective_n, n_calibration, age_only_fallback and abstained (M2 / M4 arm logs have them). With equal weights the true ESS is
n_calibration (an integer), and the old float formula could land just below it, so the only calls whose flag can change are those with n_calibration equal
to the floor. For every such call the script says whether the stored flag (fallback or abstention) differs from the exact rule `n < floor` and counts every
call within 1e-6 of the floor. Writes only logs/ess_change_<time>.txt; reads the logs, never changes them."""
from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd

import config

NEEDED = ["effective_n", "n_calibration", "age_only_fallback", "abstained"]


def check_logs(paths, floor: int = 200) -> dict:
    rep = dict(files=0, missing=0, calls=0, n_at_floor=0, near_floor=0, differences=0, details=[])
    for p in map(Path, paths):
        if not p.exists():
            rep["missing"] += 1
            rep["details"].append(f"{p}: not found")
            continue
        d = pd.read_parquet(p)
        if any(c not in d.columns for c in NEEDED):
            rep["missing"] += 1
            rep["details"].append(f"{p}: lacks {[c for c in NEEDED if c not in d.columns]}")
            continue
        rep["files"] += 1
        rep["calls"] += len(d)
        at = (d["n_calibration"] == floor) & ((d["effective_n"] - d["n_calibration"]).abs() < 1e-6)     # equal weights only: effective_n == n
        near = (d["effective_n"] - floor).abs() <= 1e-6
        rep["n_at_floor"] += int(at.sum())
        rep["near_floor"] += int(near.sum())
        flag = d["age_only_fallback"].astype(bool) | d["abstained"].astype(bool)
        exact_flag = floor > floor                                    # n == floor: not below the floor, so no flag from the ESS rule
        differs = at & (flag != exact_flag)
        rep["differences"] += int(differs.sum())
        for i in d.index[differs][:20]:
            rep["details"].append(f"{p}: row {i} decision_date {d.loc[i, 'decision_date']}: stored flag {bool(flag[i])}, effective_n {d.loc[i, 'effective_n']!r}")
    return rep


def run(paths, *, log_dir=None, floor: int = 200) -> Path:
    rep = check_logs(paths, floor)
    log_dir = Path(log_dir) if log_dir else Path(config.LOG_DIR) if hasattr(config, "LOG_DIR") else Path("logs")
    log_dir.mkdir(parents=True, exist_ok=True)
    out = log_dir / f"ess_change_{datetime.now():%Y%m%dT%H%M%S}.txt"
    lines = [f"floor {floor}", f"files read {rep['files']}, missing or unusable {rep['missing']}", f"calls {rep['calls']}",
             f"calls with n_calibration == floor: {rep['n_at_floor']}", f"calls within 1e-6 of the floor: {rep['near_floor']}",
             f"stored flags that differ from the exact rule: {rep['differences']}", *rep["details"]]
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("logs", nargs="+")
    ap.add_argument("--floor", type=int, default=200)
    a = ap.parse_args(argv)
    out = run(a.logs, floor=a.floor)
    print(out.read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
