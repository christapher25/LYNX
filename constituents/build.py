"""N1 base snapshot by reverse reconstruction (owner/LEAD decision 2026-12-16): base(as_of) = today's official list with every announced change
visible after as_of undone, newest first. Every undone change is reported; a change that cannot be undone (it would add a member that is already
there, or remove one that is not) is listed as a conflict and skipped, never repaired: the verifier then shows the failing dates and that stands.
"""
from __future__ import annotations

import csv
import hashlib
import io
from datetime import date

import pandas as pd

from constituents.reconstruct import events
from constituents.schema import BASE_COLUMNS, INDEX_COUNTS


def read_official_list(raw: bytes) -> list[dict]:
    """Rows of an ind_<index>list.csv (Company Name, Industry, Symbol, Series, ISIN Code), each with its verbatim CSV line as the quote."""
    text = raw.decode("utf-8-sig")
    lines = text.splitlines()
    rdr = csv.DictReader(io.StringIO(text))
    need = {"Company Name", "Symbol", "ISIN Code"}
    if not need <= set(rdr.fieldnames or ()):
        raise ValueError(f"official list lacks columns {sorted(need - set(rdr.fieldnames or ()))}")
    out = []
    for n, r in enumerate(rdr, start=1):
        out.append({"symbol": r["Symbol"].strip(), "isin": r["ISIN Code"].strip(), "company": r["Company Name"].strip(), "quote": lines[n]})
    if any(not r["isin"] for r in out):
        raise ValueError("official list has a row with a blank ISIN")
    if len({r["isin"] for r in out}) != len(out):
        raise ValueError("duplicate ISIN in an official list")
    return out


def sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def build_base(today: dict[str, dict], changes: pd.DataFrame, as_of: date) -> tuple[pd.DataFrame, dict]:
    """today: {index: {"rows": read_official_list(..), "url": str, "fetched_at": str, "sha256": str}}.
    Returns (base rows in BASE_COLUMNS, report {"undone": [...], "conflicts": [...], "counts": {index: n}})."""
    base_rows, undone, conflicts, counts = [], [], [], {}
    for index in INDEX_COUNTS:
        if index not in today:
            raise ValueError(f"no official list for {index}")
        t = today[index]
        members = {r["isin"]: r for r in t["rows"]}
        ch = changes[changes["index"] == index]
        src = {(str(c.isin), pd.Timestamp(c.effective_date).date(), c.action): c for c in ch.itertuples(index=False)}
        for vis, eff, kind, isin in reversed([e for e in events(ch) if e[0] > as_of]):          # newest first
            if kind == 1:                                              # an add is undone by removing the member
                if isin in members:
                    del members[isin]
                    undone.append((index, str(eff), "add", isin))
                else:
                    conflicts.append((index, str(eff), "add", isin, "not a member to undo"))
            else:                                                      # a remove is undone by putting the member back
                if isin in members:
                    conflicts.append((index, str(eff), "remove", isin, "already a member"))
                else:
                    c = src[(isin, eff, "remove")]                         # the removal's own document: its URL and verbatim quote
                    members[isin] = {"symbol": c.symbol, "isin": isin, "company": "", "quote": c.quote, "url": c.source_url}
                    undone.append((index, str(eff), "remove", isin))
        counts[index] = len(members)
        for isin, r in sorted(members.items()):
            base_rows.append((index, as_of.isoformat(), r["symbol"], isin, r.get("url", t["url"]), r["quote"]))
    return pd.DataFrame(base_rows, columns=BASE_COLUMNS), {"undone": undone, "conflicts": conflicts, "counts": counts}
