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


def test_the_factor_applied_today_comes_from_the_adjusted_file_and_a_gap_is_counted_in_sessions():
    adjusted = _px([("2024-01-05", 100.0, 100.0, 10.0), ("2024-01-16", 11.0, 100.0, 11.0)])
    assert H.applied_factor(adjusted, "2024-01-08", "2024-01-16") == pytest.approx(0.1)
    assert H.applied_factor(adjusted.iloc[:1], "2024-01-08", "2024-01-16") is None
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


def test_the_table_separates_what_is_not_applied_from_what_is_applied_and_still_jumps():
    def bars(first_open, adj_first=None, adj_before=100.0):
        f = _px([("2024-01-05", 100.0, 100.0, adj_before), ("2024-01-15", first_open, 100.0, first_open if adj_first is None else adj_first)])
        return f.assign(OPEN=f["CLOSE"], ISIN=["INE000A01018", "INE000A01026"], SERIES="EQ")
    prices = {"HELD": bars(10.5), "BARE": bars(10.0), "DEMG": bars(10.0), "TWICE": bars(10.0, adj_before=1.0)}
    windows = {s: [(f"INE00{i}A01018", "2020-01-01", "2024-01-05"), (f"INE00{i}A01026", "2024-01-15", "2026-01-01")]
               for i, s in enumerate(("HELD", "BARE", "DEMG", "TWICE"))}
    empty = pd.DataFrame(columns=["ex_date", "raw_subject", "face_value"])
    feed = {"DEMG": pd.DataFrame([("2024-01-12", "Scheme Of Arrangement - Demerger", "10")], columns=empty.columns),
            "TWICE": pd.DataFrame([("2024-01-15", "Face Value Split Rs.10/- To Re.1/-", "10")], columns=empty.columns)}
    ann = pd.DataFrame(columns=["PUBLISHED_DATE", "TICKER", "COMPANY_NAME", "CATEGORY", "TEXT", "ATTACHMENT_URL"])
    held = [{"symbol": "HELD", "ex_date": "2024-01-10", "combined_factor": 0.1, "new_factor": 0.1, "action_type": "split",
             "raw_subject": "Split", "ex_session_date": None}]
    sessions = [pd.Timestamp("2024-01-05"), pd.Timestamp("2024-01-15")]
    table, counts = H.build(held, windows, prices.__getitem__, prices.__getitem__, lambda s: feed.get(s, empty), ann, {2024: {"BARE"}}, sessions)
    got = table.set_index("symbol")
    assert got["verdict"].to_dict() == {"HELD": "SUPPORTED", "BARE": "NO EVIDENCE", "DEMG": "NOT A SPLIT", "TWICE": "SUPPORTED"}
    assert got.loc["HELD", "fit"] == pytest.approx(1.05) and got.loc["HELD", "isin_changed"] == "yes" and got.loc["HELD", "gap_sessions"] == 1
    assert got.loc["TWICE", "applied_factor"] == pytest.approx(0.01) and got.loc["HELD", "applied_factor"] == pytest.approx(1.0)
    assert pd.isna(got.loc["BARE", "proposed_factor"]) and pd.isna(got.loc["DEMG", "proposed_factor"])
    assert table["symbol"].iloc[0] == "BARE" and counts["ordinary_isin_changes"] == 4
    text = H.markdown(table, counts)
    a_part, b_part = text.split("## B. Already applied")
    assert "| TWICE |" in b_part and "| TWICE |" not in a_part and "| HELD |" in a_part and "555 against 498" not in text
    assert "## Demergers, dividends and schemes (no factor) (1)" in text and "never apply the stated factor on top of it" in text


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
