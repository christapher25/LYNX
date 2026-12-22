"""K1 entities: one row per (ISIN, symbol) validity span from the ISIN bridge's symbol master (KG_DESIGN section 2).

entity_id is `NSE:<ISIN>` (the ISIN is the stable key, a ticker is not). A span is [valid_from, valid_to): valid_from is the symbol's first session, valid_to
is EXCLUSIVE (the day after its last session) and None while the symbol is still trading at the master's latest session. Two rules keep it honest:
  * a symbol that maps to two ISINs on overlapping dates, or an ISIN with two symbols on overlapping dates, FAILS loudly (listed), never resolved by guessing;
  * `entity_at` / `symbol_at` answer None outside every span, never the nearest one.
Entities are ORDINARY SHARES only (ISIN `INE` + 4 characters + `01` + 3 digits): NSE lists bonds, preference shares, IN9 shares, funds and government
paper under the same symbols. What is left out is counted by ISIN type and logged by the build job; a symbol with no ordinary-share ISIN has no entity.
The name column is filled only from an explicit {isin: name} map: the bridge holds no names, and a missing name stays None."""
from __future__ import annotations

import os
import re
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from kg.edges import as_of

ENTITY_COLUMNS = ["entity_id", "symbol", "name", "valid_from", "valid_to", "source"]
SOURCE = "isin_bridge"
ORDINARY_ISIN = re.compile(r"INE[A-Z0-9]{4}01\d{3}")


def is_ordinary(isin: str) -> bool:
    return ORDINARY_ISIN.fullmatch(isin) is not None


def _isin_type(isin: str) -> str:
    """The label a left-out window is counted under: "INE type 07", "IN9", "INF", ... or "malformed"."""
    if len(isin) != 12:
        return "malformed"
    return f"INE type {isin[7:9]}" if isin.startswith("INE") else isin[:3]


class EntityOverlapError(ValueError):
    """Overlapping validity spans for one symbol or one ISIN. `.overlaps` lists them."""

    def __init__(self, overlaps):
        self.overlaps = overlaps
        super().__init__(f"{len(overlaps)} overlapping span(s): " + "; ".join(overlaps[:5]) + (" ..." if len(overlaps) > 5 else ""))


def windows_of(master):
    """(isin, symbol, first, last) for every window of a SymbolMaster (data/entity_resolution.py)."""
    by_isin = getattr(master, "_by_isin", None)
    if by_isin is None:
        raise TypeError("the master has no ISIN windows")
    return [(isin, sym, first, last) for isin, ws in by_isin.items() for sym, first, last in ws]


def build_entities(windows, names: dict | None = None, as_of_day: date | None = None, left_out: dict | None = None) -> pd.DataFrame:
    """windows: iterable of (isin, symbol, first_session, last_session), last inclusive. `as_of_day` replays what was known then: windows that start after it
    are dropped and later ends are clipped to it (so the tables built from truncated inputs equal the full tables on every date up to it).
    Only ordinary-share windows become entities; `left_out`, if given, is filled with {ISIN type: number of windows left out}."""
    rows = []
    for isin, sym, first, last in windows:
        first, last = pd.Timestamp(first).date(), pd.Timestamp(last).date()
        if as_of_day is not None:
            if first > as_of_day:
                continue
            last = min(last, as_of_day)
        if last < first:
            raise ValueError(f"window of {sym}/{isin} ends before it starts")
        rows.append((isin, sym, first, last))
    rows = list(dict.fromkeys(rows))                                # the same window listed twice is one span
    latest = max((last for _, _, _, last in rows), default=None)   # the master's latest session, over EVERY security, not only the kept ones
    if left_out is not None:
        for isin, *_ in rows:
            if not is_ordinary(isin):
                left_out[_isin_type(isin)] = left_out.get(_isin_type(isin), 0) + 1
    rows = [r for r in rows if is_ordinary(r[0])]
    if not rows:
        return pd.DataFrame({c: pd.Series(dtype="object") for c in ENTITY_COLUMNS})
    names = names or {}
    out = [{"entity_id": f"NSE:{isin}", "symbol": sym, "name": names.get(isin), "valid_from": pd.Timestamp(first),
            "valid_to": pd.NaT if last == latest else pd.Timestamp(last + timedelta(days=1)), "source": SOURCE}
           for isin, sym, first, last in rows]
    df = pd.DataFrame(out, columns=ENTITY_COLUMNS).astype({"valid_from": "datetime64[ns]", "valid_to": "datetime64[ns]"}).sort_values(["entity_id", "symbol", "valid_from"], kind="stable").reset_index(drop=True)
    check_overlaps(df)
    return df


def check_overlaps(df: pd.DataFrame) -> None:
    """Fail when one symbol maps to two ISINs, or one ISIN to two symbols, on overlapping dates (valid_to exclusive, open = never ends)."""
    found = []
    for key, other, label in (("symbol", "entity_id", "symbol {k} is {a} and {b}"), ("entity_id", "symbol", "{k} has symbols {a} and {b}")):
        for k, g in df.groupby(key, sort=True):
            g = g.sort_values("valid_from", kind="stable")
            reach, holder = None, None                            # the furthest end seen so far (None = open) and whose it is
            for r in g.itertuples(index=False):
                if holder is not None and getattr(r, other) != holder and (reach is None or r.valid_from < reach):
                    found.append(label.format(k=k, a=holder, b=getattr(r, other)) + f" on {r.valid_from.date()}")
                end = None if pd.isna(r.valid_to) else r.valid_to
                if holder is None or reach is not None and (end is None or end > reach):
                    reach, holder = end, getattr(r, other)
    if found:
        raise EntityOverlapError(sorted(set(found)))


def entity_at(entities: pd.DataFrame, symbol: str, day) -> str | None:
    """The entity_id the symbol meant on `day`, or None when no span contains the day (never the nearest span)."""
    hit = as_of(entities[entities["symbol"] == symbol], day)
    if hit.empty:
        return None
    ids = sorted(set(hit["entity_id"]))
    if len(ids) > 1:
        raise EntityOverlapError([f"symbol {symbol} maps to {ids} on {pd.Timestamp(day).date()}"])
    return ids[0]


def symbol_at(entities: pd.DataFrame, entity_id: str, day) -> str | None:
    hit = as_of(entities[entities["entity_id"] == entity_id], day)
    if hit.empty:
        return None
    syms = sorted(set(hit["symbol"]))
    if len(syms) > 1:
        raise EntityOverlapError([f"{entity_id} has symbols {syms} on {pd.Timestamp(day).date()}"])
    return syms[0]


def write_entities(df: pd.DataFrame, kg_dir, version: str) -> Path:
    """Atomic, versioned: <kg_dir>/entities/entities__<version>.parquet, never overwriting an existing file."""
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", version) or ".." in version:
        raise ValueError(f"version {version!r} must be a plain name (letters, digits, _ . -)")
    out_dir = Path(kg_dir) / "entities"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"entities__{version}.parquet"
    if path.exists():
        raise FileExistsError(f"{path} exists: a rebuild must use a new version")
    tmp = path.with_suffix(".parquet.tmp")
    df.to_parquet(tmp, index=False)
    os.replace(tmp, path)
    return path
