"""Series loading (PRISM_PREREG 1.2 and 2): one float16 array (rows, 6) and a date array per series.

Columns: log(open/prev close), log(high/prev close), log(low/prev close), log(close/prev close), log(1+volume),
volume-missing flag. A row whose prices cannot be computed holds NaN in the four price columns and is never filled;
the window index excludes every window that contains one. The first row of a series, and the first row after a gap of
more than GAP_DAYS calendar days, have no previous close in their segment and give no input row.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

import config

GAP_DAYS = 30
N_VALUES = 6

NSE_COLUMNS = ("DATE", "ADJ_OPEN", "ADJ_HIGH", "ADJ_LOW", "ADJ_CLOSE", "ADJ_VOLUME")
US_COLUMNS = ("date", "open", "high", "low", "close", "volume")        # adj_close is ignored (PRISM_PREREG 2)

# The fixed list of 37 index series (PRISM_PREREG 2, D3), matched exactly.
INDEX_NAMES = (
    "Nifty 50", "Nifty 100", "Nifty 200", "Nifty 500", "Nifty Next 50", "Nifty Midcap 50", "Nifty Midcap Liquid 15",
    "Nifty Alpha 50", "Nifty High Beta 50", "Nifty Low Volatility 50", "Nifty100 Equal Weight",
    "Nifty100 Liquid 15", "Nifty50 Value 20", "Nifty Dividend Opportunities 50", "Nifty Growth Sectors 15",
    "Nifty Shariah 25", "Nifty50 Shariah", "Nifty500 Shariah", "Nifty Auto", "Nifty Bank", "Nifty CPSE",
    "Nifty Commodities", "Nifty Energy", "Nifty FMCG", "Nifty Financial Services", "Nifty IT",
    "Nifty India Consumption", "Nifty Infrastructure", "Nifty MNC", "Nifty Media", "Nifty Metal", "Nifty PSE",
    "Nifty PSU Bank", "Nifty Pharma", "Nifty Private Bank", "Nifty Realty", "Nifty Services Sector",
)


@dataclass
class Series:
    name: str
    values: np.ndarray        # float16, (n, 6)
    dates: np.ndarray         # datetime64[D], (n,)  date of each input row


def signalforge_dir() -> Path:
    if config.SIGNALFORGE_OHLCV_DIR is None:
        raise RuntimeError("SIGNALFORGE_OHLCV_DIR is not set: set the environment variable (or .env) to the folder of "
                           "the US daily files. There is no default path.")
    return Path(config.SIGNALFORGE_OHLCV_DIR)


def build_series(dates, open_, high, low, close, volume, name: str = "") -> Series:
    """Raw daily rows (sorted by date) to a Series. Pure function of its arguments."""
    dates = np.asarray(dates).astype("datetime64[D]")
    o, h, l, c, v = (np.asarray(a, dtype=np.float64) for a in (open_, high, low, close, volume))
    n = len(dates)
    if n < 2:
        return Series(name, np.empty((0, N_VALUES), np.float16), np.empty(0, "datetime64[D]"))
    gap = np.diff(dates).astype(np.int64) > GAP_DAYS                 # gap[i-1]: rows i-1 and i are too far apart
    keep = np.ones(n - 1, bool) & ~gap                               # input row for raw row i = 1..n-1
    prev = c[:-1]
    vals = np.empty((n - 1, N_VALUES), np.float64)
    with np.errstate(invalid="ignore", divide="ignore"):
        ok = np.isfinite(prev) & (prev > 0)
        for k, x in enumerate((o[1:], h[1:], l[1:], c[1:])):
            good = ok & np.isfinite(x) & (x > 0)
            vals[:, k] = np.where(good, np.log(np.where(good, x, 1.0) / np.where(ok, prev, 1.0)), np.nan)
        row_ok = np.isfinite(vals[:, :4]).all(axis=1)
        vals[~row_ok, :4] = np.nan                                   # the whole row's prices are NaN, never filled
        vol = v[1:]
        missing = ~np.isfinite(vol) | (vol <= 0)                     # missing or 0 (or negative): flagged, held at 0
        vals[:, 4] = np.where(missing, 0.0, np.log1p(np.where(missing, 0.0, vol)))
        vals[:, 5] = missing.astype(np.float64)
    return Series(name, vals[keep].astype(np.float16), dates[1:][keep])


def _frame_to_series(df, cols, name):
    d, o, h, l, c, v = (df[x].to_numpy() for x in cols)
    order = np.argsort(d, kind="stable")
    return build_series(d[order], o[order], h[order], l[order], c[order], v[order].astype(np.float64), name)


def load_nse(limit: int | None = None) -> list[Series]:
    import pyarrow.parquet as pq
    files = sorted(Path(config.ADJUSTED_PRICES_DIR).glob("*.parquet"))
    out = []
    for f in files[: limit or None]:
        df = pq.read_table(f, columns=list(NSE_COLUMNS)).to_pandas()
        out.append(_frame_to_series(df, NSE_COLUMNS, f.stem))
    return out


def load_us(limit: int | None = None) -> list[Series]:
    import pandas as pd
    files = sorted(signalforge_dir().glob("*.csv"))
    out = []
    for f in files[: limit or None]:
        df = pd.read_csv(f, usecols=list(US_COLUMNS), parse_dates=["date"])
        out.append(_frame_to_series(df, US_COLUMNS, f.stem))
    return out


def load_indices(limit: int | None = None) -> list[Series]:
    import pandas as pd
    import pyarrow.parquet as pq
    names = INDEX_NAMES[: limit or None]
    frames = []
    for f in sorted(Path(config.RAW_DATA_DIR, "indices").glob("*.parquet")):
        t = pq.read_table(f, columns=["INDEX_NAME", "DATE", "OPEN", "HIGH", "LOW", "CLOSE", "VOLUME"]).to_pandas()
        frames.append(t[t["INDEX_NAME"].isin(names)])
    if not frames:
        return []
    df = pd.concat(frames, ignore_index=True)
    out = []
    for nm in names:
        sub = df[df["INDEX_NAME"] == nm]
        if len(sub):
            out.append(_frame_to_series(sub.rename(columns=str.lower), ("date", "open", "high", "low", "close", "volume"), nm))
    return out
