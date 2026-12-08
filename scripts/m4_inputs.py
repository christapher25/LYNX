"""
M4 model inputs (R22-1). A NEW path used only by M4: scripts.run_baselines.build_features, indicator_panel, _cached_loader,
pitstore.store.select_as_of and scripts/run_paper_log.py are not used for the block features and are not changed (the paper log and
the M3 cache keys depend on them).

Each block feature is the block's latest row released by the decision time (pitstore.latest.select_latest: availability from the block's
own spec, no blanket shift, a NaN inside the row stays NaN, a row more than MAX_AGE_SESSIONS sessions old is absent). The candidate
features and the Stage 9 indicators are as in M3. Left out (DROPPED, each with its reason): the raw fut_oi level, macd_delta and
obv_trend, whose values are in price or volume units: 37 inputs. The builder refuses a panel in which any
input is missing or has no non-missing value at all; constant columns and columns empty inside a fold's training window are reported by
coverage_report, not refused.
"""

from __future__ import annotations

from typing import Callable, Sequence

import numpy as np
import pandas as pd

from pitstore.latest import MAX_AGE_SESSIONS, select_latest
from pitstore.store import BLOCK_SPECS, default_loader
from scripts import run_baselines

M4_BLOCKS = run_baselines.FEATURE_BLOCKS
# Inputs in price or volume units: a later split or bonus rescales every past value through the backward adjustment, a trace of the future.
DROPPED = {
    "fut_oi": "raw open interest x ADJ_VOLUME/VOLUME (owner order J, R22-1)",
    "macd_delta": "EMA12 - EMA26 - signal of the adjusted close: price units (owner, 2026-12-08, R22-2)",
    "obv_trend": "5-day slope of cumulative adjusted volume: volume units (owner, 2026-12-08, R22-2)",
}
BLOCK_COLUMNS = [c for b in M4_BLOCKS for c in BLOCK_SPECS[b].value_columns if c not in DROPPED]
INDICATOR_COLUMNS = [c for c in run_baselines.INDICATOR_FEATURES if c not in DROPPED]
M4_FEATURES = [*run_baselines.CAND_FEATURES, *BLOCK_COLUMNS, *INDICATOR_COLUMNS]     # 37; tests/test_R22-2_m4_scale.py proves each scale-free
BEFORE_NIGHTLY_RUN = False       # the decision follows the decision date's 19:00 IST run, as in M3


def full_loader() -> Callable:
    """Reads each (block, symbol) file once; returns its rows dated <= upto."""
    cache: dict = {}
    far = pd.Timestamp("2100-01-01")

    def load(spec, symbol, upto):
        key = (spec.name, spec.path, symbol)
        if key not in cache:
            f = default_loader(spec, symbol, far)
            if len(f):
                f = f.assign(date=pd.to_datetime(f["date"]).dt.normalize().astype("datetime64[ns]")).sort_values(
                    "date", kind="stable").reset_index(drop=True)
            cache[key] = f
        f = cache[key]
        if not len(f):
            return f
        return f[f["date"] <= pd.Timestamp(upto)]
    return load


def check_inputs(panel: pd.DataFrame, cols: Sequence[str] = M4_FEATURES) -> None:
    """Refuse, naming the columns: a raw fut_oi in the list, a missing column, or a column with no non-missing value over the panel."""
    bad_list = [c for c in cols if c in DROPPED]
    if bad_list:
        raise ValueError(f"M4 inputs must not contain {bad_list}: {[DROPPED[c] for c in bad_list]}")
    missing = [c for c in cols if c not in panel.columns]
    if missing:
        raise ValueError(f"M4 inputs missing from the panel: {missing}")
    empty = [c for c in cols if not panel[c].notna().any()]
    if empty:
        raise ValueError(f"M4 inputs with no non-missing value over the whole panel ({len(empty)}): {empty}")


def coverage_report(panel: pd.DataFrame, cols: Sequence[str] = M4_FEATURES, windows: Sequence = ()) -> list[str]:
    """Reported, never refused: each column's non-missing share and first date with a value, constant columns, and the columns empty
    inside each (name, start, end) window (e.g. a fold's training window)."""
    L = []
    d = pd.to_datetime(panel["decision_date"])
    for c in cols:
        v = panel[c]
        nn = v.notna()
        first = d[nn].min() if nn.any() else None
        const = nn.any() and v[nn].nunique() == 1
        L.append(f"- {c}: non-missing {nn.mean():.3f}; first {first.date() if first is not None else 'none'}"
                 + ("; constant" if const else ""))
    for name, start, end in windows:
        w = (d >= pd.Timestamp(start)) & (d <= pd.Timestamp(end))
        empty = [c for c in cols if not panel.loc[w, c].notna().any()]
        L.append(f"- {name} [{pd.Timestamp(start).date()}, {pd.Timestamp(end).date()}]: empty "
                 + (", ".join(empty) if empty else "none"))
    return L


def build_m4_inputs(df: pd.DataFrame, sessions: Sequence, *, loader: Callable | None = None,
                    indicators: Callable | None = None) -> tuple[pd.DataFrame, list]:
    """(decision_date, symbol, <37 inputs>, <block>_age_sessions) for every candidate row of `df` (decision_date, symbol and the
    candidate features). Refuses an all-empty or missing input (check_inputs)."""
    load = loader or full_loader()
    ind_fn = indicators or run_baselines.indicator_panel
    cal = pd.DatetimeIndex([pd.Timestamp(s) for s in sessions]).normalize()
    parts = []
    for d, g in df.groupby("decision_date", sort=True):
        d = pd.Timestamp(d)
        syms = sorted(g["symbol"].unique())
        # A row dated before `since` is more than MAX_AGE_SESSIONS sessions old at d, so it can never be selected: dropping it only
        # saves work (availability is computed per row and never depends on another row).
        n_upto = int(cal.searchsorted(d, side="right"))
        since = cal[max(0, n_upto - 1 - MAX_AGE_SESSIONS)] if n_upto else d

        def recent(f):
            return f[pd.to_datetime(f["date"]) >= since] if len(f) else f
        frames = {}
        for b in M4_BLOCKS:
            spec = BLOCK_SPECS[b]
            if spec.scope == "symbol":
                got = [p for p in (recent(load(spec, s, d)) for s in syms) if len(p)]
                frames[b] = pd.concat(got, ignore_index=True) if got else pd.DataFrame({"symbol": [], "date": []})
            else:
                frames[b] = recent(load(spec, None, d))
        sel = select_latest(frames, {b: BLOCK_SPECS[b] for b in M4_BLOCKS}, syms, d, cal, before_nightly_run=BEFORE_NIGHTLY_RUN,
                            max_age_sessions=MAX_AGE_SESSIONS)
        ages = [f"{b}_age_sessions" for b in M4_BLOCKS]
        sel = sel[["symbol", *BLOCK_COLUMNS, *ages]].assign(decision_date=d)
        for c in BLOCK_COLUMNS:
            sel[c] = pd.to_numeric(sel[c].astype(object).where(sel[c].notna(), np.nan), errors="raise").astype(float)
        parts.append(sel)
    blocks = pd.concat(parts, ignore_index=True)
    panel = df[["decision_date", "symbol", *run_baselines.CAND_FEATURES]].copy()
    panel["decision_date"] = pd.to_datetime(panel["decision_date"])
    panel = panel.merge(blocks, on=["decision_date", "symbol"], how="left", validate="one_to_one")
    ind = ind_fn(df[["decision_date", "symbol"]])
    panel = panel.merge(ind[["decision_date", "symbol", *INDICATOR_COLUMNS]], on=["decision_date", "symbol"], how="left",
                        validate="one_to_one")
    cols = list(M4_FEATURES)
    check_inputs(panel, cols)
    return panel[["decision_date", "symbol", *cols, *[f"{b}_age_sessions" for b in M4_BLOCKS]]], cols
