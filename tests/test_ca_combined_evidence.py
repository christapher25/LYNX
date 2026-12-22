"""CA-COMBINED item 1. Synthetic rows only."""
import pandas as pd
import pytest

from scripts import ca_combined_evidence as C

SPLIT = "Face Value Split (Sub-Division) - From Rs 10/- Per Share To Rs 2/- Per Share"


@pytest.mark.parametrize("subjects, want", [
    ([f"Bonus 1:1/{SPLIT}"], 0.1),                                          # both halves, never one
    (["Bonus 1:1 / Face Value Split From Rs.10/- To Re.1/-"], 0.05),
    (["Bonus 4:1", "Face Value Split (Sub-Division) - From Rs 2/- Per Share To Re 1/- Per Share"], 0.1),
    (["Bonus 1:1", "Bonus 1:1"], 0.5),                                       # the same event twice
    (["Bonus Ncrps 4:1"], 1.0), (["Bonus Deb1:1"], 1.0), (["Bonus Debentures 1:1"], 1.0),
    (["Bonus 1:2/Face Value Split"], None),                                  # one half unreadable: no factor at all
    (["Bonus/Face Value Split From Rs 10 To Rs 2"], None),
    (["Spl-Rs10 To Rs2/Bonus-1:2"], 2 / 15), (["Fv Splt Frm Rs 10 To Re 1"], 0.1),
    (["Bonus 1:1 / Face Value Split From 10/- To Face Value 2/-"], 0.1), (["Bonus Shares In The Ratio Of 1:1"], 0.5),
    (["Fv Spl-Rs10tore1/Bon-1:1"], 0.05), (["Bon 1:1/Fv Spl Rs.5tore.1"], 0.1), (["Agm/Div-Rs.2/Fv Rs10tors5"], 0.5),
    (["Agm/Spl/Bon-1:1/Div-20%"], None), (["Intdiv-Rs 3persh/Bonus1:1"], 0.5),
    (["Capital Reduction Rs 10 To Rs 3.30 / Consolidation Rs 3.30 To Rs.10"], None), (["Spl Div Rs 5 Per Share"], None),
    (["Consolidation Of Equity Shares From Re 1 Per Share To Rs 10 Per Share"], 10.0),
])
def test_the_stated_total_of_one_ex_date(subjects, want):
    got = C.stated_total(subjects)[0]
    assert got is None if want is None else got == pytest.approx(want)


@pytest.mark.parametrize("stated, applied, verdict, price, want", [
    (0.1, 0.5, "SUPPORTED", "CONTRADICTED", "A"), (0.1, 1.0, "CONFIRMED BY NSE", "NO EVIDENCE", "A"),
    (1.0, 0.2, "NO EVIDENCE", "CONTRADICTED", "R"), (1.0, 0.2, "NO EVIDENCE", "SUPPORTED", "C"),
    (0.1, 0.5, "CONTRADICTED", "SUPPORTED", "C"), (None, 0.5, "NO EVIDENCE", "SUPPORTED", "C"),
    (0.667, 0.667, "CONTRADICTED", "CONTRADICTED", "E"), (0.5, 0.5, "SUPPORTED", "SUPPORTED", "OK"), (1.0, 1.0, "NO EVIDENCE", "NO EVIDENCE", "OK"),
])
def test_the_groups(stated, applied, verdict, price, want):
    assert C.group_of(stated, applied, verdict, price) == want


def test_a_combined_action_with_half_a_factor_is_found_from_the_records_and_the_raw_bars():
    actions = pd.DataFrame([("2016-09-08", f"Bonus 1:1/{SPLIT}", 0.5), ("2016-07-01", "Dividend Rs 2", None)],
                           columns=["ex_date", "raw_subject", "adjustment_factor"])
    events = C.events_of(actions)
    assert len(events) == 1 and events[0][2] == pytest.approx(0.5)
    sessions = [pd.Timestamp(d) for d in ("2016-09-07", "2016-09-08", "2016-09-09")]
    bars = pd.DataFrame({"DATE": sessions, "SERIES": "EQ", "OPEN": [100.0, 10.2, 10.0], "CLOSE": [100.0, 10.1, 10.0],
                         "PREV_CLOSE": [100.0, 100.0, 10.1], "ISIN": ["X", "X", "Y"]})           # the ISIN changes a session AFTER the ex date
    row = C.row_for("BAJ", events[0], bars, sessions)
    assert row["stated_factor"] == pytest.approx(0.1) and row["remaining_factor"] == pytest.approx(0.2)
    assert row["group"] == "A" and row["price_on_applied"] == "CONTRADICTED" and row["gap_sessions"] == 1


def test_an_older_symbol_is_followed_by_the_issuer_code():
    windows = [("INE111A01011", "OLDNAME", "2008-01-01", "2012-01-01"), ("INE111A01029", "NEWNAME", "2012-01-02", "2026-01-01")]
    assert C.traded_as("NEWNAME", ["INE111A01029"], pd.Timestamp("2010-05-05"), windows) == "OLDNAME"
    assert C.traded_as("NEWNAME", ["INE111A01029"], pd.Timestamp("2015-05-05"), windows) == "NEWNAME"


def test_one_session_moves_near_a_record_are_listed_and_said_to_be_explained_or_not():
    sessions = list(pd.bdate_range("2024-01-01", periods=30))
    adjusted = pd.DataFrame({"DATE": sessions[:12], "ADJ_CLOSE": [100, 100, 20, 20, 20, 20, 20, 20, 20, 20, 20, 50]})
    moves = C.big_moves("Q", adjusted, [sessions[3]], sessions)
    assert [(m["date"], m["adjusted_move"]) for m in moves] == [(str(sessions[2].date()), pytest.approx(0.2))]      # the late jump is not near
    table = pd.DataFrame({"symbol": ["Q"], "ex_date": [str(sessions[3].date())], "group": ["A"]})
    assert C.explain([dict(moves[0])], table, set(), sessions)["explained"].iloc[0].startswith("listed line")
    assert C.explain([dict(moves[0])], table.assign(group="OK"), set(), sessions)["explained"].iloc[0] == "NOT EXPLAINED"
