"""HELD-ACTIONS evidence list: synthetic rows only. Nothing here reads or writes data/."""
from __future__ import annotations

import pandas as pd
import pytest

from scripts import held_actions_evidence as H


def _px(rows):
    return pd.DataFrame(rows, columns=["DATE", "CLOSE", "PREV_CLOSE", "ADJ_CLOSE"]).assign(DATE=lambda d: pd.to_datetime(d["DATE"]))


PRICES = _px([("2026-10-12", 13.83, 14.0, 13.83), ("2026-10-19", 130.0, 138.30, 130.0), ("2026-10-20", 131.0, 130.0, 131.0)])


def test_the_implied_factor_is_nses_previous_close_on_the_first_day_back_over_the_last_close():
    got = H.price_evidence(PRICES, PRICES, "2026-10-14")
    assert got["resume_date"] == "2026-10-19" and got["last_close"] == 13.83 and got["prev_close"] == 138.30
    assert got["implied_factor"] == pytest.approx(10.0) and got["adj_ratio"] == pytest.approx(130.0 / 13.83)


def test_no_session_before_or_after_gives_no_factor():
    for day in ("2026-10-12", "2027-01-01"):
        got = H.price_evidence(PRICES, PRICES, day)
        assert got["implied_factor"] is None and got["adj_ratio"] is None


@pytest.mark.parametrize("stated, last, prev, first_open, gap, want", [
    (10.0, 13.83, 138.30, 130.0, 4, "CONFIRMED BY NSE"), (10.0, 13.83, 138.30, 999.0, 40, "CONFIRMED BY NSE"),   # restated: price and gap do not matter
    (10.0, 100.0, 1006.0, 1000.0, 1, "CONTRADICTED"),                                    # restated, 0.6% off
    (10.0, 100.0, 1004.0, 1000.0, 1, "CONFIRMED BY NSE"),
    (0.1, 100.0, 100.0, 10.5, 1, "SUPPORTED"), (0.1, 100.0, 100.4, 10.5, 10, "SUPPORTED"),     # 0.4% is not a restatement
    (0.1, 100.0, 100.0, 7.9, 1, "CONTRADICTED"), (0.1, 100.0, 100.0, 12.6, 1, "CONTRADICTED"),
    (0.1, 100.0, 100.0, 8.0, 1, "SUPPORTED"), (0.1, 100.0, 100.0, 12.5, 1, "SUPPORTED"),        # the limits, inclusive
    (0.1, 100.0, 100.0, 10.5, 11, "NO EVIDENCE"), (0.1, 100.0, 100.0, 50.0, 11, "NO EVIDENCE"),
    (0.8333, 100.0, 100.0, 83.0, 1, "NO EVIDENCE"), (1.25, 100.0, 100.0, 125.0, 1, "NO EVIDENCE"),
    (None, 100.0, 100.0, 10.0, 1, "NO EVIDENCE"), (0.1, None, None, 10.0, 1, "NO EVIDENCE"), (0.1, 100.0, 100.0, None, 1, "NO EVIDENCE"),
])
def test_leads_verdict_rule(stated, last, prev, first_open, gap, want):
    move = None if last is None or first_open is None else first_open / last
    implied = None if last is None else prev / last
    assert H.verdict(stated, implied, move, gap) == want


def test_a_bonus_and_split_in_one_line_are_both_counted_and_the_same_event_twice_only_once():
    one = [("Bonus 1:1 And Face Value Split Rs.10/- To Rs.5/- Per Share", "10")]
    assert H.feed_factor(one) == pytest.approx(0.25)
    twice = [("Face Value Split (Sub-Division) - From Rs 10/- Per Share To Rs 2/- Per Share", "10"), ("Fv Split Rs.10/- To Rs.2/-", "10")]
    assert H.feed_factor(twice) == pytest.approx(0.2)


def test_the_adjusted_file_cross_check_and_a_gap_is_counted_in_sessions():
    adjusted = _px([("2024-01-05", 100.0, 100.0, 10.0), ("2024-01-16", 11.0, 100.0, 11.0)])
    assert H.adjusted_ratio(adjusted, "2024-01-08", "2024-01-16") == pytest.approx(0.1)
    assert H.adjusted_ratio(adjusted.iloc[:1], "2024-01-08", "2024-01-16") is None
    sessions = [pd.Timestamp(d) for d in ("2024-01-05", "2024-01-08", "2024-01-09", "2024-01-16")]
    assert H.gap_sessions(sessions, "2024-01-05", "2024-01-16") == 3 and H.gap_sessions(sessions, "2024-01-08", "2024-01-09") == 1


@pytest.mark.parametrize("text, want", [
    ("suspended on account of Consolidation of equity shares from Re. 1/- each to Rs.10/- each.", 10.0),
    ("Face Value Split (Sub-Division) - From Rs 10/- Per Share To Re 1/- Per Share", 0.1),
    ("sub-division of equity shares from face value of Rs. 10/- each to face value of Rs. 2/- each", 0.2),
    ("raising funds from Rs 100 crore to Rs 500 crore", None),
    ("Consolidation of Equity Shares and other business", None),
])
def test_a_ratio_is_read_only_from_a_stated_face_value_change(text, want):
    assert H.face_value_factor(text) == (None if want is None else pytest.approx(want))


def test_isin_changes_are_consecutive_ordinary_shares_of_one_symbol():
    windows = {"A": [("INE000A01018", "2020-01-01", "2024-01-05"), ("INE000A01026", "2024-01-15", "2026-01-01"), ("INE000A07015", "2024-01-08", "2024-02-01")],
               "B": [("INE000B01016", "2020-01-01", "2026-01-01")]}
    assert H.isin_changes(windows) == [("A", "INE000A01018", "INE000A01026", "2024-01-15")]


@pytest.mark.parametrize("adj_ratio, want", [(1.51, True), (1.49, False), (0.66, True), (0.68, False), (None, False)])
def test_an_unexplained_jump_is_an_adjusted_move_outside_the_band(adj_ratio, want):
    assert H.is_jump(adj_ratio) is want


def test_the_script_writes_only_into_its_output_folder():
    from pathlib import Path
    text = Path(H.__file__).read_text(encoding="utf-8")
    assert "to_parquet" not in text and text.count("write_text") + text.count("to_csv") == 2
    with pytest.raises(ValueError, match="data"):
        H.check_out_dir(Path(H.ROOT) / "data" / "x")


def _bars(rows):
    return pd.DataFrame(rows, columns=["DATE", "SERIES", "OPEN", "CLOSE", "PREV_CLOSE", "ISIN"]).assign(DATE=lambda d: pd.to_datetime(d["DATE"]))


def _one(symbol, bars, adjusted, subject, ex_date, held_factor=None, universe=(), factor=None, later=()):
    windows = {symbol: [("INE000A01018", "2020-01-01", "2024-01-08"), ("INE000A01026", "2024-01-09", "2026-01-01")]}
    empty = pd.DataFrame(columns=["ex_date", "raw_subject", "face_value", "adjustment_factor"])
    records = ([(ex_date, subject, "10", factor)] if subject else []) + [(d, s, "10", f) for d, s, f in later]
    feed = pd.DataFrame(records, columns=empty.columns) if records else empty
    ann = pd.DataFrame(columns=["PUBLISHED_DATE", "TICKER", "COMPANY_NAME", "CATEGORY", "TEXT", "ATTACHMENT_URL"])
    held = [] if held_factor is None else [{"symbol": symbol, "ex_date": ex_date, "combined_factor": held_factor, "new_factor": held_factor,
                                            "action_type": "split", "raw_subject": "held", "ex_session_date": None}]
    sessions = list(bars.drop_duplicates("DATE")["DATE"])
    return H.build(held, windows, lambda s: H.equity_bars(bars), lambda s: adjusted, lambda s: feed, ann, {2024: set(universe)}, sessions)


def test_an_isin_change_one_session_after_the_ex_date_is_measured_on_the_ex_date():
    bars = _bars([("2024-01-05", "EQ", 100.0, 100.0, 100.0, "INE000A01018"), ("2024-01-08", "EQ", 10.2, 10.4, 100.0, "INE000A01018"),
                  ("2024-01-09", "EQ", 10.4, 10.5, 10.4, "INE000A01026")])
    bars.loc[1, "SERIES"] = "BE"                                    # the adjusted EQ file skips the ex date, so it jumps on the ISIN-change day
    adjusted = bars[bars["SERIES"] == "EQ"].assign(ADJ_CLOSE=[100.0, 10.5])
    table, _ = _one("LATE", bars, adjusted, None, "2024-01-08", held_factor=0.1)
    row = table.iloc[0]
    assert row["old_isin"] == "INE000A01018"                        # the ISIN change (01-09) was matched to the held action
    assert len(table) == 1 and row["measured_on"] == "2024-01-08" and row["move"] == pytest.approx(0.102) and row["verdict"] == "SUPPORTED"
    assert row["remaining_factor"] == pytest.approx(0.1) and row["gap_sessions"] == 1


def test_a_bonus_applied_and_a_split_held_leaves_only_the_split():
    bars = _bars([("2024-01-05", "EQ", 100.0, 100.0, 100.0, "INE000A01018"), ("2024-01-09", "EQ", 5.0, 5.1, 100.0, "INE000A01026")])
    adjusted = bars.assign(ADJ_CLOSE=bars["CLOSE"] * [0.5, 1.0])                        # the 1:1 bonus is already applied
    table, counts = _one("BOTH", bars, adjusted, "Bonus 1:1 And Face Value Split Rs.10/- To Re.1/-", "2024-01-09", held_factor=0.05, universe=("BOTH",), factor=0.5)
    row = table.iloc[0]
    assert row["applied_factor"] == pytest.approx(0.5) and row["remaining_factor"] == pytest.approx(0.1) and row["section"] == "A"
    text = H.markdown(table, counts)
    assert "1. BOTH" in text and "remains 0.1" in text and "applied today 0.5" in text and "in the universe" in text


def test_a_row_already_right_says_why_it_still_jumps():
    bars = _bars([("2024-01-05", "EQ", 100.0, 100.0, 100.0, "INE000A01018"), ("2024-01-09", "BE", 10.0, 12.0, 100.0, "INE000A01026"),
                  ("2024-01-10", "BE", 14.0, 17.0, 12.0, "INE000A01026"), ("2024-01-11", "BE", 19.0, 24.0, 17.0, "INE000A01026"),
                  ("2024-01-12", "EQ", 25.0, 30.0, 24.0, "INE000A01026")])
    adjusted = bars[bars["SERIES"] == "EQ"].assign(ADJ_CLOSE=[10.0, 30.0])              # EQ rows only, factor 0.1 applied
    table, _ = _one("SKIP", bars, adjusted, "Face Value Split Rs.10/- To Re.1/-", "2024-01-09", factor=0.1)
    row = table.iloc[0]
    assert row["section"] == "B" and row["remaining_factor"] == pytest.approx(1.0) and row["cause"].startswith("3 session(s) traded in BE")
    jumped = bars.assign(CLOSE=[100.0, 12.0, 40.0, 41.0, 42.0])                          # one session inside the gap really jumps
    table, _ = _one("SKIP", jumped, jumped[jumped["SERIES"] == "EQ"].assign(ADJ_CLOSE=[10.0, 42.0]), "Face Value Split Rs.10/- To Re.1/-", "2024-01-09", factor=0.1)
    assert table.iloc[0]["cause"].startswith("NOT EXPLAINED")


def test_a_bonus_a_few_sessions_after_the_ex_date_is_not_divided_out_of_the_held_split():
    # the SIKKO shape: split not applied, bonus applied later, and the EQ-only adjusted file has no rows between them
    bars = _bars([("2024-01-05", "EQ", 100.0, 100.0, 100.0, "INE000A01018"), ("2024-01-09", "BE", 10.0, 10.1, 100.0, "INE000A01026"),
                  ("2024-01-17", "BE", 5.0, 5.1, 10.1, "INE000A01026"), ("2024-01-19", "EQ", 5.1, 5.2, 5.1, "INE000A01026")])
    eq = bars[bars["SERIES"] == "EQ"]
    adjusted = eq.assign(ADJ_CLOSE=eq["CLOSE"] * [0.5, 1.0])
    table, counts = _one("LATER", bars, adjusted, "Face Value Split Rs.10/- To Re.1/-", "2024-01-09", held_factor=0.1,
                         later=[("2024-01-17", "Bonus 1:1", 0.5)])
    row = table.iloc[0]
    assert row["applied_factor"] == pytest.approx(1.0) and row["remaining_factor"] == pytest.approx(0.1) and row["section"] == "A"
    assert "Bonus 1:1" in row["cause"] and "2024-01-17" in row["cause"] and "Bonus 1:1" in H.markdown(table, counts)
    unexplained, _ = _one("LATER", bars, adjusted, "Face Value Split Rs.10/- To Re.1/-", "2024-01-09", held_factor=0.1)
    assert unexplained.iloc[0]["cause"].endswith("no other action record explains it")


def test_a_restated_close_that_misses_the_ratio_while_the_price_fits_gets_a_plain_line_for_the_owner():
    bars = _bars([("2025-06-24", "EQ", 9.17, 9.17, 9.17, "INE000A01018"), ("2025-07-11", "EQ", 96.28, 96.0, 9.81, "INE000A01026")])
    table, counts = _one("CONS", bars, bars.assign(ADJ_CLOSE=bars["CLOSE"]), "Consolidation Of Equity Shares From Re 1 Per Share To Rs 10 Per Share", "2025-06-25", held_factor=10.0)
    assert table.iloc[0]["section"] == "C" and table.iloc[0]["verdict"] == "CONTRADICTED"
    text = H.markdown(table, counts)
    assert "- CONS 2025-06-25: stated 10, open/last close 10.50, NSE PREV_CLOSE 9.81 against last close 9.17. The owner decides it separately." in text


def test_no_stated_ratio_stays_held_and_the_demerger_is_listed_apart():
    bars = _bars([("2024-01-05", "EQ", 100.0, 100.0, 100.0, "INE000A01018"), ("2024-01-09", "EQ", 10.0, 10.0, 100.0, "INE000A01026")])
    adjusted = bars.assign(ADJ_CLOSE=bars["CLOSE"])
    bare, counts = _one("BARE", bars, adjusted, None, "2024-01-09")
    assert bare.iloc[0]["section"] == "C" and pd.isna(bare.iloc[0]["remaining_factor"]) and counts["ordinary_isin_changes"] == 1
    demg, counts = _one("DEMG", bars, adjusted, "Scheme Of Arrangement - Demerger", "2024-01-09")
    assert demg.iloc[0]["verdict"] == "NOT A SPLIT" and "## Demergers, dividends and schemes (no factor) (1)" in H.markdown(demg, counts)


def test_nse_figures_come_from_every_equity_series_and_the_jump_from_the_adjusted_file_itself():
    bars = pd.DataFrame([("2024-10-07", "EQ", 150.0, 158.0), ("2024-12-30", "BE", 160.0, 158.0), ("2024-12-31", "EQ", 15.9, 16.0),
                         ("2024-12-31", "N1", 999.0, 999.0)], columns=["DATE", "SERIES", "CLOSE", "PREV_CLOSE"])
    bars = H.equity_bars(bars.assign(DATE=pd.to_datetime(bars["DATE"])))
    assert list(bars["SERIES"]) == ["EQ", "BE", "EQ"]                                   # a bond series is not the share
    adjusted = _px([("2024-10-07", 150.0, 158.0, 150.0), ("2024-12-31", 15.9, 16.0, 15.9)])
    got = H.price_evidence(bars, adjusted, "2024-12-31")
    assert got["last_close"] == 160.0 and got["implied_factor"] == pytest.approx(0.1) and got["adj_ratio"] == pytest.approx(15.9 / 150.0)
    applied = H.price_evidence(bars, adjusted.assign(ADJ_CLOSE=[15.0, 15.9]), "2024-12-31")
    assert applied["adj_ratio"] == pytest.approx(15.9 / 15.0) and not H.is_jump(applied["adj_ratio"])
