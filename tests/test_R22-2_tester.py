"""TESTER edge cases for R22-2 round 1: the M4-only tie-safe forms (scripts/m4_inputs.py tiesafe_indicators, tiesafe_panel) with missing
bars, ties, flat stretches and odd scales. Synthetic bars only."""
import numpy as np
import pandas as pd
import pytest

from scripts import m4_inputs, run_baselines
from signals.indicators import compute_indicators

TICK = 0.05
N = 400
KS = (0.1, 1 / 3, 1 / 7, 0.7, 1 / 100, 3.7)


def _bars(tick: bool, seed=3, n=N):
    rng = np.random.default_rng(seed)
    c = 100 + np.cumsum(rng.normal(0, 1, n))
    o = c + rng.normal(0, 0.3, n)
    h = np.maximum(o, c) + rng.uniform(0, 1, n)
    lo = np.minimum(o, c) - rng.uniform(0, 1, n)
    if tick:
        c, o, h, lo = (np.round(x / TICK) * TICK for x in (c, o, h, lo))
    return pd.DataFrame({"date": pd.bdate_range("2021-01-01", periods=n), "open": o, "high": h, "low": lo, "close": c,
                         "volume": rng.integers(10_000, 100_000, n).astype(float)})


def _scaled(d, k):
    s = d.copy()
    s[["open", "high", "low", "close"]] *= k
    s["volume"] /= k
    return s


def _diff(a, b):
    miss = int((a.isna() != b.isna()).sum())
    both = a.notna() & b.notna()
    return miss, float((a[both] - b[both]).abs().max()) if both.any() else 0.0


def _with_gaps(d):
    """Missing prices as prepare_ohlcv leaves them (non-positive -> NaN): a few highs and lows, a few closes, one whole bar."""
    d = d.copy()
    d.loc[[50, 51, 120, 300], ["high", "low"]] = np.nan
    d.loc[[200, 201, 202], "close"] = np.nan
    d.loc[[250], ["open", "high", "low", "close"]] = np.nan
    return d


def test_with_missing_bars_and_no_ties_the_tiesafe_forms_equal_the_m3_forms_exactly():
    d = _with_gaps(_bars(tick=False))
    ts, m3 = m4_inputs.tiesafe_indicators(d), compute_indicators(d)
    for new, old in (("adx_14_tiesafe", "adx_14"), ("bb_position_tiesafe", "bb_position")):
        assert _diff(ts[new], m3[old]) == (0, 0.0), new


def test_tick_bars_with_ties_a_flat_stretch_and_missing_bars_are_scale_free_where_the_m3_adx_is_not():
    d = _bars(tick=True)
    d.loc[300:330, ["open", "high", "low", "close"]] = d.loc[300, "close"]
    d.loc[[100, 101], ["high", "low"]] = np.nan
    d.loc[[150], "close"] = np.nan
    base, m3 = m4_inputs.tiesafe_indicators(d), compute_indicators(d)
    m3_moved = False
    for k in KS:
        t, m = m4_inputs.tiesafe_indicators(_scaled(d, k)), compute_indicators(_scaled(d, k))
        miss, diff = _diff(base["adx_14_tiesafe"], t["adx_14_tiesafe"])
        assert miss == 0 and diff <= 1e-9, ("adx", k, miss, diff)
        miss, diff = _diff(base["bb_position_tiesafe"], t["bb_position_tiesafe"])
        assert miss == 0 and diff <= 1e-5, ("bb", k, miss, diff)
        m3_moved |= _diff(m3["adx_14"], m["adx_14"])[1] > 1e-6
    assert m3_moved, "the bars must contain ties that move the M3 adx_14, or this test proves nothing"


def test_tiesafe_is_causal_with_missing_bars():
    d = _with_gaps(_bars(tick=True))
    full = m4_inputs.tiesafe_indicators(d)
    for cut in (52, 121, 203, 251, 399):
        pd.testing.assert_frame_equal(m4_inputs.tiesafe_indicators(d.iloc[:cut]), full.iloc[:cut])


def test_the_first_bar_after_a_flat_stretch_has_a_value_again():
    d = _bars(tick=True)
    d.loc[300:330, ["open", "high", "low", "close"]] = d.loc[300, "close"]
    d.loc[331, "close"] = d.loc[300, "close"] + TICK
    ts = m4_inputs.tiesafe_indicators(d)
    assert ts["bb_position_tiesafe"].iloc[319:331].isna().all()
    assert ts["bb_position_tiesafe"].iloc[331] == 1.0                      # one tick above a flat window: at the upper band


def test_tiesafe_panel_takes_the_decision_dates_own_bar_like_indicator_panel():
    d = _bars(tick=True)
    holes = d.drop(index=[300, 301]).reset_index(drop=True)                # no bar on two dates
    loader = {"AAA": holes, "BBB": None}.get
    want = pd.DataFrame({"decision_date": pd.to_datetime([d.loc[299, "date"], d.loc[300, "date"], d.loc[302, "date"]] * 2),
                         "symbol": ["AAA"] * 3 + ["BBB"] * 3})
    got = m4_inputs.tiesafe_panel(want, loader=loader).set_index(["symbol", "decision_date"])
    m3 = run_baselines.indicator_panel(want, loader=loader).set_index(["symbol", "decision_date"])
    for new, old in (("adx_14_tiesafe", "adx_14"), ("bb_position_tiesafe", "bb_position")):
        assert (got[new].isna() == m3.loc[got.index, old].isna()).all(), new
    assert got.loc[("AAA", d.loc[300, "date"])].isna().all() and got.loc["BBB"].isna().all().all()
    assert got.loc[("AAA", d.loc[299, "date"])].notna().all() and got.loc[("AAA", d.loc[302, "date"])].notna().all()


@pytest.mark.xfail(strict=True, reason="R22-2 round 1 TESTER finding: the ADX tie rule is scaled by the PREVIOUS CLOSE; when that close is "
                                       "missing, a tie falls back to the rounding-decided comparison and adx_14_tiesafe moves with k")
def test_a_tie_on_a_day_whose_previous_close_is_missing_is_still_a_tie():
    rng = np.random.default_rng(5)
    n = 200
    c = np.round((50 + np.cumsum(rng.normal(0, 0.5, n))) / TICK) * TICK
    h, lo = c + 0.35, c - 0.35
    h[100], lo[100] = h[99] + 0.15, lo[99] - 0.15                         # the high rises exactly as much as the low falls
    d = pd.DataFrame({"date": pd.bdate_range("2021-01-01", periods=n), "open": c, "high": h, "low": lo, "close": c, "volume": 1e5})
    d.loc[99, "close"] = np.nan
    base = m4_inputs.tiesafe_indicators(d)
    for k in (0.1, 1 / 3, 0.7):
        miss, diff = _diff(base["adx_14_tiesafe"], m4_inputs.tiesafe_indicators(_scaled(d, k))["adx_14_tiesafe"])
        assert miss == 0 and diff <= 1e-9, (k, diff)
