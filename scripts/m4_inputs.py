"""
M4 model inputs (R22-1). A NEW path used only by M4: scripts.run_baselines.build_features, indicator_panel, _cached_loader,
pitstore.store.select_as_of and scripts/run_paper_log.py are not used for the block features and are not changed (the paper log and
the M3 cache keys depend on them).

Each block feature is the block's latest row released by the decision time (pitstore.latest.select_latest: availability from the block's
own spec, no blanket shift, a NaN inside the row stays NaN, a row more than MAX_AGE_SESSIONS sessions old is absent). The candidate
features and the Stage 9 indicators are as in M3, except that adx_14 and bb_position are replaced, in the same place, by M4-only
tie-safe forms (tiesafe_indicators; signals/indicators.py is unchanged). Left out (DROPPED, each with its reason): the raw fut_oi level,
macd_delta and obv_trend, whose values are in price or volume units, and the two replaced columns: 37 inputs. The builder refuses a panel
in which any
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
    "adx_14": ("replaced by adx_14_tiesafe: on the 0.05 tick a day whose high rises exactly as much as its low falls is decided by "
               "rounding, and a later split changes the rounding (LEAD, R22-2 round 1: up to 11.5 points on real data)"),
    "bb_position": ("replaced by bb_position_tiesafe: on a flat 20-day window the band width is rounding noise, so missing or present "
                    "depends on the scale (TESTER, R22-2 round 1)"),
}
REPLACED = {"adx_14": "adx_14_tiesafe", "bb_position": "bb_position_tiesafe"}    # M4-only forms, in the same place in the list
TIE_REL = 1e-9                   # relative to the price: closer than this is a tie (rounding noise), never a real difference
BLOCK_COLUMNS = [c for b in M4_BLOCKS for c in BLOCK_SPECS[b].value_columns if c not in DROPPED]
M3_INDICATOR_COLUMNS = [c for c in run_baselines.INDICATOR_FEATURES if c not in DROPPED]     # taken from run_baselines.indicator_panel
INDICATOR_COLUMNS = [REPLACED.get(c, c) for c in run_baselines.INDICATOR_FEATURES if c not in DROPPED or c in REPLACED]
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


def tiesafe_indicators(ohlcv: pd.DataFrame) -> pd.DataFrame:
    """adx_14_tiesafe and bb_position_tiesafe for ONE symbol's adjusted OHLCV (compute_indicators' input schema), same rows and order.

    The formulas, windows and warm-ups of signals.indicators.compute_indicators (unchanged there: M3, Postgres and the paper log use it),
    with two tie rules so that a value never depends on floating-point rounding, and so never on the scale of the adjusted price:
    - ADX: a day with |up_move - down_move| <= TIE_REL x max(|high|, |previous high|) is a tie, and both directional movements are 0
      (what the formula already gives for an exact tie). The two highs exist whenever up_move does; the previous close may not.
    - Bollinger: a window whose 20-day max minus min of the close is <= TIE_REL x close is flat, and the position is NaN (what the
      formula intends for a zero band width). Found from the closes, never from the band width, whose rounding noise can exceed the rule.
    Causal: row t reads rows <= t."""
    missing = {"date", "high", "low", "close"} - set(ohlcv.columns)
    if missing:
        raise ValueError(f"tiesafe_indicators: missing required columns {missing}")
    if len(ohlcv) > 1 and not ohlcv["date"].is_monotonic_increasing:
        raise ValueError("tiesafe_indicators: input must be sorted ascending by date")
    df = ohlcv.reset_index(drop=True)
    close, high, low = df["close"], df["high"], df["low"]
    out = pd.DataFrame({"date": df["date"]})

    sma_20 = close.rolling(20, min_periods=20).mean()
    std_20 = close.rolling(20, min_periods=20).std(ddof=0)
    bb_upper = sma_20 + 2 * std_20
    bb_lower = sma_20 - 2 * std_20
    band_width = (bb_upper - bb_lower).replace(0, np.nan)
    flat = (close.rolling(20, min_periods=20).max() - close.rolling(20, min_periods=20).min()) <= TIE_REL * close.abs()
    out["bb_position_tiesafe"] = ((close - bb_lower) / band_width).clip(0, 1).mask(flat)

    prev_close = close.shift(1)
    true_range = pd.concat([high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1).max(axis=1)
    up_move = high.diff()
    down_move = -low.diff()
    tie = ((up_move - down_move).abs() <= TIE_REL * np.fmax(high.abs(), high.shift(1).abs())).to_numpy()
    plus_dm = pd.Series(np.where((up_move > down_move) & (up_move > 0) & ~tie, up_move, 0.0), index=df.index)
    minus_dm = pd.Series(np.where((down_move > up_move) & (down_move > 0) & ~tie, down_move, 0.0), index=df.index)
    atr_for_di = true_range.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean().replace(0, np.nan)
    plus_di = 100 * plus_dm.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean() / atr_for_di
    minus_di = 100 * minus_dm.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean() / atr_for_di
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    out["adx_14_tiesafe"] = dx.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()
    return out


def tiesafe_panel(df: pd.DataFrame, loader: Callable | None = None) -> pd.DataFrame:
    """The tie-safe indicators at each (decision_date, symbol) of `df`, exactly as run_baselines.indicator_panel takes the others: the
    decision date's own bar, NaN when there is no bar, no file or an unfilled warm-up; never carried forward."""
    load = loader or run_baselines._load_ohlcv
    cols = list(REPLACED.values())
    parts = []
    for symbol, g in df.groupby("symbol", sort=True):
        want = pd.DatetimeIndex(sorted(g["decision_date"].unique()))
        ohlcv = load(symbol)
        if ohlcv is None or not len(ohlcv):
            parts.append(pd.DataFrame({"decision_date": want, "symbol": symbol, **{c: np.nan for c in cols}}))
            continue
        ind = tiesafe_indicators(ohlcv)
        ind = ind.assign(decision_date=pd.to_datetime(ind["date"])).drop_duplicates("decision_date").set_index("decision_date")
        got = ind[cols].astype(float).reindex(want)
        parts.append(got.assign(symbol=symbol).rename_axis("decision_date").reset_index())
    out = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=["decision_date", "symbol", *cols])
    return out[["decision_date", "symbol", *cols]]


def m4_indicator_panel(df: pd.DataFrame) -> pd.DataFrame:
    """The M4 indicator inputs: run_baselines.indicator_panel's scale-free columns plus the tie-safe forms, in INDICATOR_COLUMNS order."""
    keys = df[["decision_date", "symbol"]]
    m3 = run_baselines.indicator_panel(keys)[["decision_date", "symbol", *M3_INDICATOR_COLUMNS]]
    out = m3.merge(tiesafe_panel(keys), on=["decision_date", "symbol"], how="outer", validate="one_to_one")
    return out[["decision_date", "symbol", *INDICATOR_COLUMNS]]


def check_inputs(panel: pd.DataFrame, cols: Sequence[str] = M4_FEATURES, may_be_empty: Sequence[str] = ()) -> None:
    """Refuse, naming the columns: a raw fut_oi in the list, a missing column, or a column with no non-missing value over the panel.
    `may_be_empty` (forward amendments 8 and 9): these columns may be empty, all of them together or none."""
    bad_list = [c for c in cols if c in DROPPED]
    if bad_list:
        raise ValueError(f"M4 inputs must not contain {bad_list}: {[DROPPED[c] for c in bad_list]}")
    missing = [c for c in cols if c not in panel.columns]
    if missing:
        raise ValueError(f"M4 inputs missing from the panel: {missing}")
    empty = [c for c in cols if not panel[c].notna().any()]
    if may_be_empty and set(may_be_empty) <= set(empty):
        empty = [c for c in empty if c not in may_be_empty]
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
                    indicators: Callable | None = None, may_be_empty: Sequence[str] = ()) -> tuple[pd.DataFrame, list]:
    """(decision_date, symbol, <37 inputs>, <block>_age_sessions) for every candidate row of `df` (decision_date, symbol and the
    candidate features). Refuses an all-empty or missing input (check_inputs). `may_be_empty`: the FII columns, for one decision date after a
    day without an NSDL figure; it holds only if the row used is the decision date's own (age 0): a flows file that ends earlier still refuses."""
    load = loader or full_loader()
    ind_fn = indicators or m4_indicator_panel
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
    own_row = bool(may_be_empty) and bool((panel["flows_fii_age_sessions"] == 0).all())
    check_inputs(panel, cols, may_be_empty if own_row else ())
    return panel[["decision_date", "symbol", *cols, *[f"{b}_age_sessions" for b in M4_BLOCKS]]], cols
