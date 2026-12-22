"""K1: build the knowledge-graph entity table and the same_promoter_group edges (versioned, atomic, never overwritten).

    python -m scripts.kg_build_tables --out-dir <folder> --version v1 [--limit 50] [--as-of 2026-03-02] [--names isin_names.csv]

Entities are ordinary shares only; the windows left out are counted by ISIN type in the log. --limit takes the first N ordinary-share ISINs of the symbol master (a trial run); --as-of replays what was known on that date (windows starting later are dropped, later
ends clipped). Reads the bhavcopy symbol master (read-only) and docs/kg/PROMOTER_GROUPS_TEMPLATE.csv. --out-dir is required: nothing is written to a default
place. Log output goes through loguru only."""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

import pandas as pd
from loguru import logger

import config
from data.ist_clock import today_ist
from kg import edges as kg_edges
from kg import entities as kg_entities
from kg import promoter

PROMOTER_FILE = Path(config.PROJECT_ROOT) / "docs" / "kg" / "PROMOTER_GROUPS_TEMPLATE.csv"


def _commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, cwd=str(config.PROJECT_ROOT), timeout=20).stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def main(argv=None, *, master=None, promoter_file=PROMOTER_FILE) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--version", required=True)
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--as-of", default=None)
    ap.add_argument("--names", default=None, help="CSV with columns isin,name (optional; a missing name stays empty)")
    args = ap.parse_args(argv)
    if args.limit is not None and args.limit <= 0:
        logger.error("--limit must be positive")
        return 2
    if master is None:
        from data.entity_resolution import build_symbol_master
        master = build_symbol_master(Path(config.BHAVCOPY_DIR))
    windows = kg_entities.windows_of(master)
    if args.limit:
        keep = set(sorted({w[0] for w in windows if kg_entities.is_ordinary(w[0])})[:args.limit])
        windows = [w for w in windows if w[0] in keep or not kg_entities.is_ordinary(w[0])]          # the others stay, to be counted
    try:
        as_of_day = pd.Timestamp(args.as_of).date() if args.as_of else None
        names = dict(pd.read_csv(args.names, dtype=str, keep_default_na=False)[["isin", "name"]].itertuples(index=False)) if args.names else None
    except (ValueError, OSError, KeyError) as exc:
        logger.error(f"bad --as-of or --names: {exc}")
        return 2
    try:
        left_out: dict = {}
        entities = kg_entities.build_entities(windows, names, as_of_day, left_out)
    except kg_entities.EntityOverlapError as exc:
        logger.error(f"entities refused: {exc}")
        for line in exc.overlaps:
            logger.error(f"  overlap: {line}")
        return 3
    logger.info(f"left out, not ordinary shares: {sum(left_out.values())} window(s)" + "".join(f"; {k}: {v}" for k, v in sorted(left_out.items())))
    edges, report = promoter.load_promoter_groups(promoter_file, code_commit=_commit())
    for line, group, symbol, reason in report["skipped"]:
        logger.info(f"promoter row {line} ({group}/{symbol}) skipped: {reason}")
    out = Path(args.out_dir)
    targets = [out / "entities" / f"entities__{args.version}.parquet", out / "edges" / f"same_promoter_group__{args.version}.parquet"]
    taken = [t for t in targets if t.exists()]
    if taken:                                                              # both or neither: never a half-written version
        raise FileExistsError(f"{taken[0]} exists: a rebuild must use a new version")
    p1 = kg_entities.write_entities(entities, out, args.version)
    # the sidecar: the data is the hand-verified CSV as it is today
    p2 = kg_edges.write_edges(edges, "same_promoter_group", out, args.version, data_through=today_ist(), code_commit=_commit(),
                              history_fingerprint="not price data")
    multi = int((entities.groupby("entity_id")["symbol"].nunique() > 1).sum()) if len(entities) else 0
    logger.info(f"entities: {len(entities)} span(s), {entities['entity_id'].nunique() if len(entities) else 0} entit(ies), {multi} with more than one symbol -> {p1.name}")
    logger.info(f"same_promoter_group: {report['edges']} edge(s) from {report['used_rows']} verified row(s) of {report['rows']}" + (" (0 edges: no verified rows yet)" if not report["edges"] else "") + f" -> {p2.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
