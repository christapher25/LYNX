"""R22-2 (owner's order, 2026-12-08): multiplying one stock's whole adjusted price history by k and its adjusted volume by 1/k, as a later
split's backward adjustment does, must leave EVERY M4 model input unchanged, for that stock and for every other stock.

A synthetic market (110 stocks, so breadth has the 100 evaluable members it needs) is written as Stage 4 adjusted-price files, and every
input is built by the REAL code: signals.indicators.compute_indicators (through run_baselines.indicator_panel), the delivery and F&O
block functions (with delivery.load_price_panel), compute_breadth_features, vanta.m1.momentum_12_1, gates.liquidity.trailing_turnover_rank,
data.build_universe.build_year_universe, then scripts.m4_inputs.build_m4_inputs. Raw prices, raw volume, raw delivery quantity and raw
open interest are the same in both worlds (that is what a later split does). Pledging, circuits and flows are not built from adjusted
prices; they enter as fixed synthetic frames, identical in both worlds.

The test is parametrised over m4_inputs.M4_FEATURES itself: an input added later is tested automatically, and an input the test cannot
produce fails (it is never skipped). Negative controls: macd_delta, obv_trend and the raw fut_oi level must FAIL the same comparison."""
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
KS = (1 / 2, 1 / 10, 1 / 3, 2.0, 1 / 5)
SESSIONS = pd.bdate_range("2020-01-01", "2023-06-30")
DECISIONS = SESSIONS[(SESSIONS >= "2022-03-01")][::10]
REL, ABS = 1e-9, 1e-12
# Ranks, flags, counts and calendar fields: exactly equal.
EXACT = {"liquidity_rank", "univ_rank", "fno_in_ban", "fno_ban_new_entry", "fno_ban_days_20d", "fut_days_to_expiry", "is_no_band",
         "band_is_inferred", "hit_upper_circuit", "hit_lower_circuit", "pledge_rising", "pledging_age_days", "universe_n_evaluable"}


# ---------------------------------------------------------------------------------------------------------------- the synthetic market
def _raw_market(seed=7):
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

    panel, _ = m4_inputs.build_m4_inputs(cands, SESSIONS, loader=loader, indicators=run_baselines.indicator_panel)
    ind = run_baselines.indicator_panel(cands[["decision_date", "symbol"]])
    controls = ind[["decision_date", "symbol", "macd_delta", "obv_trend"]].merge(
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
def mismatches(a: pd.Series, b: pd.Series, exact: bool) -> list:
    """(row, base, scaled) for every row whose missingness differs or whose value moved beyond the tolerance."""
    na, nb = a.isna().to_numpy(), b.isna().to_numpy()
    x, y = a.to_numpy(float), b.to_numpy(float)
    bad = na != nb
    both = ~na & ~nb
    if exact:
        bad |= both & (x != y)
    else:
        bad |= both & ~np.isclose(y, x, rtol=REL, atol=ABS)
    return [(int(i), float(x[i]), float(y[i])) for i in np.where(bad)[0]]


def test_the_feature_list_is_37_without_the_three_scale_dependent_columns():
    assert len(m4_inputs.M4_FEATURES) == 37
    for c in ("fut_oi", "macd_delta", "obv_trend"):
        assert c not in m4_inputs.M4_FEATURES and c in m4_inputs.DROPPED


@pytest.mark.parametrize("k", KS)
@pytest.mark.parametrize("col", m4_inputs.M4_FEATURES)
def test_scaling_one_stocks_adjusted_history_changes_no_input(worlds, col, k):
    base, scaled = worlds[1.0][0], worlds[k][0]
    assert col in base.columns and col in scaled.columns, f"{col}: the test could not produce this input"
    assert (base[["decision_date", "symbol"]] == scaled[["decision_date", "symbol"]]).all().all()
    own = base["symbol"] == SCALED
    assert base.loc[own, col].notna().any(), f"{col}: no value for the scaled stock, so the test proves nothing for it"
    bad = mismatches(base[col], scaled[col], col in EXACT)
    assert not bad, f"{col} k={k}: {len(bad)} rows differ, first {[(base.loc[i, 'symbol'], *v[1:]) for i, *v in [(b[0], *b) for b in bad[:3]]]}"


@pytest.mark.parametrize("k", KS)
@pytest.mark.parametrize("col", ["macd_delta", "obv_trend", "fut_oi"])
def test_negative_controls_fail_the_same_comparison(worlds, col, k):
    base, scaled = worlds[1.0][1], worlds[k][1]
    own = (base["symbol"] == SCALED).to_numpy()
    bad = mismatches(base[col], scaled[col], False)
    assert bad and all(own[i] for i, *_ in bad), f"{col} k={k}: the scale is not detected (or leaks into another stock)"
