"""R27-P3 node features (PRISM_PREREG A1.1, A1.2 O-2/O-3): z from the frozen fold encoder, imputation and winsorisation fitted on the TRAINING fold only.

Nothing here reads a label; the caller passes y, ATR%_20 and h from M4's own label code. A symbol with no complete window has no z and is
absent from the candidates (never zero-filled).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from prism import normalise, windows

WIN_P, WIN_Q = 2.0, 98.0


# ---- z ----------------------------------------------------------------------------------------------------
def window_end_row(series, T) -> int | None:
    """Row index of the 250-row window that ENDS ON the decision date T (inclusive), or None when there is none:
    T is not a row of the series, fewer than 250 rows precede it, a gap above the gap rule sits inside it, or a row has a NaN price."""
    d = np.datetime64(pd.Timestamp(T).date(), "D")
    i = int(np.searchsorted(series.dates, d))
    if i >= len(series.dates) or series.dates[i] != d or i < windows.WINDOW - 1:
        return None
    lo = i - windows.WINDOW + 1
    if len(windows.segments(series.dates[lo:i + 1])) != 1:
        return None
    if not np.isfinite(series.values[lo:i + 1, :4].astype(np.float32)).all():
        return None
    return i


def encode_z(model, series_by_symbol: dict, pairs: list[tuple[str, object]], device: str = "cpu", batch: int = 256) -> tuple[np.ndarray, np.ndarray]:
    """z (n, 256) and ok (n,) for (symbol, T) pairs: the mean of the encoder's 50 output tokens, no mask, window ending at T.
    Rows without a window get NaN z and ok False: the caller drops them, they are never zero-filled."""
    import torch
    n = len(pairs)
    z = np.full((n, 256), np.nan, np.float32)
    ok = np.zeros(n, bool)
    xs, where = [], []
    for k, (sym, T) in enumerate(pairs):
        s = series_by_symbol.get(sym)
        e = None if s is None else window_end_row(s, T)
        if e is None:
            continue
        x, _ = normalise.normalise_window(s.values[e - windows.WINDOW + 1:e + 1].astype(np.float32), None)
        xs.append(x)
        where.append(k)
    model.eval()
    with torch.no_grad():
        for a in range(0, len(xs), batch):
            xb = torch.from_numpy(np.stack(xs[a:a + batch])).to(device)
            tokens = model.encode(xb, None)                       # (b, 50, 256), no mask
            z[where[a:a + batch]] = tokens.mean(dim=1).float().cpu().numpy()
    ok[where] = True
    return z, ok


# ---- imputation (O-2) -------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Imputer:
    columns: tuple
    medians: dict
    empty: tuple = ()             # owner item D-14: no value in the training fold, so held missing for the WHOLE fold, whatever arrives later

    def transform(self, df: pd.DataFrame) -> pd.DataFrame:
        """The columns with NaN replaced by the TRAINING median, plus one `<col>_missing` flag column per column (1.0 where it was NaN)."""
        out = {}
        for c in self.columns:
            col = pd.to_numeric(df[c], errors="raise").astype(float)
            if c in self.empty:
                col = col * np.nan
            out[c] = col.fillna(self.medians[c])
            out[f"{c}_missing"] = col.isna().astype(float)
        return pd.DataFrame(out, index=df.index)


EMPTY_AS_MISSING = "missing"             # owner item D-14, option A
EMPTY_CONSTANT = 0.0                     # what a held-empty column reads; its missing flag is 1 everywhere


def fit_imputer(train: pd.DataFrame, columns, empty_inputs: str | None = None) -> Imputer:
    """Medians of the training fold's values. A column with no value at all in the training fold has no median: that is an error, not a zero."""
    med, empty = {}, []
    for c in columns:
        v = pd.to_numeric(train[c], errors="raise").astype(float)
        if not v.notna().any():
            if empty_inputs != EMPTY_AS_MISSING:
                raise ValueError(f"column {c!r} has no value in the training fold: no median to impute with")
            empty.append(c)
            med[c] = EMPTY_CONSTANT
            continue
        med[c] = float(v.median())
    return Imputer(tuple(columns), med, tuple(empty))


def flag_mask(imputer: Imputer, z_dim: int = 256) -> np.ndarray:
    """True for the columns of build_x's x that are missing flags: they stay 0/1 and are never standardised (A1.7 C2)."""
    mask = np.zeros(z_dim + 2 * len(imputer.columns), bool)
    mask[z_dim + 1::2] = True                                                  # transform() emits (value, flag) pairs
    return mask


ATR_SESSIONS = 20                        # A1.1 step 3: ATR%_20
ATR_DEFINITION = "wilder20"              # owner item D-13, option A: Wilder's smoothing, as the house ATR(14), with 20


def atr_pct_20(rows: pd.DataFrame, bars) -> np.ndarray:
    """ATR over 20 sessions / close at T, a FRACTION (as vanta/gains.py), per (decision_date, symbol) of `rows`. `bars(symbol)` gives DATE,
    ADJ_HIGH, ADJ_LOW, ADJ_CLOSE. Only bars up to T are used; NaN with no bar on T or fewer than 20. It scales the gain; it is not an input."""
    out = np.full(len(rows), np.nan)
    days = pd.to_datetime(rows["decision_date"]).dt.normalize().to_numpy()
    for symbol, at in rows.reset_index(drop=True).groupby("symbol").indices.items():
        f = bars(symbol)
        if f is None or not len(f):
            continue
        f = f.assign(DATE=pd.to_datetime(f["DATE"]).dt.normalize()).drop_duplicates("DATE").sort_values("DATE").set_index("DATE")
        high, low, close = f["ADJ_HIGH"], f["ADJ_LOW"], f["ADJ_CLOSE"]
        prev = close.shift(1)
        true_range = pd.concat([high - low, (high - prev).abs(), (low - prev).abs()], axis=1).max(axis=1)
        atr = true_range.ewm(alpha=1 / ATR_SESSIONS, min_periods=ATR_SESSIONS, adjust=False).mean()
        out[at] = (atr / close.where(close > 0)).reindex(days[at]).to_numpy()
    return out


# ---- gain (O-3) -------------------------------------------------------------------------------------------
def gain(y, atr_pct_20, h: int) -> np.ndarray:
    """y / (ATR%_20 * sqrt(h)). NaN where y or ATR% is NaN or ATR% <= 0 (never a zero or a clipped stand-in)."""
    y = np.asarray(y, dtype=float)
    a = np.asarray(atr_pct_20, dtype=float)
    out = np.full(y.shape, np.nan)
    good = np.isfinite(y) & np.isfinite(a) & (a > 0)
    out[good] = y[good] / (a[good] * np.sqrt(h))
    return out


@dataclass(frozen=True)
class Winsor:
    lo: float
    hi: float

    def apply(self, g) -> np.ndarray:
        return np.clip(np.asarray(g, dtype=float), self.lo, self.hi)             # NaN stays NaN


def fit_winsor(train_gain) -> Winsor:
    """p2 and p98 of the TRAINING fold's finite gains."""
    g = np.asarray(train_gain, dtype=float)
    g = g[np.isfinite(g)]
    if not len(g):
        raise ValueError("no finite gain in the training fold")
    lo, hi = np.percentile(g, [WIN_P, WIN_Q])
    return Winsor(float(lo), float(hi))


def build_x(z: np.ndarray, ok: np.ndarray, panel: pd.DataFrame, imputer: Imputer) -> tuple[np.ndarray, np.ndarray]:
    """Node features x = [z (256), imputed M4 inputs, their missing flags] for the rows that have a z, and the boolean row mask kept.
    `panel` is aligned with z; rows with no window are dropped (candidate absent), never given a zero z."""
    keep = np.asarray(ok, bool)
    inp = imputer.transform(panel.iloc[np.nonzero(keep)[0]])
    return np.hstack([z[keep], inp.to_numpy(dtype=np.float32)]), keep
