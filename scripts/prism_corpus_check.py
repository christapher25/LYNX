"""R27-P1: PRISM corpus dry check. Prints series, rows and eligible windows per fold from the window index only
(no window is materialised). Read-only; writes nothing. Use --limit N (series per corpus) off the main checkout.

    python scripts/prism_corpus_check.py --limit 50 [--corpora nse us indices]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np                                       # noqa: E402

from prism import corpus, windows                        # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None, help="series per corpus (omit for the full corpus; LEAD only)")
    ap.add_argument("--corpora", nargs="+", default=["nse", "us", "indices"], choices=["nse", "us", "indices"])
    args = ap.parse_args(argv)
    from data.trading_calendar import trading_sessions
    from config import BHAVCOPY_DIR
    sessions = trading_sessions((BHAVCOPY_DIR,))
    loaders = {"nse": corpus.load_nse, "us": corpus.load_us, "indices": corpus.load_indices}
    folds = [*windows.TEST_YEARS, 2027]
    print(f"{'corpus':8} {'series':>7} {'rows':>10} {'windows':>10} | " + " ".join(f"{y:>9}" for y in folds))
    totals = np.zeros(len(folds), np.int64)
    for name in args.corpora:
        try:
            series = loaders[name](args.limit)
        except RuntimeError as e:
            print(f"{name}: skipped: {e}")
            continue
        idx = windows.build_index(series)
        counts = [len(windows.eligible(idx, windows.fold_cutoff(y, sessions))) for y in folds]
        totals += counts
        print(f"{name:8} {len(series):7d} {sum(len(s.dates) for s in series):10d} {len(idx):10d} | "
              + " ".join(f"{c:9d}" for c in counts))
    print(f"{'total':8} {'':7} {'':10} {'':10} | " + " ".join(f"{c:9d}" for c in totals))
    print("fold cutoffs: " + ", ".join(f"{y}:{windows.fold_cutoff(y, sessions)}" for y in folds))
    try:
        import psutil
        print(f"peak working set: {psutil.Process().memory_info().peak_wset / 2**20:.0f} MiB")
    except (ImportError, AttributeError):
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
