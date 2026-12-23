"""R22-2 (owner's order, 2026-12-08): multiplying one stock's whole adjusted price history by k and its adjusted volume by 1/k, as a later
split's backward adjustment does, must leave EVERY M4 model input unchanged, for that stock and for every other stock.

A synthetic market (110 stocks, so breadth has the 100 evaluable members it needs) is written as Stage 4 adjusted-price files, and every
input is built by the REAL code: signals.indicators.compute_indicators (through run_baselines.indicator_panel), the delivery and F&O
block functions (with delivery.load_price_panel), compute_breadth_features, vanta.m1.momentum_12_1, gates.liquidity.trailing_turnover_rank,
data.build_universe.build_year_universe, then scripts.m4_inputs.build_m4_inputs. Raw prices, raw volume, raw delivery quantity and raw
open interest are the same in both worlds (that is what a later split does). Pledging, circuits and flows are not built from adjusted
prices; they enter as fixed synthetic frames, identical in both worlds.

The test is parametrised over m4_inputs.M4_FEATURES itself: an input added later is tested automatically, and an input the test cannot
produce fails (it is never skipped). Negative controls: macd_delta, obv_trend and the raw fut_oi level must FAIL the same comparison.

Round 1 (2026-12-08): prices are on the NSE 0.05 tick (as real prices are), with days where the high rises exactly as much as the low
falls (an ADX tie), a 30-session flat stretch (a zero Bollinger width) and the scaled stock under Rs. 1; S002's turnover crosses S001's
so the ranks move. adx_14 and bb_position are then negative controls too (rounding decides a tie, and the scale changes the rounding);
their M4-only tie-safe forms must pass. Scaling by 2 or 1/2 is exact in floating point and can never flip a tie, so those two controls
must fail for at least one k, not for every k.

Known rounding limits (LEAD, Round 1 item 4), the only looser tolerances:
- bb_position_tiesafe: value to 1e-5 absolute (near-zero band width); missing or present must still match exactly.
- breadth (universe_pct_above_200dma) may move when a close equals its 200-day average to rounding; this market never hits that, so it
  is compared at the normal tolerance.
Constant by construction (compared, but cannot vary here): universe_n_evaluable (every one of the 110 stocks is evaluable on every
decision date)."""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import config
from data import build_universe
from features.blocks import breadth, delivery, fno
from gates.liquidity import trailing_turnover_rank
from pitstore.store import BLOCK_SPECS
from scripts import m4_inputs, run_baselines
from signals import indicators
from vanta import m1

N_STOCKS = 110
CANDS = [f"S{i:03d}" for i in range(6)]          # the names with delivery and F&O data, all candidates every week
SCALED = "S001"
KS = (1 / 2, 1 / 10, 1 / 3, 2.0, 1 / 5, 1 / 7)
TICK = 0.05
FLAT = slice(700, 730)                            # a 30-session stretch where every price of the flat stocks is the same
ABS_LIMIT = {"bb_position_tiesafe": 1e-5}         # Round 1 item 4; nothing else is looser
CONSTANT_BY_CONSTRUCTION = {"universe_n_evaluable"}
SESSIONS = pd.bdate_range("2020-01-01", "2023-06-30")
DECISIONS = SESSIONS[(SESSIONS >= "2022-03-01")][::10]
REL, ABS = 1e-9, 1e-12
# Ranks, flags, counts and calendar fields: exactly equal.
EXACT = {"liquidity_rank", "univ_rank", "fno_in_ban", "fno_ban_new_entry", "fno_ban_days_20d", "fut_days_to_expiry", "is_no_band",
         "band_is_inferred", "hit_upper_circuit", "hit_lower_circuit", "pledge_rising", "pledging_age_days", "universe_n_evaluable"}


# ---------------------------------------------------------------------------------------------------------------- the synthetic market
def _raw_market(seed=7):
    """Raw bars on the 0.05 tick, in integer ticks then x 0.05 (as NSE prints them). Each stock has its own level and volume scale;
    S001 (the scaled stock) trades under Rs. 1 for its whole history and is flat (open = high = low = close) for 30 sessions, as is every
    fifth stock; S002's volume ramps so its turnover goes from 0.3x to 2x S001's, crossing it."""
    rng = np.random.default_rng(seed)
    out = {}
    n = len(SESSIONS)
    for i in range(N_STOCKS):
        s = f"S{i:03d}"
        if s == SCALED:                                  # a walk between 8 and 19 ticks (Rs. 0.40 to 0.95), reflected at both ends
            c = np.empty(n, dtype=np.int64)
            c[0] = 14
            for t, d in enumerate(rng.integers(-1, 2, n - 1), start=1):
                c[t] = c[t - 1] + d if 8 <= c[t - 1] + d <= 19 else c[t - 1] - d
        else:
            c = np.maximum(400 + 300 * i + np.cumsum(rng.integers(-6, 7, n)), 50)
        h = c + rng.integers(0, 4, n)
        lo = np.maximum(c - rng.integers(0, 4, n), 1)
        o = np.clip(np.r_[c[0], c[:-1]] + rng.integers(-2, 3, n), lo, h)
        if i % 5 == 1:
            c[FLAT] = h[FLAT] = lo[FLAT] = o[FLAT] = c[FLAT.start]
        volume = np.round(rng.lognormal(16.5 if s == SCALED else 10 + 0.03 * i, 0.4, n))     # S001: mid-table turnover
        out[s] = pd.DataFrame({"SYMBOL": s, "DATE": SESSIONS, "OPEN": o * TICK, "HIGH": h * TICK, "LOW": lo * TICK, "CLOSE": c * TICK,
                               "VOLUME": volume})
    a, b = out[SCALED], out["S002"]
    ratio = (a["CLOSE"] * a["VOLUME"]).mean() / (b["CLOSE"] * b["VOLUME"]).mean()
    b["VOLUME"] = np.round(b["VOLUME"] * ratio * np.linspace(0.3, 2.0, n))
    return out


def _raw_market_offtick(seed=7):
    """Raw (unadjusted) bars per stock: a random walk with its own level and its own volume scale, so turnovers never tie."""
    rng = np.random.default_rng(seed)
    out = {}
    n = len(SESSIONS)
    for i in range(N_STOCKS):
        s = f"S{i:03d}"
        close = (20 + 30 * i) * np.exp(np.cumsum(rng.normal(0.0003, 0.02, n)))
        prev = np.r_[close[0], close[:-1]]
        open_ = prev * np.exp(rng.normal(0, 0.005, n))
        high = np.maximum(open_, close) * (1 + rng.uniform(0.001, 0.02, n))
        low = np.minimum(open_, close) * (1 - rng.uniform(0.001, 0.02, n))
        volume = np.round(rng.lognormal(10 + 0.03 * i, 0.4, n))
        out[s] = pd.DataFrame({"SYMBOL": s, "DATE": SESSIONS, "OPEN": open_, "HIGH": high, "LOW": low, "CLOSE": close,
                               "VOLUME": volume})
    return out


def _write_adjusted(raw, directory, scaled=None, k=1.0):
    """Stage 4 files. No real action anywhere, so ADJ_* = raw; the scaled stock's ADJ prices are x k and ADJ_VOLUME / k over its WHOLE
    history (a later split), its raw columns unchanged."""
    directory.mkdir(parents=True, exist_ok=True)
    for s, f in raw.items():
        f = f.copy()
        kk = k if s == scaled else 1.0
        for c in ("OPEN", "HIGH", "LOW", "CLOSE"):
            f[f"ADJ_{c}"] = f[c] * kk
        f["ADJ_VOLUME"] = f["VOLUME"] / kk
        f.to_parquet(directory / f"{s}.parquet", index=False)


def _raw_side_inputs(raw, seed=11):
    """Raw delivery observations and raw F&O day summaries for the candidate names (unchanged by a split), and the non-price blocks."""
    rng = np.random.default_rng(seed)
    deliv, summ = {}, {}
    for s in CANDS:
        v = raw[s]["VOLUME"].to_numpy()
        qty = np.round(v * rng.uniform(0.2, 0.8, len(v)))
        deliv[s] = pd.DataFrame({"date": SESSIONS, "deliv_qty": qty, "deliv_per": np.round(qty / v * 100, 2), "volume": v})
        oi = np.round(rng.lognormal(12, 0.3, len(v)))
        near = np.round(oi * rng.uniform(0.5, 0.95, len(v)))
        put = np.round(rng.lognormal(10, 0.3, len(v)))
        summ[s] = pd.DataFrame({"date": SESSIONS, "fut_oi_raw": oi, "near_oi": near, "next_oi": oi - near,
                                "days_to_expiry": (np.arange(len(v)) % 22).astype(float), "put_oi": put,
                                "call_oi": np.round(put * rng.uniform(0.5, 2.0, len(v)))})
    ban_dates = {s: set(SESSIONS[rng.uniform(size=len(SESSIONS)) < 0.05]) for s in CANDS}
    other = {}
    for b in ("pledging", "circuits"):
        spec = BLOCK_SPECS[b]
        f = pd.MultiIndex.from_product([CANDS, SESSIONS], names=["symbol", "date"]).to_frame(index=False)
        for c in spec.value_columns:
            f[c] = rng.integers(0, 3, len(f)).astype(float) if c in EXACT else rng.normal(size=len(f))
        for c in spec.flag_columns:
            f[c] = False
        if spec.source_column:
            f[spec.source_column] = f["date"] - pd.Timedelta(days=60)
        other[b] = f
    fl = pd.DataFrame({"date": SESSIONS, "source_date": SESSIONS - pd.Timedelta(days=1)})
    for c in BLOCK_SPECS["flows_fii"].value_columns:
        fl[c] = rng.normal(size=len(fl))
    fl["is_missing_fii_flows"] = False
    other["flows_fii"] = fl
    return deliv, summ, ban_dates, other


def _world(tmp, raw, side, monkeypatch, scaled=None, k=1.0):
    """Every M4 input for every candidate row, built by the real code from this world's adjusted files."""
    adj = tmp / f"adj_{scaled}_{k:.6f}"
    _write_adjusted(raw, adj, scaled, k)
    for mod in (config, delivery, indicators):
        monkeypatch.setattr(mod, "ADJUSTED_PRICES_DIR", adj)
    monkeypatch.setattr(build_universe, "ADJUSTED_DIR", adj)
    deliv, summ, ban_dates, other = side

    frames = {"delivery": [], "fno": []}
    for s in CANDS:
        panel = delivery.load_price_panel(s)
        frames["delivery"].append(delivery.build_symbol_features(s, panel, deliv[s]))
        frames["fno"].append(fno.build_symbol_features(s, panel, summ[s], set(SESSIONS), ban_dates[s], set(SESSIONS)))
    blocks = {"delivery": pd.concat(frames["delivery"], ignore_index=True), "fno": pd.concat(frames["fno"], ignore_index=True), **other}
    members = {y: {f"S{i:03d}" for i in range(N_STOCKS)} for y in range(2020, 2024)}
    blocks["breadth"] = breadth.compute_breadth_features(breadth.load_adjusted_close_panel(adj), members, SESSIONS)

    # candidate features, as scripts.run_m1.build_candidates and run_m1.universe_ranks produce them
    every = build_universe.load_all_adjusted()
    liq = trailing_turnover_rank(every[["SYMBOL", "DATE", "ADJ_CLOSE", "ADJ_VOLUME"]], start=DECISIONS.min())
    univ = pd.concat([build_universe.build_year_universe(every, y, build_universe.UNIVERSE_SIZE, build_universe.TRAILING_DAYS)
                      .assign(year=y) for y in sorted(set(DECISIONS.year))], ignore_index=True)
    univ = univ.rename(columns={"SYMBOL": "symbol", "RANK": "univ_rank"})[["year", "symbol", "univ_rank"]]
    rows = []
    for s in CANDS:
        px = pd.read_parquet(adj / f"{s}.parquet", columns=["DATE", "ADJ_CLOSE"])
        close = pd.Series(px["ADJ_CLOSE"].to_numpy(float), index=pd.DatetimeIndex(px["DATE"]))
        rows.append(pd.DataFrame({"decision_date": DECISIONS, "symbol": s, "mom": m1.momentum_12_1(close, DECISIONS).to_numpy()}))
    cands = pd.concat(rows, ignore_index=True).assign(year=lambda d: d["decision_date"].dt.year)
    cands = cands.merge(univ, on=["year", "symbol"], how="left").merge(
        liq.rename(columns={"date": "decision_date"})[["symbol", "decision_date", "liquidity_rank"]], on=["symbol", "decision_date"],
        how="left")

    def loader(spec, symbol, upto):
        f = blocks["fno" if spec.name in ("fno_oi", "fno_ban") else spec.name]
        if spec.scope == "symbol":
            f = f[f["symbol"] == symbol]
        return f[pd.to_datetime(f["date"]) <= pd.Timestamp(upto)].reset_index(drop=True)

    panel, _ = m4_inputs.build_m4_inputs(cands, SESSIONS, loader=loader)
    ind = run_baselines.indicator_panel(cands[["decision_date", "symbol"]])
    controls = ind[["decision_date", "symbol", "macd_delta", "obv_trend", "adx_14", "bb_position"]].merge(
        blocks["fno"][["symbol", "date", "fut_oi"]].rename(columns={"date": "decision_date"}), on=["decision_date", "symbol"], how="left")
    key = ["decision_date", "symbol"]
    return panel.sort_values(key).reset_index(drop=True), controls.sort_values(key).reset_index(drop=True)


@pytest.fixture(scope="module")
def worlds(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    try:
        tmp = tmp_path_factory.mktemp("r22_2")
        raw = _raw_market()
        side = _raw_side_inputs(raw)
        out = {1.0: _world(tmp, raw, side, mp)}
        for k in KS:
            out[k] = _world(tmp, raw, side, mp, SCALED, k)
        return out
    finally:
        mp.undo()


# ---------------------------------------------------------------------------------------------------------------- the comparison
def mismatches(a: pd.Series, b: pd.Series, exact: bool, atol: float = ABS) -> list:
    """(row, base, scaled) for every row whose missingness differs or whose value moved beyond the tolerance."""
    na, nb = a.isna().to_numpy(), b.isna().to_numpy()
    x, y = a.to_numpy(float), b.to_numpy(float)
    bad = na != nb
    both = ~na & ~nb
    if exact:
        bad |= both & (x != y)
    else:
        bad |= both & ~np.isclose(y, x, rtol=REL, atol=atol)
    return [(int(i), float(x[i]), float(y[i])) for i in np.where(bad)[0]]


def test_the_feature_list_is_37_without_the_scale_dependent_columns():
    assert len(m4_inputs.M4_FEATURES) == 37
    for c in ("fut_oi", "macd_delta", "obv_trend", "adx_14", "bb_position"):
        assert c not in m4_inputs.M4_FEATURES and c in m4_inputs.DROPPED
    for c in ("adx_14_tiesafe", "bb_position_tiesafe"):
        assert c in m4_inputs.M4_FEATURES


@pytest.mark.parametrize("k", KS)
@pytest.mark.parametrize("col", m4_inputs.M4_FEATURES)
def test_scaling_one_stocks_adjusted_history_changes_no_input(worlds, col, k):
    base, scaled = worlds[1.0][0], worlds[k][0]
    assert col in base.columns and col in scaled.columns, f"{col}: the test could not produce this input"
    assert (base[["decision_date", "symbol"]] == scaled[["decision_date", "symbol"]]).all().all()
    own = base["symbol"] == SCALED
    assert base.loc[own, col].notna().any(), f"{col}: no value for the scaled stock, so the test proves nothing for it"
    bad = mismatches(base[col], scaled[col], col in EXACT, ABS_LIMIT.get(col, ABS))
    assert not bad, f"{col} k={k}: {len(bad)} rows differ, first {[(base.loc[i, 'symbol'], *v[1:]) for i, *v in [(b[0], *b) for b in bad[:3]]]}"


@pytest.mark.parametrize("k", KS)
@pytest.mark.parametrize("col", ["macd_delta", "obv_trend", "fut_oi"])
def test_negative_controls_fail_the_same_comparison(worlds, col, k):
    base, scaled = worlds[1.0][1], worlds[k][1]
    own = (base["symbol"] == SCALED).to_numpy()
    bad = mismatches(base[col], scaled[col], False)
    assert bad and all(own[i] for i, *_ in bad), f"{col} k={k}: the scale is not detected (or leaks into another stock)"


@pytest.mark.parametrize("col", ["adx_14", "bb_position"])
def test_tie_controls_fail_for_some_k_and_only_on_the_scaled_stock(worlds, col):
    """Round 1: the M3 forms of adx_14 and bb_position depend on rounding at a tie; the tick market must show it."""
    hit = []
    for k in KS:
        base, scaled = worlds[1.0][1], worlds[k][1]
        own = (base["symbol"] == SCALED).to_numpy()
        bad = mismatches(base[col], scaled[col], False, ABS_LIMIT.get(f"{col}_tiesafe", ABS))
        assert all(own[i] for i, *_ in bad), f"{col} k={k}: a change leaked into another stock"
        if bad:
            hit.append(k)
    assert hit, f"{col}: no k shows the tie problem, so the market does not test the tie-safe form"
    assert 2.0 not in hit and 0.5 not in hit                     # exact binary scaling cannot change a rounding


def test_the_market_has_ties_a_flat_stretch_a_stock_under_one_rupee_and_crossing_turnover():
    raw = _raw_market()
    a = raw[SCALED]
    up, down = a["HIGH"].diff(), -a["LOW"].diff()
    ticks_equal = (np.round(up / TICK) == np.round(down / TICK)) & (np.round(up / TICK) != 0)
    assert int(ticks_equal.sum()) >= 10, "the scaled stock needs ADX ties (high up exactly as much as low down)"
    assert a["CLOSE"].iloc[FLAT].nunique() == 1 and FLAT.stop - FLAT.start >= 20
    assert a["CLOSE"].max() < 1.0
    b = raw["S002"]
    ta, tb = (a["CLOSE"] * a["VOLUME"]).rolling(252).mean(), (b["CLOSE"] * b["VOLUME"]).rolling(252).mean()
    assert ((tb < ta).any() and (tb > ta).any())


def test_the_scaled_stocks_ranks_move_over_time(worlds):
    base = worlds[1.0][0]
    own = base[base["symbol"] == SCALED]
    assert own["liquidity_rank"].nunique() > 1, "liquidity_rank never moves, so the test cannot see a scale effect on it"
    assert own.groupby(own["decision_date"].dt.year)["univ_rank"].first().nunique() > 1


def _ohlcv(frame):
    return indicators.prepare_ohlcv(frame.assign(ADJ_OPEN=frame["OPEN"], ADJ_HIGH=frame["HIGH"], ADJ_LOW=frame["LOW"],
                                                 ADJ_CLOSE=frame["CLOSE"], ADJ_VOLUME=frame["VOLUME"]))


def test_tiesafe_forms_equal_the_m3_forms_without_near_ties():
    """Off-tick prices have no near-ties and no flat window: the tie-safe forms are then exactly the M3 values."""
    for s, frame in list(_raw_market_offtick().items())[:8]:
        o = _ohlcv(frame)
        m3 = indicators.compute_indicators(o)
        ts = m4_inputs.tiesafe_indicators(o)
        pd.testing.assert_series_equal(ts["adx_14_tiesafe"], m3["adx_14"], check_names=False, check_exact=True)
        pd.testing.assert_series_equal(ts["bb_position_tiesafe"], m3["bb_position"], check_names=False, check_exact=True)


def test_tiesafe_forms_are_causal_truncation_changes_nothing():
    o = _ohlcv(_raw_market()[SCALED])
    full = m4_inputs.tiesafe_indicators(o)
    for n in (25, 120, 705, 731, 800):
        cut = m4_inputs.tiesafe_indicators(o.iloc[:n])
        pd.testing.assert_frame_equal(cut, full.iloc[:n], check_exact=True)


def test_tiesafe_flat_window_is_missing_and_a_tie_gives_no_directional_move():
    o = _ohlcv(_raw_market()[SCALED])
    ts = m4_inputs.tiesafe_indicators(o)
    flat_end = FLAT.start + 19                                       # the first row whose 20-close window is all flat
    assert ts["bb_position_tiesafe"].iloc[flat_end:FLAT.stop].isna().all()
    assert ts["bb_position_tiesafe"].iloc[FLAT.start - 1:flat_end].notna().all()


def test_the_non_price_builders_read_only_DATE_from_the_adjusted_files():
    """Round 1 item 7: pledging, circuits and flows enter the scale test as fixed frames; that is right only while their builders read
    nothing scale-bearing from the Stage 4 files. Forward amendment 6: circuits also reads the three RAW prices of the no-band rule, which
    a later split does not change; exactly these three, so an adjusted column still fails here."""
    from features.blocks import circuits
    assert circuits.PRICE_COLUMNS == ["HIGH", "LOW", "PREV_CLOSE"]
    allowed = {"pledging": 'columns=["DATE"]', "circuits": 'columns=["DATE", *PRICE_COLUMNS]'}
    root = Path(__file__).resolve().parents[1] / "features" / "blocks"
    for name in ("pledging", "circuits"):
        src = (root / f"{name}.py").read_text(encoding="utf-8")
        reads = [l for l in src.splitlines() if "ADJUSTED_PRICES_DIR /" in l]
        assert reads and all(allowed[name] in l for l in reads), (name, reads)
        assert "ADJ_" not in src, name
    flows = (root / "flows.py").read_text(encoding="utf-8")
    assert "ADJUSTED_PRICES_DIR" not in flows and "ADJ_" not in flows


def test_a_tie_is_a_tie_when_the_previous_close_is_missing():
    """Round 2 (TESTER MEDIUM): the tie threshold must come from prices that exist whenever up_move does (the two highs), not from the
    previous close, which can be missing while the highs and lows exist."""
    rng = np.random.default_rng(5)
    n = 200
    c = np.round((50 + np.cumsum(rng.normal(0, 0.5, n))) / TICK) * TICK
    h, lo = c + 0.35, c - 0.35
    h[100], lo[100] = h[99] + 0.15, lo[99] - 0.15                         # the high rises exactly as much as the low falls
    d = pd.DataFrame({"date": pd.bdate_range("2021-01-01", periods=n), "open": c, "high": h, "low": lo, "close": c, "volume": 1e5})
    d.loc[99, "close"] = np.nan
    base = m4_inputs.tiesafe_indicators(d)["adx_14_tiesafe"]
    for k in (0.1, 1 / 3, 0.7, 1 / 7):
        s = d.assign(**{x: d[x] * k for x in ("open", "high", "low", "close")}, volume=d["volume"] / k)
        assert mismatches(base, m4_inputs.tiesafe_indicators(s)["adx_14_tiesafe"], False) == [], k
