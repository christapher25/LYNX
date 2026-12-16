"""Membership of an index on a date = a dated base snapshot plus the changes that were both effective and announced by then.

A change becomes visible on max(effective_date, the date it was announced): one announced after D is invisible at D even if
its effective date is earlier (no look-ahead). Members are identified by ISIN, so symbol renames do not matter. An add of a
current member, or a remove of a non-member, raises: nothing is skipped or guessed. Within one visible day removes are
applied before adds, so a same-day replacement works whatever the row order.
"""
from __future__ import annotations

from datetime import date

import pandas as pd

from constituents.schema import ACTIONS


class ReconstructionError(ValueError):
    pass


def _day(x) -> date:
    return pd.Timestamp(x).date()


def _announced_day(ts) -> date:
    t = pd.Timestamp(ts)
    return t.date() if t.tzinfo is None else t.tz_convert("Asia/Kolkata").date()


def _prepare(changes: pd.DataFrame) -> list[tuple]:
    rows = []
    for r in changes.itertuples(index=False):
        if getattr(r, "conflict", False) is True or (isinstance(getattr(r, "superseded_by", ""), str) and getattr(r, "superseded_by", "") != ""):
            continue                                                # a superseded row stays in the table but is never applied; a conflicted one waits for a ruling
        if pd.isna(r.isin) or not str(r.isin).strip():
            raise ReconstructionError(f"a change row for {r.symbol!r} ({r.index}) has no ISIN: refused, never read as the member 'nan'")
        if r.action not in ACTIONS:
            raise ReconstructionError(f"unknown action {r.action!r} for {r.isin}")
        eff, ann = _day(r.effective_date), _announced_day(r.announced_at)
        rows.append((max(eff, ann), eff, 0 if r.action == "remove" else 1, str(r.isin)))
    rows.sort()
    return rows


def events(changes: pd.DataFrame) -> list[tuple]:
    """Public: the changes as (visible_day, effective_date, kind 0=remove/1=add, isin), oldest first: the order reconstruction applies them."""
    return _prepare(changes)


def membership_by_session(index: str, base: pd.DataFrame, changes: pd.DataFrame, sessions) -> dict[date, frozenset]:
    """{session: frozenset of ISINs} for one index. `base` rows of that index must share one as_of date."""
    b = base[base["index"] == index]
    if b.empty:
        raise ReconstructionError(f"no base snapshot for {index}")
    as_ofs = {_day(x) for x in b["as_of"]}
    if len(as_ofs) != 1:
        raise ReconstructionError(f"{index}: base snapshot rows carry more than one as_of date: {sorted(as_ofs)}")
    as_of = as_ofs.pop()
    cur = set(map(str, b["isin"]))
    if len(cur) != len(b):
        raise ReconstructionError(f"{index}: duplicate ISIN in the base snapshot")
    ev = [e for e in _prepare(changes[changes["index"] == index]) if e[0] > as_of]
    out, k = {}, 0
    for s in sorted(_day(x) for x in sessions):
        if s < as_of:
            continue
        while k < len(ev) and ev[k][0] <= s:
            vis, eff, kind, isin = ev[k]
            if kind == 0:
                if isin not in cur:
                    raise ReconstructionError(f"{index}: remove of {isin} effective {eff}, which is not a member")
                cur.remove(isin)
            else:
                if isin in cur:
                    raise ReconstructionError(f"{index}: add of {isin} effective {eff}, already a member")
                cur.add(isin)
            k += 1
        out[s] = frozenset(cur)
    return out


def members(index: str, day, base: pd.DataFrame, changes: pd.DataFrame) -> frozenset:
    """Members on one date (the date itself is treated as a session)."""
    return membership_by_session(index, base, changes, [_day(day)])[_day(day)]
