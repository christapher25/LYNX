"""R22-1: M4 model inputs. A NEW path (pitstore/latest.py, scripts/m4_inputs.py): each block's latest row RELEASED by the decision
time (availability from store.compute_availability with the block's own spec; no blanket shift), taken as it is, absent when older
than MAX_AGE_SESSIONS; the raw fut_oi level left out (39 inputs); an all-empty or missing input refused. The M3 / paper-log path is
untouched (pinned). Synthetic frames everywhere except the real-data check, which skips without data."""
import dataclasses
import hashlib
import inspect
import os
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import config
from pitstore import latest, store
from pitstore.store import BLOCK_SPECS
from scripts import m4_inputs, run_baselines

ROOT = Path(__file__).resolve().parents[1]

# Calendar: a holiday on 2024-03-08 (Friday, no session), a Saturday special session on 2024-03-16, nothing after 2024-03-29.
SESSIONS = pd.DatetimeIndex([d for d in pd.bdate_range("2024-02-26", "2024-03-29") if d != pd.Timestamp("2024-03-08")]
                            + [pd.Timestamp("2024-03-16")]).sort_values()
SYMS = ["AAA", "BBB"]
BLOCKS = ("delivery", "fno_oi", "fno_ban", "pledging", "circuits", "flows_fii", "breadth")
SPECS = {b: BLOCK_SPECS[b] for b in BLOCKS}


def _frames(seed=0, sessions=SESSIONS):
    """One row per (symbol, session) for every block (market blocks: per session), random values, a few NaNs inside rows; pledging and
    flows carry source stamps that push some rows' availability later."""
    rng = np.random.default_rng(seed)
    out = {}
    for b, spec in SPECS.items():
        if spec.scope == "symbol":
            f = pd.MultiIndex.from_product([SYMS, sessions], names=["symbol", "date"]).to_frame(index=False)
        else:
            f = pd.DataFrame({"date": sessions})
        for c in spec.value_columns:
            f[c] = rng.normal(size=len(f)).round(6)
        for c in spec.flag_columns:
            f[c] = False
        if spec.source_column == "source_period_end":          # every 4th row describes a period ending 3 days AFTER the row date
            f[spec.source_column] = f["date"] - pd.Timedelta(days=40)
            f.loc[f.index % 4 == 0, spec.source_column] = f["date"] + pd.Timedelta(days=3)
        elif spec.source_column == "source_date":              # the reporting day: the row date itself on odd rows (-> next session)
            f[spec.source_column] = f["date"] - pd.Timedelta(days=1)
            f.loc[f.index % 2 == 1, spec.source_column] = f["date"]
        out[b] = f
    out["delivery"].loc[out["delivery"].index % 7 == 3, "delivery_pct"] = np.nan          # a NaN inside a row stays NaN
    return out


def _sel(frames, d, specs=SPECS, sessions=SESSIONS):
    return latest.select_latest(frames, specs, SYMS, d, sessions, before_nightly_run=False)


# ---------------------------------------------------------------------------------------------------------------- independent check
def _plain_availability(spec, row, sessions):
    """Availability date of one row by plain loops: the lag-th session after the row date, then pushed to the first session strictly
    after the source stamp if that is later. None = not within the calendar."""
    cal = [pd.Timestamp(s) for s in sessions]
    day = pd.Timestamp(row["date"]).normalize()
    if spec.lag_sessions:
        after = [s for s in cal if s > day]
        if len(after) < spec.lag_sessions:
            return None
        day = after[spec.lag_sessions - 1]
    src = row.get(spec.source_column) if spec.source_column else None
    if src is not None and pd.notna(src):
        nxt = [s for s in cal if s > pd.Timestamp(src)]
        if not nxt:
            return None
        day = max(day, nxt[0])
    return day


def expected_value(frames, block, symbol, d, column, sessions=SESSIONS, max_age=None):
    """The value the M4 input must hold, by plain loops: the latest row (by row date) released at or before d, if it is at most
    max_age sessions before d; else NaN."""
    max_age = latest.MAX_AGE_SESSIONS if max_age is None else max_age
    spec = SPECS[block]
    d = pd.Timestamp(d)
    best = None
    for _, row in frames[block].iterrows():
        if spec.scope == "symbol" and row["symbol"] != symbol:
            continue
        if pd.Timestamp(row["date"]) > d:
            continue
        av = _plain_availability(spec, row, sessions)
        if av is None or av > d:
            continue
        if best is None or pd.Timestamp(row["date"]) > pd.Timestamp(best["date"]):
            best = row
    if best is None:
        return np.nan
    age = sum(1 for s in sessions if pd.Timestamp(best["date"]) < pd.Timestamp(s) <= d)
    return np.nan if age > max_age else best[column]


def released_only_violations(select, frames, dates, sessions=SESSIONS):
    """Every value `select` returns against the plain-loop expectation, for every block column, symbol and date. Returns a list of
    mismatches (empty = the selection uses only released rows and the latest of them)."""
    bad = []
    for d in dates:
        got = select(frames, d).set_index("symbol")
        for b, spec in SPECS.items():
            for c in spec.value_columns:
                for s in SYMS:
                    e, g = expected_value(frames, b, s, d, c, sessions), got.loc[s, c]
                    if not ((pd.isna(e) and pd.isna(g)) or (pd.notna(e) and pd.notna(g) and float(e) == float(g))):
                        bad.append((str(pd.Timestamp(d).date()), b, s, c, e, g))
    return bad


def _poison_unreleased(frames, d, sessions=SESSIONS):
    """Every row NOT released by d (dated after d, or available after d) gets 999 in every value column."""
    out = {}
    for b, f in frames.items():
        spec = SPECS[b]
        f = f.copy()
        unreleased = [i for i, row in f.iterrows()
                      if pd.Timestamp(row["date"]) > pd.Timestamp(d)
                      or (lambda av: av is None or av > pd.Timestamp(d))(_plain_availability(spec, row, sessions))]
        for c in spec.value_columns:
            f.loc[unreleased, c] = 999.0
        out[b] = f
    return out


DATES = [pd.Timestamp(x) for x in ("2024-02-26", "2024-02-27", "2024-03-11", "2024-03-15", "2024-03-16", "2024-03-18", "2024-03-29")]


def test_2_every_value_is_the_latest_released_row():
    frames = _frames()
    assert released_only_violations(lambda f, d: _sel(f, d), frames, DATES) == []


def test_2_poisoning_every_unreleased_row_changes_nothing():
    frames = _frames()
    for d in DATES:
        clean = _sel(frames, d)
        poisoned = _sel(_poison_unreleased(frames, d), d)
        pd.testing.assert_frame_equal(clean, poisoned)
        assert not (poisoned.select_dtypes("number") == 999.0).any().any()


def _lag0(f, d):
    return _sel(f, d, specs={b: dataclasses.replace(s, lag_sessions=0, reason="") for b, s in SPECS.items()})


def _shift_all_one_session(f, d):
    """The blanket rule the owner rejected: every block read one session back."""
    prev = SESSIONS[SESSIONS < pd.Timestamp(d)]
    return _sel(f, prev[-1] if len(prev) else SESSIONS[0], specs={b: dataclasses.replace(s, lag_sessions=0, reason="")
                                                                   for b, s in SPECS.items()})


@pytest.mark.parametrize("mutant", [_lag0, _shift_all_one_session])
def test_2_mutants_fail_the_check(mutant):
    assert released_only_violations(mutant, _frames(), DATES[1:])


def test_2_lag0_mutant_is_caught_by_poisoning_too():
    frames, d = _frames(), DATES[3]
    assert (_lag0(_poison_unreleased(frames, d), d).select_dtypes("number") == 999.0).any().any()


# ---------------------------------------------------------------------------------------------------------------- calendar cases
def _row(sel, s="AAA"):
    return sel.set_index("symbol").loc[s]


def test_lagged_block_takes_the_previous_session_unlagged_takes_d():
    frames, d = _frames(), pd.Timestamp("2024-03-14")
    r = _row(_sel(frames, d))
    assert r["delivery_row_date"] == pd.Timestamp("2024-03-13") and r["delivery_age_sessions"] == 1
    assert r["fno_oi_row_date"] == pd.Timestamp("2024-03-13") and r["fno_oi_age_sessions"] == 1
    assert r["circuits_row_date"] == d and r["circuits_age_sessions"] == 0
    assert r["breadth_row_date"] == d and r["fno_ban_row_date"] == d


def test_decision_after_a_holiday():
    r = _row(_sel(_frames(), pd.Timestamp("2024-03-11")))                      # 03-08 was a holiday: previous session is 03-07
    assert r["delivery_row_date"] == pd.Timestamp("2024-03-07") and r["delivery_age_sessions"] == 1
    assert r["circuits_row_date"] == pd.Timestamp("2024-03-11")


def test_a_weekend_session():
    r = _row(_sel(_frames(), pd.Timestamp("2024-03-18")))                      # Monday after the Saturday session
    assert r["delivery_row_date"] == pd.Timestamp("2024-03-16")
    r = _row(_sel(_frames(), pd.Timestamp("2024-03-16")))                      # the Saturday session itself
    assert r["delivery_row_date"] == pd.Timestamp("2024-03-15") and r["circuits_row_date"] == pd.Timestamp("2024-03-16")


def test_first_session_in_the_calendar():
    r = _row(_sel(_frames(), SESSIONS[0]))
    assert pd.isna(r["delivery_pct_chg_5d"]) and r["delivery_row_absent"] and r["is_missing_delivery"]
    assert pd.isna(r["delivery_age_sessions"]) and pd.isna(r["delivery_row_date"])
    assert r["circuits_row_date"] == SESSIONS[0] and not r["circuits_row_absent"]


def test_source_stamps_push_availability_later():
    frames = _frames()
    d = pd.Timestamp("2024-03-14")
    p = frames["pledging"]
    row_d = p[(p["symbol"] == "AAA") & (p["date"] == d)].iloc[0]
    r = _row(_sel(frames, d))
    if row_d["source_period_end"] >= d:                                        # d's own filing is not public yet: an older row
        assert r["pledging_row_date"] < d
    fl = frames["flows_fii"]
    src_is_d = fl.loc[fl["date"] == d, "source_date"].iloc[0] == d
    assert (r["flows_fii_row_date"] < d) if src_is_d else (r["flows_fii_row_date"] == d)
    assert released_only_violations(lambda f, x: _sel(f, x), frames, [d]) == []


def test_stamp_push_case_is_present_in_the_fixture():
    frames, d = _frames(), pd.Timestamp("2024-03-14")
    fl = frames["flows_fii"]
    days = fl.loc[fl["source_date"] == fl["date"], "date"]
    assert len(days)
    d = days.iloc[3]
    r = _row(_sel(frames, d))
    assert r["flows_fii_row_date"] < d


# ---------------------------------------------------------------------------------------------------------------- age cap, NaN, fut_oi
def _sparse_delivery(last_row):
    frames = _frames()
    f = frames["delivery"]
    frames["delivery"] = f[f["date"] <= pd.Timestamp(last_row)].reset_index(drop=True)
    return frames


def test_age_cap_5_kept_6_absent():
    assert latest.MAX_AGE_SESSIONS == 5
    last = pd.Timestamp("2024-03-12")
    i = SESSIONS.get_loc(last)
    r5 = _row(_sel(_sparse_delivery(last), SESSIONS[i + 5]))
    assert r5["delivery_age_sessions"] == 5 and not r5["delivery_row_absent"] and r5["delivery_row_date"] == last
    r6 = _row(_sel(_sparse_delivery(last), SESSIONS[i + 6]))
    assert r6["delivery_row_absent"] and r6["is_missing_delivery"] and pd.isna(r6["delivery_pct_chg_20d"])
    assert pd.isna(r6["delivery_age_sessions"])


def test_nan_inside_the_latest_row_stays_nan_and_is_never_searched_back():
    frames = _frames()
    f = frames["delivery"]
    nan_rows = f[f["delivery_pct"].isna() & (f["symbol"] == "AAA")]
    row_date = nan_rows["date"].iloc[1]
    d = SESSIONS[SESSIONS.get_loc(row_date) + 1]
    r = _row(_sel(frames, d))
    assert r["delivery_row_date"] == row_date and pd.isna(r["delivery_pct"]) and not r["delivery_row_absent"]
    assert pd.notna(r["delivery_pct_chg_5d"])                                  # the rest of the row is used as it is


def test_truncating_data_and_calendar_after_d_changes_nothing():
    d = pd.Timestamp("2024-03-15")
    full = _sel(_frames(), d)
    cut_s = SESSIONS[SESSIONS <= d]
    cut_f = {b: f[f["date"] <= d].reset_index(drop=True) for b, f in _frames().items()}
    pd.testing.assert_frame_equal(full, _sel(cut_f, d, sessions=cut_s))


def test_m4_feature_list_is_the_m3_list_without_fut_oi():
    m3 = [*run_baselines.CAND_FEATURES, *[c for b in run_baselines.FEATURE_BLOCKS for c in BLOCK_SPECS[b].value_columns],
          *run_baselines.INDICATOR_FEATURES]
    # R22-2 (owner, 2026-12-08): macd_delta and obv_trend left too (price / volume units); round 1: adx_14 and bb_position replaced by
    # their tie-safe forms in the same place: 37 inputs
    swap = {"adx_14": "adx_14_tiesafe", "bb_position": "bb_position_tiesafe"}
    assert len(m4_inputs.M4_FEATURES) == 37 and "fut_oi" not in m4_inputs.M4_FEATURES
    assert m4_inputs.M4_FEATURES == [swap.get(c, c) for c in m3 if c not in ("fut_oi", "macd_delta", "obv_trend")]
    for c in ("fut_oi_chg_1d", "fut_oi_chg_5d", "fut_oi_ratio_20d", "fut_roll_next_share", "fut_days_to_expiry", "opt_pcr_oi"):
        assert c in m4_inputs.M4_FEATURES


def test_a_duplicate_row_is_refused():
    frames = _frames()
    frames["circuits"] = pd.concat([frames["circuits"], frames["circuits"].iloc[:1]], ignore_index=True)
    with pytest.raises(ValueError):
        _sel(frames, DATES[2])


# ---------------------------------------------------------------------------------------------------------------- the builder
def _cands(dates=("2024-03-11", "2024-03-18", "2024-03-25")):
    rows = [(pd.Timestamp(d), s) for d in dates for s in SYMS]
    return pd.DataFrame({"decision_date": [r[0] for r in rows], "symbol": [r[1] for r in rows], "mom": 0.1, "liquidity_rank": 1.0,
                         "univ_rank": 2.0})


def _loader_for(frames):
    def load(spec, symbol, upto):
        f = frames[spec.name]
        if spec.scope == "symbol":
            f = f[f["symbol"] == symbol]
        return f[pd.to_datetime(f["date"]) <= pd.Timestamp(upto)].reset_index(drop=True)
    return load


def _indicators(df):          # R22-2 round 1: the M4 indicator columns (tie-safe forms included)
    return df[["decision_date", "symbol"]].assign(**{c: 0.5 for c in m4_inputs.INDICATOR_COLUMNS})


def _build(frames, cands=None):
    return m4_inputs.build_m4_inputs(_cands() if cands is None else cands, SESSIONS, loader=_loader_for(frames), indicators=_indicators)


def test_builder_matches_the_plain_loop_expectation_and_records_ages():
    frames = _frames()
    panel, cols = _build(frames)
    assert cols == m4_inputs.M4_FEATURES and "fut_oi" not in panel.columns
    for _, r in panel.iterrows():
        for b in BLOCKS:
            for c in SPECS[b].value_columns:
                if c == "fut_oi":
                    continue
                e = expected_value(frames, b, r["symbol"], r["decision_date"], c)
                assert (pd.isna(e) and pd.isna(r[c])) or float(e) == float(r[c]), (b, c)
    assert (panel["delivery_age_sessions"] == 1).all() and (panel["circuits_age_sessions"] == 0).all()


def test_1_all_empty_lagged_block_input_is_refused():
    frames = _frames()
    frames["delivery"]["delivery_qty_ratio_20d"] = np.nan
    with pytest.raises(ValueError, match="delivery_qty_ratio_20d"):
        _build(frames)


def test_1_all_empty_unlagged_block_input_is_refused():
    frames = _frames()
    frames["circuits"]["price_band_pct"] = np.nan
    with pytest.raises(ValueError, match="price_band_pct"):
        _build(frames)


def test_1_a_missing_column_is_refused():
    panel, cols = _build(_frames())
    with pytest.raises(ValueError, match="opt_pcr_oi"):
        m4_inputs.check_inputs(panel.drop(columns=["opt_pcr_oi"]), cols)


def test_1_a_list_holding_fut_oi_is_refused():
    panel, cols = _build(_frames())
    with pytest.raises(ValueError, match="fut_oi"):
        m4_inputs.check_inputs(panel.assign(fut_oi=1.0), [*cols, "fut_oi"])


def test_1_the_m3_path_output_fails_the_same_check(monkeypatch):
    """build_features (select_as_of, lookback 1) on the same data: every delivery and fno_oi column is empty, and the check says so."""
    frames = _frames()
    monkeypatch.setattr(run_baselines, "default_loader", _loader_for(frames))
    monkeypatch.setattr(run_baselines, "indicator_panel",                    # the M3 path: its own (M3) indicator columns
                        lambda df: df[["decision_date", "symbol"]].assign(**{c: 0.5 for c in run_baselines.INDICATOR_FEATURES}))
    panel, cols = run_baselines.build_features(_cands(), SESSIONS)
    with pytest.raises(ValueError) as e:
        m4_inputs.check_inputs(panel, [c for c in cols if c not in m4_inputs.DROPPED])
    for c in ("delivery_pct", "delivery_qty_ratio_20d", "fut_oi_chg_1d", "opt_pcr_oi"):
        assert c in str(e.value)
    assert "price_band_pct" not in str(e.value)


def test_coverage_report_names_constant_and_window_empty_columns_without_refusing():
    frames = _frames()
    frames["fno_ban"]["fno_in_ban"] = 0.0
    panel, cols = _build(frames)
    panel.loc[panel["decision_date"] < pd.Timestamp("2024-03-18"), "pledged_pct_chg"] = np.nan
    text = "\n".join(m4_inputs.coverage_report(panel, cols, windows=[("fold 0 train", "2024-03-01", "2024-03-15")]))
    assert "fno_in_ban" in text and "constant" in text
    assert "fold 0 train" in text and "pledged_pct_chg" in text


# ---------------------------------------------------------------------------------------------------------------- the M3 path is untouched
PINNED = {
    "build_features": "b1d5d88f00a2acb83eee3e5d41a7877db637c85e614a282d39a35a281d9035ca",
    "indicator_panel": "5089caa0c49a9680494425a10d766f4751ad17c5115d8c00a5faeac4fb2399f3",
    "_cached_loader": "87c28424a5185f10374c648d32f6848ff051a49cb7289676840007de585159b3",
    "select_as_of": "236a0ad8e6c8561f21a11bbc6aa98c1e167bbc1558efafc0123d4722370f4a58",
}
PAPER_LOG_SHA256 = "6ee8d22aa8bbfcee2c7dcb9d5c74f129d0b914e80b80d33d7c8be254c19384e9"   # LF-normalised, main bc38c6a


def test_the_m3_and_paper_log_path_is_byte_identical_to_main():
    objs = {"build_features": run_baselines.build_features, "indicator_panel": run_baselines.indicator_panel,
            "_cached_loader": run_baselines._cached_loader, "select_as_of": store.select_as_of}
    for name, o in objs.items():
        assert hashlib.sha256(inspect.getsource(o).encode()).hexdigest() == PINNED[name], name
    paper = (ROOT / "scripts" / "run_paper_log.py").read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(paper).hexdigest() == PAPER_LOG_SHA256


def test_the_new_path_does_not_call_select_as_of():
    for mod in (latest, m4_inputs):
        assert "select_as_of(" not in inspect.getsource(mod)


# ---------------------------------------------------------------------------------------------------------------- real data (LEAD runs it)
@pytest.mark.skipif(os.environ.get("LYNX_R22_REAL") != "1" or not config.DELIVERY_FEATURES_DIR.exists(),
                    reason="real-data check: set LYNX_R22_REAL=1 with data on disk (LEAD runs it)")
def test_real_data_delivery_and_fno_are_filled_and_lagged():
    from data.trading_calendar import trading_sessions
    sessions = pd.DatetimeIndex(pd.to_datetime(trading_sessions()))
    # Fixed names (R22-1 review): three F&O stocks with pledging and band data, and a banded small cap outside F&O. The first names
    # alphabetically have no F&O, so a panel of them is rightly refused by check_inputs.
    syms = ["INFY", "RELIANCE", "TECHM", "20MICRONS"]
    need = [config.DELIVERY_FEATURES_DIR, config.FNO_FEATURES_DIR, config.CIRCUIT_FEATURES_DIR, config.PLEDGING_FEATURES_DIR]
    missing = [f"{d.name}/{s}" for s in syms for d in need if not (d / f"{s}.parquet").exists()]
    if missing:
        pytest.skip(f"feature files missing: {missing}")
    dates = sessions[(sessions >= "2024-01-01") & (sessions <= "2024-06-30")][::5]
    cands = pd.DataFrame([(d, s) for d in dates for s in syms], columns=["decision_date", "symbol"]).assign(mom=0.1, liquidity_rank=1.0,
                                                                                                           univ_rank=1.0)
    panel, cols = m4_inputs.build_m4_inputs(cands, sessions)
    for c in ("delivery_pct", "delivery_qty_ratio_20d", "fut_oi_chg_1d", "opt_pcr_oi"):
        assert panel[c].notna().any(), c
    for block in ("delivery", "fno_oi"):                                    # published after 19:00: never the decision date's own row
        have = panel[f"{block}_age_sessions"].dropna()
        assert len(have) and (have >= 1).all(), block
    fno = panel[panel["symbol"].isin(["INFY", "RELIANCE", "TECHM"])]
    assert fno["fut_oi_chg_1d"].notna().any() and fno["opt_pcr_oi"].notna().any()
    assert panel["price_band_pct"].notna().any() or panel["is_no_band"].notna().any()


def test_builder_age_cap_at_5_and_6_sessions_matches_the_plain_loop():
    """The builder drops rows too old to be selected before selecting; the result must still match the plain loop at the cap."""
    last = pd.Timestamp("2024-03-12")
    i = SESSIONS.get_loc(last)
    frames = _sparse_delivery(last)
    panel, _ = _build(frames, _cands([str(SESSIONS[i + 1].date()), str(SESSIONS[i + 5].date()), str(SESSIONS[i + 6].date())]))
    for _, r in panel.iterrows():
        e = expected_value(frames, "delivery", r["symbol"], r["decision_date"], "delivery_pct_chg_5d")
        assert (pd.isna(e) and pd.isna(r["delivery_pct_chg_5d"])) or float(e) == float(r["delivery_pct_chg_5d"])
    by_date = panel.groupby("decision_date")["delivery_age_sessions"].first()
    assert by_date[SESSIONS[i + 5]] == 5 and pd.isna(by_date[SESSIONS[i + 6]])
