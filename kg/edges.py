"""R-GAT edges that K2 builds: same_sector (from announcement INDUSTRY), corr_knn (from trailing prices), a reader for verified
promoter rows, and an `index_comembership` slot that reports absent (N1 not built).

Rules shared by every builder:
  * an edge is valid on [valid_from, valid_to): valid_from inclusive, valid_to EXCLUSIVE (NaT/None = open);
  * ids are opaque strings (symbols in the first build); undirected types are stored once with src < dst, corr_knn is directed;
  * missing is missing: no zero-fill, no "other" sector.
"""
from __future__ import annotations

import csv
import os
import re
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from data.publication import usable_from_series

EDGE_COLUMNS = ["src", "dst", "edge_type", "valid_from", "valid_to", "weight", "source", "built_at", "code_commit"]
CORR_WINDOW = 120
CORR_MIN_VALID = 100
CORR_K = 8


def _empty() -> pd.DataFrame:
    return pd.DataFrame({c: pd.Series(dtype="object") for c in EDGE_COLUMNS})


def _d(x):
    return pd.Timestamp(x).normalize()


# ---- as_of ------------------------------------------------------------------------------------------------
def as_of(edges: pd.DataFrame, day) -> pd.DataFrame:
    """Exactly the edges with valid_from <= day < valid_to (an open valid_to never ends)."""
    t = _d(day)
    vf = pd.to_datetime(edges["valid_from"])
    vt = pd.to_datetime(edges["valid_to"])
    return edges[(vf <= t) & (vt.isna() | (t < vt))]


# ---- same_sector ------------------------------------------------------------------------------------------
def load_sector_map(path) -> dict[str, str | None]:
    """industry -> sector; the sector 'unmapped' becomes None (no edge, never 'other')."""
    out = {}
    with open(path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            out[row["industry"]] = None if row["sector"] == "unmapped" else row["sector"]
    return out


def sector_spans(ann: pd.DataFrame, sessions, sector_map: dict) -> pd.DataFrame:
    """Per company, the spans [start, end) during which its sector was known.

    ann columns: company, published_at (tz-aware), industry. A span starts at the usable_from of the first announcement
    showing the industry (19:00 IST rule) and ends at the usable_from of the first announcement showing a different
    sector. An announcement with no INDUSTRY changes nothing. An industry string that is not in the map is an error
    (every string on disk must be mapped or explicitly 'unmapped'); 'unmapped' ends the previous span and starts none.
    """
    a = ann[ann["industry"].notna()].copy()
    unknown = sorted(set(a["industry"]) - set(sector_map))
    if unknown:
        raise ValueError(f"industry strings missing from the sector map: {unknown}")
    a["usable_from"] = usable_from_series(a["published_at"], sessions)
    a = a[a["usable_from"].notna()].sort_values(["company", "published_at"], kind="stable")
    a = a.drop_duplicates(["company", "usable_from"], keep="last")           # the later announcement of the same run wins
    a["sector"] = a["industry"].map(sector_map)
    rows = []
    for company, g in a.groupby("company", sort=True):
        cur, start = None, None
        for uf, sec in zip(g["usable_from"], g["sector"]):
            sec = None if pd.isna(sec) else sec
            if sec == cur:
                continue
            if cur is not None:
                rows.append((company, cur, start, uf))
            cur, start = sec, uf
        if cur is not None:
            rows.append((company, cur, start, pd.NaT))
    return pd.DataFrame(rows, columns=["company", "sector", "start", "end"])


def same_sector_edges(ann: pd.DataFrame, sessions, sector_map: dict, built_at=None, code_commit: str = "unknown") -> pd.DataFrame:
    spans = sector_spans(ann, sessions, sector_map)
    built_at = built_at or datetime.now(timezone.utc).isoformat()
    parts = []
    for sector, g in spans.groupby("sector", sort=True):
        c = g["company"].to_numpy()
        s = g["start"].to_numpy("datetime64[ns]")
        e = g["end"].to_numpy("datetime64[ns]")                     # NaT = open
        n = len(g)
        for i in range(n - 1):
            j = np.arange(i + 1, n)
            lo = np.maximum(s[i], s[j])
            ends = np.where(np.isnat(e[i]), e[j], np.where(np.isnat(e[j]), e[i], np.minimum(e[i], e[j])))
            ok = (c[j] != c[i]) & (np.isnat(ends) | (lo < ends))
            for jj, l, en in zip(j[ok], lo[ok], ends[ok]):
                a_, b_ = sorted((c[i], c[jj]))
                parts.append((a_, b_, "same_sector", l, en, np.nan, f"announcement INDUSTRY: {sector}", built_at, code_commit))
    if not parts:
        return _empty()
    df = pd.DataFrame(parts, columns=EDGE_COLUMNS)
    return df.sort_values(["src", "dst", "valid_from"], kind="stable").reset_index(drop=True)


# ---- corr_knn ---------------------------------------------------------------------------------------------
def log_returns(close: pd.DataFrame) -> pd.DataFrame:
    """close: sessions x ids (NaN where missing). A return exists only when both closes exist and are positive; else NaN."""
    ok = (close > 0) & (close.shift(1) > 0)
    with np.errstate(invalid="ignore", divide="ignore"):
        r = np.log(close / close.shift(1))
    return r.where(ok)


def month_starts(sessions) -> list[date]:
    """First session of each calendar month present in `sessions`."""
    seen, out = set(), []
    for s in sessions:
        key = (s.year, s.month)
        if key not in seen:
            seen.add(key)
            out.append(s)
    return out


def _sector_on(spans: pd.DataFrame | None, T: pd.Timestamp) -> dict:
    """{company: sector} for the spans with start <= T < end (end NaT = open). Empty without spans."""
    if spans is None or not len(spans):
        return {}
    start = pd.to_datetime(spans["start"])
    end = pd.to_datetime(spans["end"])
    live = spans[(start <= T) & (end.isna() | (T < end))]
    return dict(zip(live["company"], live["sector"]))


def corr_knn_edges(returns: pd.DataFrame, sessions, universe_by_year: dict, built_at=None, code_commit: str = "unknown",
                   k: int = CORR_K, window: int = CORR_WINDOW, min_valid: int = CORR_MIN_VALID, start: date | None = None,
                   spans: pd.DataFrame | None = None, excluded: dict | None = None) -> pd.DataFrame:
    """Directed top-k correlation edges, rebuilt on the first session T of each month from trailing data only.

    The window is the `window` sessions ending at the session BEFORE T. A symbol needs `min_valid` valid returns in it and
    to be in the point-in-time universe of T's year. Pearson on pairwise-complete returns. Each symbol's k best
    (highest correlation, ties by name) become edges valid [T, next month's first session); the last month stays open.

    PRISM_PREREG A1.2 (frozen): pairs with the SAME KNOWN sector on T are excluded BEFORE the top k is taken. `spans` is the
    output of sector_spans (valid [start, end) in the same 19:00 usable_from terms as same_sector); a symbol with no known sector
    on T (no span, or no spans at all) never matches anything, so nothing of its is excluded. `excluded`, if given, is filled
    with {T: number of ordered same-sector pairs dropped}.
    """
    sessions = list(sessions)
    returns = returns.reindex(sessions)                           # align BY DATE: a frame missing a session must not shift the window onto day T
    pos = {s: i for i, s in enumerate(sessions)}
    starts = month_starts(sessions)
    built_at = built_at or datetime.now(timezone.utc).isoformat()
    parts = []
    for n, T in enumerate(starts):
        i = pos[T]
        if i < window or (start is not None and T < start):
            continue
        win = returns.iloc[i - window:i]                          # rows for sessions[i-window] .. sessions[i-1]; nothing from T on
        uni = universe_by_year.get(T.year, set())
        cols = [c for c in win.columns if c in uni and win[c].notna().sum() >= min_valid]
        if len(cols) < 2:
            continue
        w = win[cols]
        corr = w.corr(method="pearson", min_periods=2)           # pairwise-complete
        vt = pd.Timestamp(starts[n + 1]) if n + 1 < len(starts) else pd.NaT
        sec = _sector_on(spans, pd.Timestamp(T))
        names = np.array(cols)
        dropped = 0
        mat = corr.to_numpy(copy=True)
        np.fill_diagonal(mat, np.nan)
        for r, src in enumerate(cols):
            row = mat[r]
            idx = np.nonzero(~np.isnan(row))[0]
            if not len(idx):
                continue
            s_src = sec.get(src)
            if s_src is not None:                                  # unknown sector matches nothing
                keep = [j for j in idx if sec.get(names[j]) != s_src]
                dropped += len(idx) - len(keep)
                idx = np.array(keep, dtype=int)
                if not len(idx):
                    continue
            order = sorted(idx, key=lambda j: (-row[j], names[j]))[:k]
            for j in order:
                parts.append((src, names[j], "corr_knn", pd.Timestamp(T), vt, float(row[j]), "prices", built_at, code_commit))
        if excluded is not None:
            excluded[T] = dropped
    if not parts:
        return _empty()
    return pd.DataFrame(parts, columns=EDGE_COLUMNS)


# ---- slots that K2 does not fill --------------------------------------------------------------------------
def index_comembership_edges(*_args, **_kwargs):
    """Absent until N1 (dated constituent history). Returns (empty frame, status). Never approximated."""
    return _empty(), "absent"


def load_promoter_edges(path, built_at=None, code_commit: str = "unknown") -> pd.DataFrame:
    """same_promoter_group from the verified CSV rows only (verified = true with a verified_on date; the example row is skipped).
    A row with an empty valid_from starts at its verified_on date, never backdated (O-2); a stated valid_from is the source
    document's date and is used as stated."""
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    df = df[df["verified"].str.lower() == "true"]
    df = df[df["verified_on"] != ""]
    df = df[~df["group"].str.startswith("EXAMPLE")]
    built_at = built_at or datetime.now(timezone.utc).isoformat()
    parts = []
    for grp, g in df.groupby("group", sort=True):
        g = g.copy()
        g["vf"] = [pd.Timestamp(a) if a else pd.Timestamp(b) for a, b in zip(g["valid_from"], g["verified_on"])]
        g["vt"] = [pd.Timestamp(a) if a else pd.NaT for a in g["valid_to"]]
        rows = list(g[["symbol", "vf", "vt"]].itertuples(index=False))
        for x in range(len(rows)):
            for y in range(x + 1, len(rows)):
                (s1, f1, t1), (s2, f2, t2) = rows[x], rows[y]
                if s1 == s2:
                    continue
                lo = max(f1, f2)
                hi = t1 if pd.isna(t2) else (t2 if pd.isna(t1) else min(t1, t2))
                if pd.notna(hi) and not lo < hi:
                    continue
                a_, b_ = sorted((s1, s2))
                parts.append((a_, b_, "same_promoter_group", lo, hi, np.nan, f"promoter group {grp}", built_at, code_commit))
    return pd.DataFrame(parts, columns=EDGE_COLUMNS) if parts else _empty()


# ---- storage ----------------------------------------------------------------------------------------------
def write_edges(edges: pd.DataFrame, edge_type: str, kg_dir, version: str) -> Path:
    """Atomic, versioned write to <kg_dir>/edges/<edge_type>__<version>.parquet. Never overwrites an existing file."""
    for label, name in (("edge_type", edge_type), ("version", version)):
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", name) or ".." in name:
            raise ValueError(f"{label} {name!r} must be a plain name (letters, digits, _ . -)")
    out_dir = Path(kg_dir) / "edges"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{edge_type}__{version}.parquet"
    if path.exists():
        raise FileExistsError(f"{path} exists: a rebuild must use a new version")
    tmp = path.with_suffix(".parquet.tmp")
    edges.to_parquet(tmp, index=False)
    os.replace(tmp, path)
    return path
