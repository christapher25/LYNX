"""R27-K2: build same_sector and corr_knn edge files. Read-only on data/; writes only under --out-dir (default config.KG_DIR),
a new versioned file each run. DEV-B checks only with --limit; LEAD runs the real month.

    python scripts/kg_build_edges.py --limit 50 --out-dir <scratch> [--start 2025-01-01] [--types same_sector corr_knn] --entities <entities parquet>
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd                                        # noqa: E402
import pyarrow.parquet as pq                               # noqa: E402

import config                                              # noqa: E402
from data.ist_clock import now_ist, today_ist                # noqa: E402
from kg import edges as E                                  # noqa: E402


def _commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=20,
                              cwd=Path(__file__).resolve().parents[1]).stdout.strip() or "unknown"
    except Exception:
        return "unknown"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None, help="symbols (testing only)")
    ap.add_argument("--start", type=date.fromisoformat, default=date(2025, 1, 1), help="first corr_knn month")
    ap.add_argument("--types", nargs="+", default=["same_sector", "corr_knn"], choices=["same_sector", "corr_knn"])
    ap.add_argument("--out-dir", type=Path, default=None)
    ap.add_argument("--entities", type=Path, required=True, help="K1's entities__<version>.parquet: the ISIN of each edge end comes from it")
    args = ap.parse_args(argv)
    entities = pd.read_parquet(args.entities)
    from data.trading_calendar import trading_sessions
    sessions = trading_sessions((config.BHAVCOPY_DIR,))
    out_dir = Path(args.out_dir or config.KG_DIR)
    version = now_ist().strftime("%Y%m%d_%H%M%S")
    commit = _commit()
    uni = {}
    for y in range(2010, today_ist().year + 1):
        f = Path(config.UNIVERSE_DIR) / f"{y}.parquet"
        if f.exists():
            uni[y] = set(pq.read_table(f, columns=["SYMBOL"]).column(0).to_pylist())
    keep = None
    if args.limit:
        keep = set(sorted(set().union(*uni.values()))[: args.limit])
        uni = {y: s & keep for y, s in uni.items()}
    frames = []
    for f in sorted(Path(config.ANNOUNCEMENTS_DIR).glob("*.parquet")):
        t = pq.read_table(f, columns=["PUBLISHED_AT", "TICKER", "INDUSTRY"]).to_pandas()
        t = t[t["TICKER"].notna()]
        if keep is not None:
            t = t[t["TICKER"].isin(keep)]
        frames.append(t)
    a = pd.concat(frames, ignore_index=True).rename(columns={"TICKER": "company", "PUBLISHED_AT": "published_at", "INDUSTRY": "industry"})
    sm = E.load_sector_map(Path(__file__).resolve().parents[1] / "kg" / "sector_map.csv")
    if "same_sector" in args.types:
        ed, blank = E.attach_isins(E.same_sector_edges(a, sessions, sm, code_commit=commit), entities)
        p = E.write_edges(ed, "same_sector", out_dir, version, data_through=pd.to_datetime(a["published_at"]).max().date(), code_commit=commit,
                          history_fingerprint="not price data")
        print(f"same_sector: {len(ed)} edges, {a.company.nunique()} companies with announcements, {blank} ISIN cell(s) blank -> {p}")
    if "corr_knn" in args.types:
        syms = sorted(set().union(*uni.values()))
        cols = {}
        for s in syms:
            f = Path(config.ADJUSTED_PRICES_DIR) / f"{s}.parquet"
            if f.exists():
                d = pq.read_table(f, columns=["DATE", "ADJ_CLOSE"]).to_pandas()
                d["DATE"] = pd.to_datetime(d["DATE"]).dt.date
                cols[s] = d.drop_duplicates("DATE").set_index("DATE")["ADJ_CLOSE"]
        close = pd.DataFrame(cols).reindex(sessions)
        excluded: dict = {}
        spans = E.sector_spans(a, sessions, sm)                      # A1.2: same-known-sector pairs are excluded before the top 8
        ed = E.corr_knn_edges(E.log_returns(close), sessions, uni, code_commit=commit, start=args.start, spans=spans, excluded=excluded)
        ed, blank = E.attach_isins(ed, entities)
        through = close.dropna(how="all").index.max()                  # the sidecar: what these edges were computed from
        side = {}
        try:
            raw = E.read_raw(config.ADJUSTED_PRICES_DIR)
        except (KeyError, ValueError) as exc:          # fail closed: no sidecar, so the fold driver refuses the file
            print(f"corr_knn: NO SIDECAR, the adjusted files lack the raw columns ({str(exc).splitlines()[0]}); the fold driver will refuse this file")
        else:
            history = E.history_fingerprint(raw, E.read_actions(config.CORPORATE_ACTIONS_DIR), through + pd.Timedelta(days=1).to_pytimedelta())
            side = {"data_through": through, "code_commit": commit, "history_fingerprint": history}
        p = E.write_edges(ed, "corr_knn", out_dir, version, **side)
        months = ed["valid_from"].nunique() if len(ed) else 0
        print(f"corr_knn: {len(ed)} edges over {months} months, {len(cols)} symbols with prices, {blank} ISIN cell(s) blank -> {p}")
        for T, n_ex in sorted(excluded.items()):
            print(f"  {T}: {n_ex} same-sector ordered pairs excluded")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
