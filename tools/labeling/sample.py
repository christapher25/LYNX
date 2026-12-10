"""
Draws the announcements to label (R27-L0): stratified by category, fixed seed, read-only on data/raw/announcements.

    python tools/labeling/sample.py            # 500 items, 50 of them for a second labeller, into config.LABELING_DIR/items.csv

Same archive and same seed give the same file, byte for byte. An existing sample is never overwritten (labels point at its ids).
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import math
import os
import random
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import config
from tools.labeling import label

SOURCE_COLUMNS = ["PUBLISHED_AT", "TICKER", "ISIN", "COMPANY_NAME", "CATEGORY", "TEXT", "SEQ_ID"]
ITEM_COLUMNS = ["item_id", "published_at", "ticker", "company", "category", "text", "double"]
SEED = 20261210
WARM_UP = 20      # the first items are talked through together (LABELING_GUIDE.md), so none of them is double-labelled
POOLED = "(other categories)"


def load_pool(source: Path) -> pd.DataFrame:
    """One row per distinct text, with a stable id; independent of file and row order."""
    files = sorted(Path(source).glob("announcements_*.parquet"))
    if not files:
        raise ValueError(f"no announcements_*.parquet under {source}")
    df = pd.concat([pd.read_parquet(f, columns=SOURCE_COLUMNS) for f in files], ignore_index=True)
    df = df[df["TEXT"].notna()]
    df = df[df["TEXT"].str.strip() != ""].copy()
    for column in SOURCE_COLUMNS:
        df[column] = df[column].astype(object).where(df[column].notna(), "").astype(str)
    # the id is computed from the row's own content, so it is the same on every machine
    keys = zip(df["PUBLISHED_AT"], df["ISIN"], df["SEQ_ID"], df["CATEGORY"], df["TEXT"])
    df["item_id"] = [hashlib.sha1("|".join(k).encode("utf-8")).hexdigest()[:16] for k in keys]
    return df.sort_values("item_id").drop_duplicates("TEXT").reset_index(drop=True)


def strata(categories: pd.Series, min_stratum: int) -> pd.Series:
    """The category with case and spacing ignored ("General Updates" = "General updates"); small ones are pooled."""
    key = categories.str.split().str.join(" ").str.casefold()
    counts = key.map(key.value_counts())
    return key.where(counts >= min_stratum, POOLED)


def allocate(sizes: dict[str, int], n: int) -> dict[str, int]:
    """n split in proportion to the square root of each stratum's size (largest remainder), never more than it holds."""
    if n > sum(sizes.values()):
        raise ValueError(f"asked for {n} items, only {sum(sizes.values())} distinct texts exist")
    take = dict.fromkeys(sizes, 0)
    left = n
    while left:
        open_ = sorted(k for k in sizes if take[k] < sizes[k])
        total = sum(math.sqrt(sizes[k]) for k in open_)
        shares = {k: left * math.sqrt(sizes[k]) / total for k in open_}
        floors = {k: min(int(shares[k]), sizes[k] - take[k]) for k in open_}
        if not any(floors.values()):
            for k in sorted(open_, key=lambda k: (-shares[k], k))[:left]:
                floors[k] = 1
        for k, v in floors.items():
            take[k] += v
            left -= v
    return take


def draw(pool: pd.DataFrame, n: int, double: int, seed: int, min_stratum: int) -> list[dict]:
    if not 0 <= double <= max(n - WARM_UP, 0):
        raise ValueError(f"--double must be between 0 and --n minus the {WARM_UP} warm-up items")
    pool = pool.assign(stratum=strata(pool["CATEGORY"], min_stratum))
    groups = {name: group["item_id"].tolist() for name, group in pool.groupby("stratum", sort=True)}   # already sorted by item_id
    take = allocate({k: len(v) for k, v in groups.items()}, n)
    chosen = [i for name in sorted(groups) for i in random.Random(f"{seed}:{name}").sample(groups[name], take[name])]
    rng = random.Random(f"{seed}:order")
    rng.shuffle(chosen)
    shared = set(rng.sample(chosen[WARM_UP:], double))
    rows = pool.set_index("item_id").loc[chosen]
    return [{"item_id": i, "published_at": r.PUBLISHED_AT, "ticker": r.TICKER, "company": r.COMPANY_NAME, "category": r.CATEGORY,
             "text": r.TEXT, "double": "yes" if i in shared else "no"} for i, r in zip(chosen, rows.itertuples())]


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("--source", type=Path, default=config.ANNOUNCEMENTS_DIR)
    parser.add_argument("--out", type=Path, default=Path(config.LABELING_DIR) / "items.csv")
    parser.add_argument("--n", type=int, default=500)
    parser.add_argument("--double", type=int, default=50, help="items a second person also labels")
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--min-stratum", type=int, default=2000, help="categories with fewer distinct texts are pooled")
    args = parser.parse_args(argv)
    label.check_out_path(args.out, args.source)
    if args.out.exists():
        raise ValueError(f"{args.out} exists; labels refer to its ids, so it is not overwritten")
    rows = draw(load_pool(args.source), args.n, args.double, args.seed, args.min_stratum)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    tmp = args.out.with_name(args.out.name + ".tmp")      # a crash must not leave half a sample that then blocks a new draw
    try:
        with open(tmp, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=ITEM_COLUMNS)
            writer.writeheader()
            writer.writerows(rows)
            f.flush()
            os.fsync(f.fileno())
        if args.out.exists():
            raise ValueError(f"{args.out} appeared while drawing; it is not overwritten")
        os.replace(tmp, args.out)
    finally:
        tmp.unlink(missing_ok=True)
    print(f"wrote {len(rows)} items ({args.double} marked double) to {args.out}")


if __name__ == "__main__":
    main()
