"""
data/sec_names.py

SEC-NAMES: point-in-time company names, built from data/raw/sec_names (data/ingest_sec_names.py). Pure compute, plus a loader and a report.

names_pit: one row per (SYMBOL, SECURITY_NAME, valid_from, valid_to), both ends inclusive, over CONSECUTIVE sessions. A rename closes one
span and opens the next. A session on which the symbol is absent, or for which no file was stored, is a gap: it is never bridged.
name_at returns None wherever there is no observed name. It never falls back to today's name.

There is no source before 2019-12-30, so every earlier date is None. Survivorship caveat: names before that date are unknown, including
those of companies delisted earlier; anything that needs a name then (masking, K1) must treat it as unknown, not borrow a later one.

    python -m data.sec_names          # coverage of universe symbols by year, and the renames found
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Collection, Mapping, Sequence

import pandas as pd
from loguru import logger

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import SEC_LIST_DIR, UNIVERSE_DIR
from data.ingest_sec_list import FIRST_AVAILABLE
from data.ingest_sec_names import SEC_NAMES_DIR, session_dates

COLUMNS = ["SYMBOL", "SECURITY_NAME", "valid_from", "valid_to"]


def _one_name_per_day(rows: pd.DataFrame) -> pd.DataFrame:
    """A symbol listed in several series: the EQ name wins; without an EQ row, differing names are unknown that day."""
    rows = rows.assign(TRADE_DATE=pd.to_datetime(rows["TRADE_DATE"]).dt.normalize(), _not_eq=rows["SERIES"] != "EQ")
    keys = ["SYMBOL", "TRADE_DATE"]
    best = rows[rows["_not_eq"] == rows.groupby(keys)["_not_eq"].transform("min")]
    best = best.drop_duplicates([*keys, "SECURITY_NAME"])
    return best[~best.duplicated(keys, keep=False)]


def build_names_pit(rows: pd.DataFrame, sessions: Sequence) -> pd.DataFrame:
    """rows: {SYMBOL, SERIES, SECURITY_NAME, TRADE_DATE}; sessions: every session, so that a missing one is seen as a gap."""
    order = {d: i for i, d in enumerate(sorted(pd.Timestamp(s).normalize() for s in sessions))}
    daily = _one_name_per_day(rows).sort_values(["SYMBOL", "TRADE_DATE"])
    position = daily["TRADE_DATE"].map(order)
    if position.isna().any():
        raise ValueError(f"names dated outside the session list: {sorted(daily.loc[position.isna(), 'TRADE_DATE'].astype(str).unique())[:5]}")
    new_span = ((daily["SYMBOL"] != daily["SYMBOL"].shift()) | (daily["SECURITY_NAME"] != daily["SECURITY_NAME"].shift())
                | (position != position.shift() + 1))
    out = daily.groupby(new_span.cumsum(), sort=False).agg(SYMBOL=("SYMBOL", "first"), SECURITY_NAME=("SECURITY_NAME", "first"),
                                                           valid_from=("TRADE_DATE", "min"), valid_to=("TRADE_DATE", "max"))
    return out.reset_index(drop=True)[COLUMNS]


def name_at(names_pit: pd.DataFrame, symbol: str, day) -> str | None:
    """The name observed for `symbol` on `day`, or None."""
    day = pd.Timestamp(day).normalize()
    if day < pd.Timestamp(FIRST_AVAILABLE):
        return None
    hit = names_pit[(names_pit["SYMBOL"] == symbol) & (names_pit["valid_from"] <= day) & (names_pit["valid_to"] >= day)]
    return None if hit.empty else str(hit["SECURITY_NAME"].iloc[0])


def renames(names_pit: pd.DataFrame) -> list[tuple[str, str, str, pd.Timestamp]]:
    """(symbol, old name, new name, first session of the new name), oldest first. A gap with the same name on both sides is no rename."""
    ordered = names_pit.sort_values(["SYMBOL", "valid_from"])
    previous = ordered.groupby("SYMBOL")["SECURITY_NAME"].shift()
    changed = ordered[previous.notna() & (previous != ordered["SECURITY_NAME"])]
    found = [(r.SYMBOL, previous[r.Index], r.SECURITY_NAME, r.valid_from) for r in changed.itertuples()]
    return sorted(found, key=lambda x: (x[3], x[0]))


def coverage(names_pit: pd.DataFrame, universe: Mapping[int, Collection[str]]) -> dict[int, tuple[int, int]]:
    """{year from 2020: (universe symbols with a name in that year, universe size)}."""
    out = {}
    for year, symbols in sorted(universe.items()):
        if year < 2020:
            continue
        in_year = names_pit[(names_pit["valid_from"] <= pd.Timestamp(year, 12, 31)) & (names_pit["valid_to"] >= pd.Timestamp(year, 1, 1))]
        out[year] = (len(set(symbols) & set(in_year["SYMBOL"])), len(set(symbols)))
    return out


def load_names_pit(names_dir: Path = SEC_NAMES_DIR, sec_list_dir: Path = SEC_LIST_DIR) -> pd.DataFrame:
    files = sorted(Path(names_dir).glob("????-??-??.parquet"))
    if not files:
        raise FileNotFoundError(f"no name files in {names_dir}; run data.ingest_sec_names first")
    rows = pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)
    return build_names_pit(rows, session_dates(sec_list_dir))


if __name__ == "__main__":
    names = load_names_pit()
    universe = {int(p.stem): set(pd.read_parquet(p, columns=["SYMBOL"])["SYMBOL"]) for p in sorted(UNIVERSE_DIR.glob("*.parquet"))}
    for year, (have, total) in coverage(names, universe).items():
        logger.info(f"{year}: {have}/{total} universe symbols have a name")
    found = renames(names)
    logger.info(f"{len(found)} renames")
    for item in found[:10] + [r for r in found if r[0] in ("ZOMATO", "ETERNAL")]:
        logger.info(f"  {item[0]}: {item[1]!r} -> {item[2]!r} on {item[3].date()}")
