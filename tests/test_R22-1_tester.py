"""TESTER edge cases for R22-1 (pitstore/latest.py select_latest, scripts/m4_inputs.py). Synthetic frames only; reuses DEV-A's fixture."""
import importlib

import numpy as np
import pandas as pd
import pytest

from pitstore import latest
from scripts import m4_inputs

dev = importlib.import_module("tests.test_R22-1_m4_inputs")
SESSIONS, SYMS, SPECS = dev.SESSIONS, dev.SYMS, dev.SPECS


def _sel(frames, d, symbols=SYMS):
    return latest.select_latest(frames, SPECS, symbols, d, SESSIONS, before_nightly_run=False)


def _row(sel, sym="AAA"):
    return sel.set_index("symbol").loc[sym]


def _build(frames, cands=None):
    return m4_inputs.build_m4_inputs(dev._cands() if cands is None else cands, SESSIONS, loader=dev._loader_for(frames),
                                     indicators=dev._indicators)


# ---------------------------------------------------------------------------------------------------------------- select_latest
def test_input_row_order_does_not_matter():
    """The latest released row is chosen by row date, not by the order rows arrive in."""
    frames = dev._frames()
    shuffled = {b: f.sample(frac=1.0, random_state=7).reset_index(drop=True) for b, f in frames.items()}
    for d in dev.DATES:
        pd.testing.assert_frame_equal(_sel(shuffled, d), _sel(frames, d))
    assert dev.released_only_violations(lambda f, x: _sel(f, x), shuffled, dev.DATES) == []


def test_the_callers_frames_are_not_changed():
    frames = dev._frames()
    frames = {b: f.assign(date=f["date"].dt.strftime("%Y-%m-%d")) for b, f in frames.items()}   # dates as text
    before = {b: f.copy() for b, f in frames.items()}
    _sel(frames, pd.Timestamp("2024-03-14"))
    for b in frames:
        pd.testing.assert_frame_equal(frames[b], before[b])


def test_a_decision_on_a_non_session_day_uses_only_rows_released_by_then():
    """2024-03-08 is a holiday: delivery's 03-06 row (released 03-07) is used, 03-07's (released 03-11) is not."""
    frames, d = dev._frames(), pd.Timestamp("2024-03-08")
    r = _row(_sel(frames, d))
    assert r["delivery_row_date"] == pd.Timestamp("2024-03-06") and r["circuits_row_date"] == pd.Timestamp("2024-03-07")
    assert dev.released_only_violations(lambda f, x: _sel(f, x), frames, [d]) == []


def test_a_decision_before_the_first_session_has_every_block_absent():
    r = _row(_sel(dev._frames(), SESSIONS[0] - pd.Timedelta(days=3)))
    for b in SPECS:
        assert r[f"{b}_row_absent"] and pd.isna(r[f"{b}_age_sessions"])


def test_a_fully_missing_latest_row_is_taken_as_it_is():
    """The latest released row has every value NaN (a missing day): it is used as NaN, never replaced by the older full row."""
    frames, d = dev._frames(), pd.Timestamp("2024-03-14")
    f = frames["circuits"]
    hit = (f["symbol"] == "AAA") & (f["date"] == d)
    f.loc[hit, list(SPECS["circuits"].value_columns)] = np.nan
    f.loc[hit, "is_missing_circuit_band"] = True
    r = _row(_sel(frames, d))
    assert r["circuits_row_date"] == d and not r["circuits_row_absent"] and r["is_missing_circuit_band"]
    assert all(pd.isna(r[c]) for c in SPECS["circuits"].value_columns)


def test_an_age_capped_row_forces_every_flag_true_even_when_stored_false():
    frames = dev._sparse_delivery("2024-03-12")
    i = SESSIONS.get_loc(pd.Timestamp("2024-03-12"))
    assert not frames["delivery"]["is_missing_delivery"].any()
    r = _row(_sel(frames, SESSIONS[i + 6]))
    assert r["delivery_row_absent"] and bool(r["is_missing_delivery"])


def test_a_symbol_with_no_rows_and_an_empty_market_block_are_absent_without_error():
    frames = dev._frames()
    frames["delivery"] = frames["delivery"][frames["delivery"]["symbol"] != "BBB"].reset_index(drop=True)
    frames["breadth"] = frames["breadth"].iloc[0:0]
    sel = _sel(frames, pd.Timestamp("2024-03-14"))
    b = _row(sel, "BBB")
    assert b["delivery_row_absent"] and b["is_missing_delivery"] and pd.isna(b["delivery_pct"])
    assert not _row(sel, "AAA")["delivery_row_absent"]
    assert sel["breadth_row_absent"].all() and sel["is_missing_breadth"].all()


def test_a_row_dated_off_the_calendar_counts_its_age_in_sessions():
    """An unlagged row dated on the 2024-03-08 holiday is 1 session old at 03-11, 5 at 03-15, and at the Saturday session 03-16
    (6 sessions after 03-08) it is absent."""
    frames = dev._frames()
    c = frames["circuits"]
    c = c[c["date"] <= pd.Timestamp("2024-03-07")]
    extra = c[c["date"] == pd.Timestamp("2024-03-07")].assign(date=pd.Timestamp("2024-03-08"))
    frames["circuits"] = pd.concat([c, extra], ignore_index=True)
    r = _row(_sel(frames, pd.Timestamp("2024-03-11")))
    assert r["circuits_row_date"] == pd.Timestamp("2024-03-08") and r["circuits_age_sessions"] == 1
    r = _row(_sel(frames, pd.Timestamp("2024-03-15")))
    assert r["circuits_age_sessions"] == 5 and not r["circuits_row_absent"]
    r = _row(_sel(frames, pd.Timestamp("2024-03-16")))
    assert r["circuits_row_absent"]


# ---------------------------------------------------------------------------------------------------------------- the builder
def test_builder_values_follow_each_candidate_row_when_candidates_are_shuffled_and_timed():
    frames = dev._frames()
    ref, _ = _build(frames)
    c = dev._cands().sample(frac=1.0, random_state=3).reset_index(drop=True)
    got, _ = _build(frames, c)
    key = ["decision_date", "symbol"]
    pd.testing.assert_frame_equal(got.sort_values(key).reset_index(drop=True), ref.sort_values(key).reset_index(drop=True))
    assert list(zip(got["decision_date"], got["symbol"])) == list(zip(c["decision_date"], c["symbol"]))


def test_builder_returns_float_inputs_when_a_boolean_block_is_missing_for_a_symbol():
    frames = dev._frames()
    ban = frames["fno_ban"]
    ban["fno_in_ban"] = ban.index % 3 == 0
    frames["fno_ban"] = ban[ban["symbol"] != "BBB"].reset_index(drop=True)
    panel, cols = _build(frames)
    assert panel["fno_in_ban"].dtype == float
    assert panel.loc[panel["symbol"] == "BBB", "fno_in_ban"].isna().all()
    assert set(panel.loc[panel["symbol"] == "AAA", "fno_in_ban"].unique()) <= {0.0, 1.0}


def test_builder_refuses_a_column_that_only_the_age_cap_empties():
    """Delivery stops 6 sessions before the first decision date (02-29 -> 03-11): every row is too old, so the delivery inputs are
    empty and refused. One session later (03-01, age 5 at 03-11) the same panel is accepted."""
    frames = dev._frames()
    ok = frames["delivery"][frames["delivery"]["date"] <= pd.Timestamp("2024-03-01")].reset_index(drop=True)
    frames["delivery"] = ok
    _build(frames)
    frames["delivery"] = ok[ok["date"] <= pd.Timestamp("2024-02-29")].reset_index(drop=True)
    with pytest.raises(ValueError, match="delivery_pct_chg_5d"):
        _build(frames)


def test_check_inputs_treats_none_and_pd_na_as_missing():
    cols = list(m4_inputs.M4_FEATURES)
    panel = pd.DataFrame({c: [1.0, 2.0] for c in cols})
    panel["opt_pcr_oi"] = pd.Series([None, None], dtype=object)
    panel["price_band_pct"] = pd.array([pd.NA, pd.NA], dtype="Float64")
    with pytest.raises(ValueError, match=r"price_band_pct.*opt_pcr_oi|opt_pcr_oi.*price_band_pct"):
        m4_inputs.check_inputs(panel, cols)


def test_a_source_stamp_on_the_last_calendar_session_is_never_released():
    """A pledging row whose filing period ends on the calendar's last session (03-29) has no next session: never used, the older
    row is. A NaT stamp falls back to the row date."""
    frames, d = dev._frames(), SESSIONS[-1]
    p = frames["pledging"]
    p["source_period_end"] = p["date"] - pd.Timedelta(days=40)
    p.loc[(p["symbol"] == "AAA") & (p["date"] == d), "source_period_end"] = d
    p.loc[(p["symbol"] == "BBB") & (p["date"] == d), "source_period_end"] = pd.NaT
    sel = _sel(frames, d)
    assert _row(sel, "AAA")["pledging_row_date"] == SESSIONS[-2] and _row(sel, "BBB")["pledging_row_date"] == d
    assert dev.released_only_violations(lambda f, x: _sel(f, x), frames, [d]) == []
