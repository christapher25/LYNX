"""
data/sec_names.py

SEC-NAMES: point-in-time company names, built from data/raw/sec_names (data/ingest_sec_names.py). Pure compute, plus a loader and a report.

names_pit: one row per (SYMBOL, SECURITY_NAME, valid_from, valid_to), both ends inclusive, over CONSECUTIVE sessions. A rename closes one
span and opens the next. A session on which the symbol is absent, or for which no file was stored, is a gap: it is never bridged. Sessions are the
trading calendar plus sec_list's own dates, so a day that traded without a stored list is a gap too.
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

from config import KG_DIR, SEC_LIST_DIR, SEC_NAMES_DIR, UNIVERSE_DIR
from data.ingest_sec_list import FIRST_AVAILABLE
from data.ingest_sec_names import session_dates
from data.trading_calendar import DEFAULT_SESSION_DIRS, trading_sessions
from kg.entities import entity_at

COLUMNS = ["SYMBOL", "SECURITY_NAME", "valid_from", "valid_to"]


def _one_name_per_day(rows: pd.DataFrame) -> pd.DataFrame:
    """A symbol listed in several series: the EQ name wins; without an EQ row, differing names are unknown that day."""
    rows = rows.assign(TRADE_DATE=pd.to_datetime(rows["TRADE_DATE"]).dt.normalize(), _not_eq=rows["SERIES"] != "EQ")
    keys = ["SYMBOL", "TRADE_DATE"]
    best = rows[rows["_not_eq"] == rows.groupby(keys)["_not_eq"].transform("min")]
    best = best.drop_duplicates([*keys, "SECURITY_NAME"])
    best = best[~best.duplicated(keys, keep=False)]
    return best[best["SECURITY_NAME"].fillna("") != ""]      # a missing name is a gap, chosen AFTER the series rule: no other series fills it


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


def renames(names_pit: pd.DataFrame, entities: pd.DataFrame | None = None) -> list[tuple[str, str, str, pd.Timestamp]]:
    """(symbol, old name, new name, first session of the new name), oldest first. A gap with the same name on both sides is no rename.
    A span follows the latest earlier span with the same symbol OR the same entity, so each rename is reported once. A company that changed
    its TICKER with its name (ZOMATO -> ETERNAL) is linked only through `entities`, K1's ISIN-keyed table, and shown as "OLD -> NEW";
    the symbol link keeps a rename that came with a new ISIN."""
    def entity(symbol, day):
        return None if entities is None else entity_at(entities, symbol, day)

    by_symbol, by_entity, found = {}, {}, []
    for span in names_pit.sort_values(["valid_from", "SYMBOL"]).itertuples(index=False):
        earlier = [p for p in (by_symbol.get(span.SYMBOL), by_entity.get(entity(span.SYMBOL, span.valid_from))) if p is not None]
        prev = max(earlier, key=lambda p: p.valid_from, default=None)
        if prev is not None and prev.SECURITY_NAME != span.SECURITY_NAME:
            symbol = span.SYMBOL if prev.SYMBOL == span.SYMBOL else f"{prev.SYMBOL} -> {span.SYMBOL}"
            found.append((symbol, prev.SECURITY_NAME, span.SECURITY_NAME, span.valid_from))
        by_symbol[span.SYMBOL] = span
        for day in (span.valid_from, span.valid_to):              # the ISIN may change inside a span
            if (key := entity(span.SYMBOL, day)) is not None:
                by_entity[key] = span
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


def load_names_pit(names_dir: Path = SEC_NAMES_DIR, sec_list_dir: Path = SEC_LIST_DIR,
                   calendar_dirs: Sequence[Path] = DEFAULT_SESSION_DIRS) -> pd.DataFrame:
    files = sorted(Path(names_dir).glob("????-??-??.parquet"))
    if not files:
        raise FileNotFoundError(f"no name files in {names_dir}; run data.ingest_sec_names first")
    rows = pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)
    traded = [d for d in trading_sessions(calendar_dirs) if d >= FIRST_AVAILABLE]
    return build_names_pit(rows, sorted({*traded, *session_dates(sec_list_dir)}))


if __name__ == "__main__":
    names = load_names_pit()
    universe = {int(p.stem): set(pd.read_parquet(p, columns=["SYMBOL"])["SYMBOL"]) for p in sorted(UNIVERSE_DIR.glob("*.parquet"))}
    for year, (have, total) in coverage(names, universe).items():
        logger.info(f"{year}: {have}/{total} universe symbols have a name")
    tables = sorted((KG_DIR / "entities").glob("entities__*.parquet"), key=lambda p: p.stat().st_mtime)
    if not tables:
        logger.warning("no K1 entity table: renames that also changed the ticker (ZOMATO -> ETERNAL) are not linked")
    found = renames(names, pd.read_parquet(tables[-1]) if tables else None)
    logger.info(f"{len(found)} renames")
    for item in found[:10] + [r for r in found if "ETERNAL" in r[0]]:
        logger.info(f"  {item[0]}: {item[1]!r} -> {item[2]!r} on {item[3].date()}")
