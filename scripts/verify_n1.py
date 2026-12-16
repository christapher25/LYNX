"""R27-N1: verify index member counts on every session. Read-only on the tables; writes only the report. Exit 1 on any failure.

    python scripts/verify_n1.py [--dir <folder with base.parquet and changes.parquet>] [--out <report.csv>] [--from 2015-01-01]
"""
from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd                                        # noqa: E402

import config                                              # noqa: E402
from constituents.verify import verify, write_report       # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", type=Path, default=Path(config.CONSTITUENTS_DIR))
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--sessions-dir", type=Path, default=Path(config.BHAVCOPY_DIR), help="folder of {YYYY-MM-DD}.parquet files (session calendar)")
    ap.add_argument("--from", dest="start", type=date.fromisoformat, default=date(2015, 1, 1))
    args = ap.parse_args(argv)
    from data.trading_calendar import trading_sessions
    sessions = [s for s in trading_sessions((args.sessions_dir,)) if s >= args.start]
    base = pd.read_parquet(args.dir / "base.parquet")
    changes = pd.read_parquet(args.dir / "changes.parquet")
    failures = verify(base, changes, sessions)
    out = args.out or (args.dir / "verify_report.csv")
    write_report(failures, out)
    print(f"{len(failures)} failing (index, date) pairs over {len(sessions)} sessions; report: {out}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
