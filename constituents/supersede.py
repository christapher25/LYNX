"""N1 superseding and amending notices (owner ruling 2026-12-16, NOTE-LEAD-N1-superseding.md).

1. A later notice that amends or supersedes an earlier one REPLACES it for that change: the earlier row stays in the table with
   superseded_by = <later notice id>; it is never deleted. A change is (index, ISIN, action); the later notice states the effective date that applies.
2. Two notices that disagree and neither says which wins are listed as a CONFLICT (both ids, quotes, dates). Neither is applied until LEAD or the
   owner rules. Disagree means: two applicable rows for one (index, ISIN) that would make a member be added twice, or removed twice, with no
   opposite change between them (a re-addition after a removal is not a conflict).
3. Reconstruction and the verifier skip superseded and conflicted rows (constituents.reconstruct._prepare); the dates they affect fail the count check
   and are listed.
"""
from __future__ import annotations

import pandas as pd

from constituents.schema import ACTIONS


def _refs(notice_id: str, supersedes: str, known: set) -> set:
    """The known notice ids a notice names: its `supersedes` column holds circular numbers; a number matches the id that ends with /<number>."""
    out = set()
    for num in str(supersedes or "").split(","):
        num = num.strip()
        if num:
            out |= {k for k in known if k != notice_id and k.endswith("/" + num)}
    return out


def resolve(changes: pd.DataFrame) -> tuple[pd.DataFrame, list[dict], list[dict]]:
    """(table with superseded_by and conflict columns, conflicts, references to notices that have no in-scope row in this table). Input rows are never dropped or modified apart from those two columns."""
    for c in ("notice_id", "supersedes"):
        if c not in changes.columns:
            raise ValueError(f"changes table lacks column {c!r}")
    df = changes.reset_index(drop=True).copy()
    df["superseded_by"] = ""
    df["conflict"] = False
    known = set(df["notice_id"])
    named = {n: _refs(n, sup, known) for n, sup in df.groupby("notice_id")["supersedes"].first().items()}
    unknown = []
    for n, sup in df.groupby("notice_id")["supersedes"].first().items():
        nums = {x.strip() for x in str(sup or "").split(",") if x.strip()}
        missing = sorted(x for x in nums if not any(k.endswith("/" + x) for k in known if k != n))
        if missing:
            unknown.append({"notice_id": n, "names_notices_with_no_in_scope_rows_here": missing})
    for (index, isin, action), g in df.groupby(["index", "isin", "action"]):
        if g["notice_id"].nunique() < 2:
            continue
        for i, r in g.iterrows():
            succ = [j for j, s in g.iterrows() if s["notice_id"] != r["notice_id"] and r["notice_id"] in named.get(s["notice_id"], ())]
            if succ:
                # the latest successor that is itself not replaced by another successor in this group
                live = [j for j in succ if not any(g.loc[j, "notice_id"] in named.get(g.loc[k, "notice_id"], ()) for k in succ if k != j)]
                best = max(live or succ, key=lambda j: (g.loc[j, "announced_at"], g.loc[j, "notice_id"]))
                df.loc[i, "superseded_by"] = g.loc[best, "notice_id"]
    conflicts = []
    live = df[df["superseded_by"] == ""]
    for (index, isin), g in live.groupby(["index", "isin"]):
        rows = sorted(g.itertuples(), key=lambda r: (pd.Timestamp(r.effective_date), pd.Timestamp(r.announced_at)))
        for a, b in zip(rows, rows[1:]):
            if a.action == b.action and a.notice_id != b.notice_id:
                df.loc[[a.Index, b.Index], "conflict"] = True
                conflicts.append({"index": index, "isin": isin, "action": a.action,
                                  "notices": [a.notice_id, b.notice_id], "effective_dates": [str(pd.Timestamp(a.effective_date).date()), str(pd.Timestamp(b.effective_date).date())],
                                  "quotes": [a.quote, b.quote]})
    return df, conflicts, unknown
