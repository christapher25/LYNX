"""
pitstore/latest.py

R22-1 (M4 only): the latest row of each block RELEASED by the decision time. A separate path: pitstore.store.select_as_of (the M3 and
paper-log path) is not used and not changed.

For a decision after the 19:00 IST nightly run of date d (before_nightly_run=False), each block's row is the one with the latest row date
among the rows whose availability date (store.compute_availability with the block's own spec: lag_sessions, source stamps) is <= d. So
delivery and F&O open interest (published after 19:00) normally give the previous session's row and every other block gives d's own row:
there is no blanket shift. The row is taken as it is: a NaN inside it stays NaN, an older row is never searched for a non-NaN value,
nothing is zero-filled. A latest released row more than MAX_AGE_SESSIONS sessions before d counts as absent (NaN, every flag True).
"""

from __future__ import annotations

from typing import Mapping, Sequence

import numpy as np
import pandas as pd

from pitstore.store import BlockSpec, compute_availability, knowable_cutoff

MAX_AGE_SESSIONS = 5            # a latest released row more than 5 sessions before the decision date counts as absent


def _calendar(sessions: Sequence) -> pd.DatetimeIndex:
    cal = pd.DatetimeIndex([pd.Timestamp(s) for s in sessions]).normalize()
    if any(b <= a for a, b in zip(cal[:-1], cal[1:])):
        raise ValueError("sessions must be sorted ascending with no duplicates")
    return cal


def select_latest(frames: Mapping[str, pd.DataFrame], specs: Mapping[str, BlockSpec], symbols: Sequence[str], as_of_date,
                  sessions: Sequence, *, before_nightly_run: bool, max_age_sessions: int = MAX_AGE_SESSIONS) -> pd.DataFrame:
    """One row per symbol: every block's value and flag columns from its latest released row, plus `<block>_row_date`,
    `<block>_available_on`, `<block>_age_sessions` (sessions after the row date up to the cutoff; 0 = the decision date's own row) and
    `<block>_row_absent`. Rows dated after the cutoff are never looked at."""
    cutoff = knowable_cutoff(pd.Timestamp(as_of_date), before_nightly_run)
    cal = _calendar(sessions)
    n_upto = int(cal.searchsorted(cutoff, side="right"))
    out = pd.DataFrame({"symbol": list(symbols)})
    for name, frame in frames.items():
        spec = specs[name]
        keys = ["symbol", "date"] if spec.scope == "symbol" else ["date"]
        frame = frame.copy()
        frame["date"] = pd.to_datetime(frame["date"]).dt.normalize().astype("datetime64[ns]")
        frame = frame[frame["date"] <= cutoff]
        if spec.scope == "symbol":
            frame = frame[frame["symbol"].isin(list(symbols))]
        if frame.duplicated(keys).any():
            raise ValueError(f"{name}: duplicate {keys} rows; refusing to pick one")
        avail = compute_availability(spec, frame, sessions)
        frame = frame.assign(**{f"{name}_available_on": avail})
        frame = frame[avail.notna() & (avail <= cutoff)]
        frame = frame.sort_values("date", kind="stable")
        if spec.scope == "symbol":
            best = frame.groupby("symbol", sort=False).tail(1)
            merged = out[["symbol"]].merge(best, on="symbol", how="left")
        else:
            best = frame.tail(1)
            merged = out[["symbol"]].assign(_k=1).merge(best.assign(_k=1), on="_k", how="left").drop(columns="_k")
        row_date = pd.to_datetime(merged["date"])
        age = pd.Series(np.nan, index=merged.index)
        has = row_date.notna()
        age[has] = n_upto - cal.searchsorted(pd.DatetimeIndex(row_date[has]), side="right")
        absent = (~has) | (age > max_age_sessions)
        res = pd.DataFrame(index=merged.index)
        for c in spec.value_columns:
            v = merged[c] if c in merged.columns else pd.Series(np.nan, index=merged.index)
            res[c] = v.astype(object).where(~absent, np.nan)
            if pd.api.types.is_numeric_dtype(v):
                res[c] = res[c].astype(float)
        for c in spec.flag_columns:
            v = merged[c] if c in merged.columns else pd.Series(True, index=merged.index)
            res[c] = v.where(v.notna(), True).astype(bool) | absent
        res[f"{name}_row_date"] = row_date.where(~absent)
        res[f"{name}_available_on"] = pd.to_datetime(merged[f"{name}_available_on"]).where(~absent)
        res[f"{name}_age_sessions"] = age.where(~absent)
        res[f"{name}_row_absent"] = absent.to_numpy()
        out = pd.concat([out, res.reset_index(drop=True)], axis=1)
    return out
