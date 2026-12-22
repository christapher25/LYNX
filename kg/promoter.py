"""K1 same_promoter_group loader (KG_DESIGN section 3, O-2) from docs/kg/PROMOTER_GROUPS_TEMPLATE.csv.

A row makes edges only when it is verified in the sense of PROMOTER_GROUPS_GUIDE.md: verified = true, a parsable verified_on date, a verified_by who is
not the person who filled it (nobody verifies their own row; an agent never verifies). Every other row is listed with its reason and changes nothing.
valid_from empty means the start is unknown: the row is used only from its verified_on date, never backdated (O-2). valid_to is the day the company left,
EXCLUSIVE. Pairs inside one group become undirected edges (src < dst by symbol) carrying both ISINs. The file as committed has no real rows: 0 edges."""
from __future__ import annotations

import re
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from kg.edges import EDGE_COLUMNS, _empty
from kg.entities import is_ordinary

PROMOTER_EDGE_COLUMNS = EDGE_COLUMNS
_ISIN = re.compile(r"IN[A-Z0-9]{10}")
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _date(text: str):
    """None for an empty cell, a Timestamp for a strict YYYY-MM-DD, else "bad". No other format is guessed (03/04/2026 is 4 March or 3 April), and a time
    or a timezone is not a date."""
    text = text.strip()
    if not text:
        return None
    if not _ISO_DATE.fullmatch(text):
        return "bad"
    try:
        return pd.Timestamp(datetime.strptime(text, "%Y-%m-%d"))
    except ValueError:
        return "bad"


def load_promoter_groups(path, built_at=None, code_commit: str = "unknown") -> tuple[pd.DataFrame, dict]:
    """(edges, report). report: rows, used_rows, edges, skipped [(csv line, group, symbol, reason)], groups."""
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    built_at = built_at or datetime.now(timezone.utc).isoformat()
    skipped, used = [], []
    for line, r in enumerate(df.to_dict("records"), start=2):
        who = (line, r["group"], r["symbol"])
        if r["group"].startswith("EXAMPLE"):
            skipped.append((*who, "example row"))
            continue
        if r["verified"].strip().lower() != "true":
            skipped.append((*who, "not verified"))
            continue
        v_on = _date(r["verified_on"])
        if v_on is None or isinstance(v_on, str):
            skipped.append((*who, "verified without a valid verified_on date"))
            continue
        if not r["filled_by"].strip():
            skipped.append((*who, "filled_by is empty"))
            continue
        if not r["verified_by"].strip() or r["verified_by"].strip().lower() == r["filled_by"].strip().lower() or r["verified_by"].strip().upper() == "AGENT":
            skipped.append((*who, "verified_by is empty, the filler or an agent"))
            continue
        if not r["symbol"].strip() or not _ISIN.fullmatch(r["isin"].strip()):
            skipped.append((*who, "symbol empty or ISIN malformed"))
            continue
        if not is_ordinary(r["isin"].strip()):                             # a bond, preference or IN9 ISIN has no entity (K1)
            skipped.append((*who, "ISIN is not an ordinary share"))
            continue
        if not r["source_url"].strip() or not r["evidence_quote"].strip():
            skipped.append((*who, "no source URL or evidence quote"))
            continue
        f, t = _date(r["valid_from"]), _date(r["valid_to"])
        if f == "bad" or t == "bad":
            skipped.append((*who, "unparsable valid_from or valid_to"))
            continue
        start = f if f is not None else v_on                              # O-2: an unknown start is never backdated before the verification
        if t is not None and not start < t:
            skipped.append((*who, "valid_to is not after the start"))
            continue
        used.append({"group": r["group"], "symbol": r["symbol"].strip(), "isin": r["isin"].strip(), "start": start, "end": t, "source": f"{r['source_url'].strip()} | {r['evidence_quote'].strip()}"})
    parts = []
    for grp in sorted({u["group"] for u in used}):
        rows = [u for u in used if u["group"] == grp]
        for x in range(len(rows)):
            for y in range(x + 1, len(rows)):
                a, b = rows[x], rows[y]
                if a["symbol"] == b["symbol"] or a["isin"] == b["isin"]:
                    continue                                       # one company under two names (or twice) is never its own neighbour
                lo = max(a["start"], b["start"])
                ends = [e for e in (a["end"], b["end"]) if e is not None]
                hi = min(ends) if ends else pd.NaT
                if pd.notna(hi) and not lo < hi:
                    continue
                a, b = sorted((a, b), key=lambda u: u["symbol"])
                parts.append((a["symbol"], b["symbol"], "same_promoter_group", lo, hi, np.nan, f"promoter group {grp}: {a['source']} ; {b['source']}", built_at, code_commit,
                              a["isin"], b["isin"]))
    edges = pd.DataFrame(parts, columns=PROMOTER_EDGE_COLUMNS).drop_duplicates(["src", "dst", "valid_from", "valid_to"]) if parts else \
        _empty()
    edges = edges.sort_values(["src", "dst", "valid_from"], kind="stable").reset_index(drop=True) if len(edges) else edges
    report = {"rows": len(df), "used_rows": len(used), "edges": len(edges), "skipped": skipped, "groups": sorted({u["group"] for u in used})}
    return edges, report
