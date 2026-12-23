"""K3: knowledge-graph event features, per symbol and session, as of the 19:00 IST run (KG_DESIGN section 4). Pure functions over an events frame.

Events frame columns: symbol, event_type, polarity (-1/0/+1), magnitude (minor/material/transformative), usable_from (a session date from data/publication.py, never
recomputed here), model_version. A `confidence` column, if present, is never read (O-1). Rows are visible at session t only when usable_from <= t.

Features (H in 5, 20, 60 sessions; weight of an event of age a sessions is 0.5 ** (a / H), age 0 on its usable_from session):
  ev_count_<type>_hl<H>   decayed count of that type; ev_signed_mag_hl<H>  decayed sum of polarity x weight (minor 1, material 2, transformative 3)
  days_since_event / days_since_material   sessions since the last (material) event, NaN when none; has_event_history
  group_spill_hl<H>       mean of the valid same_promoter_group neighbours' ev_signed_mag_hl<H> on that day, never the symbol itself; NaN without a verified group
  supply_spill_hl<H>      the same over supplier / customer edges (none exist yet: NaN everywhere)
Both spills are capped as kg.edges.as_of caps: an edge counts on a day only when both ends have a price bar ON that day (`traded`, required with
such edges: {day: set of symbols}, from kg.edges.traded_on). A day with no entry trades nothing.
Missing is NaN, never 0: a feature is NaN unless the symbol is covered by the extractor (kg_covered) on that day, and a decayed count or sum is a real value
only when it was covered for the whole 5 x H session window before it AND the calendar passed in holds that whole window: the caller passes a warm-up calendar,
at least 5 x the longest half-life (300 sessions) before the first session it wants, and selects its output with `start`. The recursion D[t] = D[t-1] * 0.5**(1/H) + x[t] looks only backwards, so a feature at t
is bit-identical whether the inputs end at t or run on past it."""
from __future__ import annotations

import os
import re
from pathlib import Path

import numpy as np
import pandas as pd

from kg.edges import as_of

HALF_LIVES = (5, 20, 60)
WINDOW_MULT = 5                                   # a decayed value is "covered for the whole window" over 5 x H sessions (weight 0.5**5 = 3%)
MAG_WEIGHT = {"minor": 1, "material": 2, "transformative": 3}
MATERIAL = ("material", "transformative")
EVENT_TYPES = ("results_beat", "results_miss", "guidance_up", "guidance_down", "order_win", "capex_announcement", "rating_upgrade", "rating_downgrade",
               "regulatory_action", "promoter_buy", "promoter_sell", "pledge_increase", "pledge_release", "mna", "litigation", "management_change",
               "qip_fundraise", "other")
GROUP_TYPES, SUPPLY_TYPES = ("same_promoter_group",), ("supplier", "customer")
EVENT_REQUIRED = ["symbol", "event_type", "polarity", "magnitude", "usable_from", "model_version"]


def feature_columns() -> list[str]:
    cols = ["kg_covered", "has_event_history", "days_since_event", "days_since_material"]
    cols += [f"ev_signed_mag_hl{h}" for h in HALF_LIVES]
    cols += [f"ev_count_{t}_hl{h}" for t in EVENT_TYPES for h in HALF_LIVES]
    cols += [f"group_spill_hl{h}" for h in HALF_LIVES] + [f"supply_spill_hl{h}" for h in HALF_LIVES]
    return cols


def _check_events(ev: pd.DataFrame, model_version: str | None) -> pd.DataFrame:
    missing = [c for c in EVENT_REQUIRED if c not in ev.columns]
    if missing:
        raise ValueError(f"events frame lacks columns {missing}")
    unversioned = ev["model_version"].isna() | (ev["model_version"].astype(str).str.strip() == "")
    if unversioned.any():
        raise ValueError(f"{int(unversioned.sum())} event row(s) have no model_version")
    if model_version is None:
        versions = sorted(ev["model_version"].unique())
        if len(versions) > 1:
            raise ValueError(f"events hold several model versions {versions}: name one (a version's features never read another's rows)")
    else:
        ev = ev[ev["model_version"] == model_version]
    bad = ev[~ev["event_type"].isin(EVENT_TYPES)]
    if len(bad):
        raise ValueError(f"unknown event_type {sorted(bad['event_type'].unique())}")
    if (~ev["polarity"].isin([-1, 0, 1])).any() or (~ev["magnitude"].isin(list(MAG_WEIGHT))).any():
        raise ValueError("polarity must be -1, 0 or 1 and magnitude minor, material or transformative")
    return ev.drop(columns=[c for c in ("confidence",) if c in ev.columns])           # never read: dropped at the door


def _impulses(ev: pd.DataFrame, sessions: list, symbols: list):
    """(S, n) integer positions of each event's usable_from; the event arrays grouped by symbol."""
    pos = {d: i for i, d in enumerate(sessions)}
    sym_pos = {s: j for j, s in enumerate(symbols)}
    n, S = len(sessions), len(symbols)
    K = len(EVENT_TYPES)
    counts = np.zeros((n, S, K))
    signed = np.zeros((n, S))
    last_any = np.full((n, S), -1, dtype=np.int64)
    last_mat = np.full((n, S), -1, dtype=np.int64)
    ev = ev[ev["symbol"].isin(sym_pos)]
    for r in ev.itertuples(index=False):
        uf = pd.Timestamp(r.usable_from).date() if pd.notna(r.usable_from) else None
        if uf is None or uf > sessions[-1]:
            continue                                                             # not usable within the calendar
        if uf not in pos:
            raise ValueError(f"usable_from {uf} is not a session of the calendar")
        i, j = pos[uf], sym_pos[r.symbol]
        counts[i, j, EVENT_TYPES.index(r.event_type)] += 1
        signed[i, j] += r.polarity * MAG_WEIGHT[r.magnitude]
        last_any[i, j] = i
        if r.magnitude in MATERIAL:
            last_mat[i, j] = i
    return counts, signed, np.maximum.accumulate(last_any, axis=0), np.maximum.accumulate(last_mat, axis=0)


def _decay(x: np.ndarray, h: int) -> np.ndarray:
    lam = 0.5 ** (1.0 / h)
    out = np.empty_like(x)
    acc = np.zeros(x.shape[1:])
    for t in range(x.shape[0]):
        acc = acc * lam + x[t]
        out[t] = acc
    return out


def _stretches(coverage: pd.DataFrame) -> list:
    """(symbol, from, to) with to = None for open-ended. Rows of one symbol that touch (covered_to = next covered_from) or overlap are one stretch."""
    rows: dict = {}
    for r in coverage.itertuples(index=False):
        to = getattr(r, "covered_to", None)
        rows.setdefault(r.symbol, []).append((pd.Timestamp(r.covered_from), None if to is None or pd.isna(to) else pd.Timestamp(to)))
    out = []
    for symbol, spans in rows.items():
        merged = []
        for lo, hi in sorted(spans, key=lambda span: span[0]):
            if merged and (merged[-1][1] is None or lo <= merged[-1][1]):
                last = merged[-1][1]
                merged[-1][1] = None if last is None or hi is None else max(last, hi)
            else:
                merged.append([lo, hi])
        out += [(symbol, lo, hi) for lo, hi in merged]
    return out


def _coverage(coverage: pd.DataFrame | None, sessions: list, symbols: list):
    """(covered_now[n,S], window_ok[h][n,S]). A symbol absent from the coverage frame is never covered."""
    n, S = len(sessions), len(symbols)
    now = np.zeros((n, S), bool)
    win = {h: np.zeros((n, S), bool) for h in HALF_LIVES}
    if coverage is None or coverage.empty:
        return now, win
    pos_idx = np.arange(n)
    sdates = pd.DatetimeIndex(pd.to_datetime(sessions))
    sym_pos = {s: j for j, s in enumerate(symbols)}
    for symbol, covered_from, covered_to in _stretches(coverage):
        j = sym_pos.get(symbol)
        if j is None:
            continue
        lo = sdates.searchsorted(covered_from, side="left")
        hi = n if covered_to is None else sdates.searchsorted(covered_to, side="left")      # covered_to is exclusive
        if hi <= lo:
            continue
        inside = (pos_idx >= lo) & (pos_idx < hi)
        now[:, j] |= inside
        for h in HALF_LIVES:
            start = pos_idx - WINDOW_MULT * h                  # negative: the calendar does not hold the window, so nothing proves it was covered
            win[h][:, j] |= inside & (start >= 0) & (start >= lo)
    return now, win


def _bars(traded: dict, sessions: list, symbols: list) -> np.ndarray:
    """[n, S] True where the symbol has a price bar on that session. Each day reads its own entry only."""
    days = pd.DatetimeIndex(pd.to_datetime(list(traded)))
    if days.tz is not None or not days.equals(days.normalize()):
        raise ValueError("traded: the keys must be plain dates, with no timezone and no clock time")
    if days.has_duplicates:
        raise ValueError("traded: two keys are the same day, so one would silently replace the other")
    by_day = dict(zip(days, traded.values()))
    out = np.zeros((len(sessions), len(symbols)), bool)
    for i, d in enumerate(pd.to_datetime(sessions)):
        have = by_day.get(d, ())
        out[i] = [s in have for s in symbols]
    return out


def _spill(signed_by_h: dict, symbols: list, edges: pd.DataFrame | None, sessions: list, types: tuple, targets: list, bars: np.ndarray | None):
    """{h: [n, len(targets)]} mean of the neighbours' signed magnitude over the edges valid on each day; NaN when no neighbour has a value."""
    n = len(sessions)
    sym_pos = {s: j for j, s in enumerate(symbols)}
    out = {h: np.full((n, len(targets)), np.nan) for h in HALF_LIVES}
    if edges is None or edges.empty:
        return out
    e = edges[edges["edge_type"].isin(types)]
    sdates = pd.DatetimeIndex(pd.to_datetime(sessions))
    t_pos = {s: k for k, s in enumerate(targets)}
    sums = {h: np.zeros((n, len(targets))) for h in HALF_LIVES}
    cnts = {h: np.zeros((n, len(targets))) for h in HALF_LIVES}
    joined: dict = {}                                                            # (target, neighbour) -> the days any edge row joins them
    for r in e.itertuples(index=False):
        if r.src == r.dst:
            continue                                                             # never itself
        vf = pd.Timestamp(r.valid_from)
        vt = pd.Timestamp(r.valid_to) if pd.notna(r.valid_to) else None
        active = (sdates >= vf) & (True if vt is None else sdates < vt)           # [valid_from, valid_to), the same rule as kg.edges.as_of
        for x, y in ((r.src, r.dst), (r.dst, r.src)):
            if x in t_pos and y in sym_pos:
                joined[x, y] = joined.get((x, y), False) | active
    for (x, y), active in joined.items():                                        # each neighbour once a day
        for h in HALF_LIVES:
            v = signed_by_h[h][:, sym_pos[y]]
            ok = active & np.isfinite(v) & bars[:, sym_pos[x]] & bars[:, sym_pos[y]]
            sums[h][ok, t_pos[x]] += v[ok]
            cnts[h][ok, t_pos[x]] += 1
    for h in HALF_LIVES:
        with np.errstate(invalid="ignore", divide="ignore"):
            out[h] = np.where(cnts[h] > 0, sums[h] / np.where(cnts[h] > 0, cnts[h], 1), np.nan)
    return out


def compute_features(events: pd.DataFrame, sessions, coverage: pd.DataFrame | None, symbols, edges: pd.DataFrame | None = None, *, model_version: str | None = None,
                     start=None, end=None, traded: dict | None = None) -> pd.DataFrame:
    """One row per (symbol, session in [start, end]). `coverage`: columns symbol, covered_from, optional covered_to (exclusive). `edges`: K2/K1 edge frames
    (src, dst, edge_type, valid_from, valid_to). Neighbours of a requested symbol are computed too, from the same inputs, but not returned."""
    sessions = list(sessions)
    if not sessions:
        raise ValueError("no sessions: pass the trading calendar, with its warm-up")
    if sessions != sorted(set(sessions)):
        raise ValueError("sessions must be strictly increasing")
    ev = _check_events(events, model_version)
    symbols = list(dict.fromkeys(symbols))
    allsyms = list(symbols)
    neighbour_edges = edges is not None and not edges.empty and edges["edge_type"].isin(GROUP_TYPES + SUPPLY_TYPES).any()
    if neighbour_edges and traded is None:
        raise ValueError("pass `traded` ({day: symbols with a bar that day}): without it a suspended or delisted neighbour stays in the spill mean")
    if edges is not None and not edges.empty:
        nb = set()
        for r in edges[edges["edge_type"].isin(GROUP_TYPES + SUPPLY_TYPES)].itertuples(index=False):
            if r.src in symbols:
                nb.add(r.dst)
            if r.dst in symbols:
                nb.add(r.src)
        allsyms += sorted(nb - set(symbols))
    counts, signed, last_any, last_mat = _impulses(ev, sessions, allsyms)
    now, win = _coverage(coverage, sessions, allsyms)
    n = len(sessions)
    idx = np.arange(n)[:, None]
    signed_h, count_h = {}, {}
    for h in HALF_LIVES:
        sm = _decay(signed, h)
        cn = _decay(counts, h)
        signed_h[h] = np.where(win[h], sm, np.nan)
        count_h[h] = np.where(win[h][:, :, None], cn, np.nan)
    bars = _bars(traded, sessions, allsyms) if neighbour_edges else None
    group = _spill(signed_h, allsyms, edges, sessions, GROUP_TYPES, symbols, bars)
    supply = _spill(signed_h, allsyms, edges, sessions, SUPPLY_TYPES, symbols, bars)
    lo = 0 if start is None else int(pd.DatetimeIndex(pd.to_datetime(sessions)).searchsorted(pd.Timestamp(start), side="left"))
    hi = n if end is None else int(pd.DatetimeIndex(pd.to_datetime(sessions)).searchsorted(pd.Timestamp(end), side="right"))
    frames = []
    for j, sym in enumerate(symbols):
        cov = now[lo:hi, j]
        d_any = np.where(cov & (last_any[lo:hi, j] >= 0), idx[lo:hi, 0] - last_any[lo:hi, j], np.nan)
        d_mat = np.where(cov & (last_mat[lo:hi, j] >= 0), idx[lo:hi, 0] - last_mat[lo:hi, j], np.nan)
        has = pd.array(np.where(cov, last_any[lo:hi, j] >= 0, None), dtype="boolean")
        cols = {"symbol": sym, "date": pd.DatetimeIndex(pd.to_datetime(sessions[lo:hi])).astype("datetime64[ns]"), "kg_covered": cov, "has_event_history": has, "days_since_event": d_any, "days_since_material": d_mat}
        for h in HALF_LIVES:
            cols[f"ev_signed_mag_hl{h}"] = np.where(cov, signed_h[h][lo:hi, j], np.nan)
        for k, t in enumerate(EVENT_TYPES):
            for h in HALF_LIVES:
                cols[f"ev_count_{t}_hl{h}"] = np.where(cov, count_h[h][lo:hi, j, k], np.nan)
        for h in HALF_LIVES:
            cols[f"group_spill_hl{h}"] = np.where(cov, group[h][lo:hi, j], np.nan)
        for h in HALF_LIVES:
            cols[f"supply_spill_hl{h}"] = np.where(cov, supply[h][lo:hi, j], np.nan)
        frames.append(pd.DataFrame(cols))
    out = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=["symbol", "date"] + feature_columns())
    return out[["symbol", "date"] + feature_columns()]


def write_features(df: pd.DataFrame, kg_dir, model_version: str, symbol: str) -> Path:
    """Atomic: <kg_dir>/features/<model_version>/<symbol>.parquet; never overwrites (a rebuild needs a new model_version folder)."""
    for what, v in (("model_version", model_version), ("symbol", symbol)):
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.&-]*", v) or ".." in v:
            raise ValueError(f"{what} {v!r} must be a plain name")
    out_dir = Path(kg_dir) / "features" / model_version
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{symbol}.parquet"
    if path.exists():
        raise FileExistsError(f"{path} exists")
    tmp = path.with_suffix(".parquet.tmp")
    df.to_parquet(tmp, index=False)
    os.replace(tmp, path)
    return path
