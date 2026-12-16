"""N1: attach ISINs to parsed change rows. The notices give company and symbol only.

A symbol is resolved from the bhavcopy on the change's effective date: the ISIN(s) that symbol carried on the sessions around it. Nothing is
guessed: no span covering the date, or two different ISINs for one symbol on that date, is an error that lists EVERY such row (not just the first).
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd


class IsinError(ValueError):
    pass


def isin_spans(bhavcopy_dir, start: date | None = None, end: date | None = None) -> pd.DataFrame:
    """Per (symbol, isin): first and last session it appears in the bhavcopy (files named YYYY-MM-DD.parquet). Read-only."""
    import pyarrow.parquet as pq
    rows = []
    for f in sorted(Path(bhavcopy_dir).glob("*.parquet")):
        try:
            d = date.fromisoformat(f.stem)
        except ValueError:
            continue
        if (start and d < start) or (end and d > end):
            continue
        t = pq.read_table(f, columns=["SYMBOL", "ISIN"]).to_pandas().dropna().drop_duplicates()
        t["d"] = d
        rows.append(t)
    if not rows:
        raise IsinError(f"no bhavcopy files in {bhavcopy_dir} for the requested range")
    a = pd.concat(rows, ignore_index=True)
    g = a.groupby(["SYMBOL", "ISIN"])["d"].agg(["min", "max"]).reset_index()
    return g.rename(columns={"SYMBOL": "symbol", "ISIN": "isin", "min": "first_date", "max": "last_date"})


def attach_isin(rows: list[dict], spans: pd.DataFrame) -> list[dict]:
    """Copies of `rows` with `isin` filled. Raises IsinError listing every row that has none or more than one."""
    out, bad = [], []
    for r in rows:
        eff = pd.Timestamp(r["effective_date"]).date()
        s = spans[(spans["symbol"] == r["symbol"]) & (spans["first_date"] <= eff) & (spans["last_date"] >= eff)]
        isins = sorted(set(s["isin"]))
        if len(isins) != 1:
            bad.append((r["index"], r["symbol"], eff, "no ISIN covers this date" if not isins else f"ambiguous: {isins}"))
            continue
        out.append({**r, "isin": isins[0]})
    if bad:
        raise IsinError("unresolved symbols (nothing guessed): " + "; ".join(f"{i} {s} {d}: {why}" for i, s, d, why in bad))
    return out
