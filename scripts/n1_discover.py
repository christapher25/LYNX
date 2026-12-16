"""R27-N1 discovery: list candidate index-change documents on the approved hosts for a SHORT range (DEV probe; the full crawl is LEAD's job).

    python scripts/n1_discover.py --from 2020-03-01 --to 2020-03-31 [--out candidates.csv]
"""
from __future__ import annotations

import argparse
import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd                                         # noqa: E402

from constituents import discover, fetch                    # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="start", type=date.fromisoformat, required=True)
    ap.add_argument("--to", dest="end", type=date.fromisoformat, required=True)
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args(argv)
    if (args.end - args.start).days > discover.MAX_DAYS_SHORT:
        print(f"range longer than {discover.MAX_DAYS_SHORT} days: a full crawl is a run_job job started by LEAD", file=sys.stderr)
        return 2
    session = fetch.make_session()
    raw = fetch.get(session, discover.feed_url(args.start, args.end))
    rows = discover.in_range(discover.parse_feed(raw), args.start, args.end)
    df = pd.DataFrame(rows, columns=["date", "department", "subject", "url", "filename"])
    print(df.to_string(index=False) if len(df) else "no candidate documents in this range")
    if args.out:
        df.to_csv(args.out, index=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
