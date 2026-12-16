"""Window index, gap rule, fold cutoffs and replay (PRISM_PREREG 1.2, 3).

A window is WINDOW input rows ending at `end` (an index into a series' input rows). Segments are the runs of input rows
with no gap above GAP_DAYS between neighbours; each segment is its own series for the stride anchor: its first window
ends at its row 249 and then every STRIDE rows.
"""
from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass
from datetime import date

import numpy as np

from prism.corpus import GAP_DAYS

WINDOW = 250
STRIDE = 5
EMBARGO_SESSIONS = 60
TEST_YEARS = tuple(range(2015, 2026))      # 2015..2025; the 2027 fold uses the 2026 cutoff (D1)


@dataclass
class WindowIndex:
    series_id: np.ndarray     # int32
    end: np.ndarray           # int32, input-row index of the window's last row
    end_date: np.ndarray      # datetime64[D], the window's last date

    def __len__(self):
        return len(self.end)

    def take(self, mask_or_idx) -> "WindowIndex":
        return WindowIndex(self.series_id[mask_or_idx], self.end[mask_or_idx], self.end_date[mask_or_idx])


def segments(dates) -> list[tuple[int, int]]:
    """[start, stop) runs of input rows with no gap above GAP_DAYS calendar days between neighbours."""
    n = len(dates)
    if n == 0:
        return []
    cuts = np.nonzero(np.diff(dates).astype(np.int64) > GAP_DAYS)[0] + 1
    edges = [0, *cuts.tolist(), n]
    return list(zip(edges[:-1], edges[1:]))


def build_index(series_list) -> WindowIndex:
    ids, ends, edates = [], [], []
    for sid, s in enumerate(series_list):
        bad = ~np.isfinite(s.values[:, :4].astype(np.float32)).all(axis=1) if len(s.dates) else np.empty(0, bool)
        csum = np.concatenate([[0], np.cumsum(bad)])
        for a, b in segments(s.dates):
            e = np.arange(a + WINDOW - 1, b, STRIDE)
            if not len(e):
                continue
            e = e[(csum[e + 1] - csum[e + 1 - WINDOW]) == 0]         # no NaN row inside the window
            ids.append(np.full(len(e), sid, np.int32))
            ends.append(e.astype(np.int32))
            edates.append(s.dates[e])
    if not ids:
        return WindowIndex(np.empty(0, np.int32), np.empty(0, np.int32), np.empty(0, "datetime64[D]"))
    return WindowIndex(np.concatenate(ids), np.concatenate(ends), np.concatenate(edates))


def _d64(x) -> np.datetime64:
    return np.datetime64(x, "D")


def eligible(index: WindowIndex, cutoff) -> WindowIndex:
    """Windows whose LAST date is strictly before the cutoff."""
    return index.take(index.end_date < _d64(cutoff))


def cutoff_for(test_year: int, sessions) -> date:
    """The session 60 sessions before the first session of the test year."""
    sessions = list(sessions)
    i = bisect_left(sessions, date(test_year, 1, 1))
    if i < EMBARGO_SESSIONS:
        raise ValueError(f"fewer than {EMBARGO_SESSIONS} sessions before {test_year}")
    return sessions[i - EMBARGO_SESSIONS]


def fold_cutoff(fold_year: int, sessions) -> date:
    """Cutoff of a fold. The 2027 fold uses the 2026 cutoff (PRISM_PREREG D1)."""
    return cutoff_for(2026 if fold_year == 2027 else fold_year, sessions)


def replay(index: WindowIndex, prev_cutoff, frac: float = 0.2, seed: int = 0) -> WindowIndex:
    """frac of the windows eligible at the PREVIOUS cutoff, uniformly without replacement, deterministic for a seed."""
    pool = eligible(index, prev_cutoff)
    k = int(round(frac * len(pool)))
    pick = np.sort(np.random.default_rng(seed).choice(len(pool), size=k, replace=False))
    return pool.take(pick)


def concat(a: WindowIndex, b: WindowIndex) -> WindowIndex:
    """Windows of a then b (same series list)."""
    return WindowIndex(np.concatenate([a.series_id, b.series_id]), np.concatenate([a.end, b.end]),
                       np.concatenate([a.end_date, b.end_date]))
