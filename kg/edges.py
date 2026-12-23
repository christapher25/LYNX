"""R-GAT edges that K2 builds: same_sector (from announcement INDUSTRY), corr_knn (from trailing prices), a reader for verified
promoter rows, and an `index_comembership` slot that reports absent (N1 not built).

Rules shared by every builder:
  * an edge is valid on [valid_from, valid_to): valid_from inclusive, valid_to EXCLUSIVE (NaT/None = open);
  * ids are opaque strings (symbols in the first build); undirected types are stored once with src < dst, corr_knn is directed;
  * missing is missing: no zero-fill, no "other" sector.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from loguru import logger

from data.publication import usable_from_series

_BUILT_COLUMNS = ["src", "dst", "edge_type", "valid_from", "valid_to", "weight", "source", "built_at", "code_commit"]
EDGE_COLUMNS = _BUILT_COLUMNS + ["src_isin", "dst_isin"]        # one schema for every type; a builder leaves the ISINs blank, attach_isins fills them
CORR_WINDOW = 120
CORR_MIN_VALID = 100
CORR_K = 8
SIDECAR_SUFFIX = ".json"


def _empty() -> pd.DataFrame:
    return pd.DataFrame({c: pd.Series(dtype="object") for c in EDGE_COLUMNS})


def _frame(parts: list) -> pd.DataFrame:
    return pd.DataFrame(parts, columns=_BUILT_COLUMNS).assign(src_isin=None, dst_isin=None)


def _d(x):
    return pd.Timestamp(x).normalize()


# ---- as_of ------------------------------------------------------------------------------------------------
def as_of(edges: pd.DataFrame, day, traded: set | None = None) -> pd.DataFrame:
    """Exactly the edges with valid_from <= day < valid_to (an open valid_to never ends).

    The delisted and suspended cap: `traded` is the set of symbols with a price bar ON `day` (traded_on), and an edge with either endpoint outside it is
    dropped. Nothing after `day` is read. K1's entity table must NOT be used for this: its spans end at a symbol's last session, so it already knows
    whether a suspended share traded again. WITHOUT `traded` NOTHING IS CAPPED, and the caller must cap."""
    t = _d(day)
    vf = pd.to_datetime(edges["valid_from"])
    vt = pd.to_datetime(edges["valid_to"])
    live = edges[(vf <= t) & (vt.isna() | (t < vt))]
    if traded is None:
        return live
    return live[live["src"].isin(traded) & live["dst"].isin(traded)]


def traded_on(close: pd.DataFrame, day) -> set:
    """The symbols with a price bar on `day`, from a close frame of sessions x symbols. Only that day's row is read; a day with no row trades nothing.
    An index with a timezone or a clock time is refused: it would match no day, so every edge would be dropped without a word."""
    index = pd.DatetimeIndex(pd.to_datetime(close.index))
    if index.tz is not None or not index.equals(index.normalize()):
        raise ValueError("traded_on: the close index must be plain dates, with no timezone and no clock time")
    row = close[index == _d(day)]
    return set(row.columns[row.notna().any(axis=0)])


def attach_isins(edges: pd.DataFrame, entities: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """(edges with src_isin and dst_isin from entity_at(symbol, valid_from), number of cells left blank). A symbol with no span on that date stays
    blank and is counted: never the nearest span, never a guess."""
    from kg.entities import entity_at                             # imported here: kg.entities imports this module
    by_symbol = {s: g for s, g in entities.groupby("symbol")}
    seen: dict = {}

    def isin(symbol, day):
        if (symbol, day) not in seen:
            found = entity_at(by_symbol[symbol], symbol, day) if symbol in by_symbol else None
            seen[(symbol, day)] = None if found is None else found.split(":", 1)[1]
        return seen[(symbol, day)]

    out = edges.copy()
    for side, column in (("src", "src_isin"), ("dst", "dst_isin")):
        out[column] = pd.Series([isin(s, d) for s, d in zip(out[side], out["valid_from"])], index=out.index, dtype="object")
    return out, int(out[["src_isin", "dst_isin"]].isna().sum().sum())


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
    df = _frame(parts)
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
    return _frame(parts)


# ---- slots that K2 does not fill --------------------------------------------------------------------------
def index_comembership_edges(*_args, **_kwargs):
    """Absent until N1 (dated constituent history). Returns (empty frame, status). Never approximated."""
    return _empty(), "absent"


def load_promoter_edges(path, built_at=None, code_commit: str = "unknown") -> pd.DataFrame:
    """same_promoter_group edges through K1's loader (kg/promoter.py), the one reader of the CSV: its rules decide what is used.
    Every row it skips is logged with its reason."""
    from kg.promoter import load_promoter_groups                  # imported here: kg.promoter imports this module
    edges, report = load_promoter_groups(path, built_at=built_at, code_commit=code_commit)
    for line, group, symbol, reason in report["skipped"]:
        logger.info(f"promoter row {line} ({group}/{symbol}) skipped: {reason}")
    return edges


# ---- storage ----------------------------------------------------------------------------------------------
# ---- the history a build or a run used -------------------------------------------------------------------------------
RAW_COLUMNS = ("DATE", "OPEN", "HIGH", "LOW", "CLOSE", "VOLUME")     # RAW prices: a later split rescales the ADJ_ ones of the whole past


def read_raw(adjusted_dir) -> dict:
    """{symbol: raw OHLCV frame} from the adjusted files (their unadjusted columns)."""
    return {f.stem: pd.read_parquet(f, columns=list(RAW_COLUMNS)) for f in sorted(Path(adjusted_dir).glob("*.parquet"))}


def read_actions(actions_dir) -> pd.DataFrame:
    parts = [pd.read_parquet(f, columns=["ex_date", "adjustment_factor"]).assign(symbol=f.stem) for f in sorted(Path(actions_dir).glob("*.parquet"))]
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=["symbol", "ex_date", "adjustment_factor"])


def history_fingerprint(raw: dict, actions: pd.DataFrame, end) -> str:
    """The hash of the raw price rows and the corporate actions dated BEFORE `end`. Rows, not files, which change with every refresh; a symbol
    with no row before `end` does not count."""
    cut = _d(end)
    h = hashlib.sha256()
    for sym in sorted(raw):
        f = raw[sym]
        days = pd.to_datetime(f["DATE"]).dt.normalize()
        keep = (days < cut).to_numpy()
        if not keep.any():
            continue
        order = days[keep].to_numpy().argsort(kind="stable")
        h.update(sym.encode("utf-8") + days[keep].to_numpy().astype("datetime64[D]")[order].astype("int64").tobytes())
        h.update(f.loc[keep, list(RAW_COLUMNS[1:])].to_numpy("float64")[order].tobytes())
    a = actions.assign(ex_date=pd.to_datetime(actions["ex_date"]).dt.normalize(), adjustment_factor=actions["adjustment_factor"].astype(float))
    a = a[a["ex_date"] < cut].sort_values(["symbol", "ex_date", "adjustment_factor"])
    h.update(a[["symbol", "ex_date", "adjustment_factor"]].to_csv(index=False, date_format="%Y-%m-%d").encode("utf-8"))
    return h.hexdigest()


def write_edges(edges: pd.DataFrame, edge_type: str, kg_dir, version: str, *, data_through=None, code_commit: str | None = None,
                history_fingerprint: str | None = None) -> Path:
    """Atomic, versioned write to <kg_dir>/edges/<edge_type>__<version>.parquet. Never overwrites an existing file.

    With the three keyword arguments (all or none) a sidecar <file>.json records the file's sha256, the code commit, the last date of the data the
    build read (`data_through`) and the history fingerprint. read_edges_checked refuses a file without one."""
    given = [data_through, code_commit, history_fingerprint]
    if any(v is not None for v in given) and any(v is None for v in given):
        raise ValueError("a sidecar needs data_through, code_commit and history_fingerprint together")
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
    if data_through is not None:
        side = Path(str(path) + SIDECAR_SUFFIX)
        rec = {"sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "code_commit": code_commit,
               "data_through": _d(data_through).date().isoformat(), "history_fingerprint": history_fingerprint}
        side.with_suffix(".tmp").write_text(json.dumps(rec, sort_keys=True, indent=2), encoding="utf-8")
        os.replace(side.with_suffix(".tmp"), side)
    return path


def read_edges_checked(kg_dir, edge_type: str, version: str, needed_through) -> tuple[pd.DataFrame, Path, dict]:
    """(edges, file, sidecar) of one prebuilt version. Refused: no sidecar, a file whose hash differs from it, or data that ends before
    `needed_through` (the edges would silently end early)."""
    path = Path(kg_dir) / "edges" / f"{edge_type}__{version}.parquet"
    try:
        rec = json.loads(Path(str(path) + SIDECAR_SUFFIX).read_text(encoding="utf-8"))
        sha, through = rec["sha256"], _d(rec["data_through"])
        data = path.read_bytes()
        actual = hashlib.sha256(data).hexdigest()
    except (OSError, ValueError, KeyError) as e:
        raise ValueError(f"{path.name}: the file or its sidecar is missing or unreadable ({e!r})") from e
    if actual != sha:
        raise ValueError(f"{path.name}: the file differs from the hash in its sidecar")
    if through < _d(needed_through):
        raise ValueError(f"{path.name}: built from data through {through.date()}, {_d(needed_through).date()} is needed")
    return pd.read_parquet(io.BytesIO(data)), path, rec      # parsed from the bytes that were hashed
