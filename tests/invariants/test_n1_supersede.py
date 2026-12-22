"""R27-N1 round 1: the owner's superseding rules, and the TESTER's three LOW findings. Synthetic only."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pandas as pd
import pytest

from constituents import build as B
from constituents import parse as P
from constituents import reconstruct as R
from constituents import supersede as S
from constituents import verify as V
from constituents.schema import CHANGE_COLUMNS

IST = timezone(timedelta(hours=5, minutes=30))
SESS = [d.date() for d in pd.bdate_range("2020-01-01", "2020-06-30")]
BASE_ROWS = pd.DataFrame([("Nifty 50", "2020-01-01", f"S{i}", f"I{i}", "u", "q") for i in range(3)], columns=["index", "as_of", "symbol", "isin", "source_url", "quote"])


def _chg(rows):
    """rows: (notice_id, supersedes, action, isin, effective, announced)"""
    return pd.DataFrame([("Nifty 50", f"S{i}", i, e, a, "u", f"quote {n} {a} {i} {e}", datetime.fromisoformat(an).replace(tzinfo=IST, hour=18), n, sup)
                         for n, sup, a, i, e, an in rows], columns=CHANGE_COLUMNS + ["notice_id", "supersedes"])


def test_a_chain_A_B_C_applies_only_C_and_A_and_B_point_to_their_successors_and_stay():
    ch = _chg([("N/1", "", "add", "I9", "2020-03-02", "2020-02-20"), ("N/2", "1", "add", "I9", "2020-03-09", "2020-03-01"), ("N/3", "2", "add", "I9", "2020-03-16", "2020-03-05")])
    out, conflicts, unknown = S.resolve(ch)
    assert list(out["superseded_by"]) == ["N/2", "N/3", ""] and conflicts == [] and len(out) == 3 and not out["conflict"].any()
    m = R.membership_by_session("Nifty 50", BASE_ROWS, out, SESS)
    assert "I9" not in m[date(2020, 3, 13)] and "I9" in m[date(2020, 3, 16)]            # the date C states, not A's or B's


def test_an_amendment_that_changes_only_the_effective_date_uses_the_later_date():
    ch = _chg([("N/1", "", "remove", "I0", "2020-03-19", "2020-03-12"), ("N/2", "1", "remove", "I0", "2020-03-26", "2020-03-16")])
    out, conflicts, _ = S.resolve(ch)
    assert list(out["superseded_by"]) == ["N/2", ""] and conflicts == []
    m = R.membership_by_session("Nifty 50", BASE_ROWS, out, SESS)
    assert "I0" in m[date(2020, 3, 25)] and "I0" not in m[date(2020, 3, 26)]


def test_two_notices_that_disagree_with_no_reference_are_a_conflict_listed_and_not_applied():
    ch = _chg([("N/1", "", "add", "I9", "2020-03-02", "2020-02-20"), ("N/2", "", "add", "I9", "2020-03-23", "2020-03-10")])
    out, conflicts, _ = S.resolve(ch)
    assert out["conflict"].all() and (out["superseded_by"] == "").all()
    assert len(conflicts) == 1 and conflicts[0]["notices"] == ["N/1", "N/2"] and conflicts[0]["effective_dates"] == ["2020-03-02", "2020-03-23"]
    assert all("quote" in q for q in conflicts[0]["quotes"])
    m = R.membership_by_session("Nifty 50", BASE_ROWS, out, SESS)
    assert all("I9" not in v for v in m.values())                                       # neither applied
    assert V.verify(BASE_ROWS, out, SESS, counts={"Nifty 50": 4}) != []                 # and the count check lists the dates (expected)


def test_a_re_addition_after_a_removal_is_not_a_conflict():
    ch = _chg([("N/1", "", "add", "I9", "2020-02-03", "2020-01-20"), ("N/2", "", "remove", "I9", "2020-03-02", "2020-02-20"), ("N/3", "", "add", "I9", "2020-05-04", "2020-04-20")])
    out, conflicts, _ = S.resolve(ch)
    assert conflicts == [] and not out["conflict"].any() and (out["superseded_by"] == "").all()


def test_superseded_rows_are_never_removed_and_the_input_is_not_modified():
    ch = _chg([("N/1", "", "add", "I9", "2020-03-02", "2020-02-20"), ("N/2", "1", "add", "I9", "2020-03-09", "2020-03-01")])
    before = ch.copy()
    out, _, _ = S.resolve(ch)
    assert len(out) == len(ch) == 2 and list(out["quote"]) == list(ch["quote"])
    pd.testing.assert_frame_equal(ch, before)


def test_a_reference_to_a_notice_with_no_row_here_is_reported_and_changes_nothing():
    out, conflicts, unknown = S.resolve(_chg([("N/5", "3,4", "add", "I9", "2020-03-02", "2020-02-20")]))
    assert unknown == [{"notice_id": "N/5", "names_notices_with_no_in_scope_rows_here": ["3", "4"]}] and (out["superseded_by"] == "").all() and conflicts == []


def test_the_resolver_needs_the_notice_columns():
    with pytest.raises(ValueError, match="notice_id"):
        S.resolve(_chg([("N/1", "", "add", "I9", "2020-03-02", "2020-02-20")]).drop(columns=["notice_id"]))


def test_the_parser_puts_the_notice_id_and_what_it_names_on_every_row():
    from pathlib import Path
    t = (Path(__file__).resolve().parents[1] / "fixtures" / "n1" / "FAOP43881.txt").read_text(encoding="utf-8")
    rows = P.parse_circular(t, "u")["rows"]
    assert {r["notice_id"] for r in rows} == {"NSE/FAOP/43881"} and {r["supersedes"] for r in rows} == {"43580,43846"}


# ---- TESTER LOW findings ------------------------------------------------------------------------------------
def test_a_change_with_a_missing_isin_is_refused():
    ch = _chg([("N/1", "", "add", "I9", "2020-03-02", "2020-02-20")])
    ch.loc[0, "isin"] = None
    with pytest.raises(R.ReconstructionError, match="no ISIN"):
        R.members("Nifty 50", date(2020, 4, 1), BASE_ROWS, ch)
    ch.loc[0, "isin"] = "  "
    with pytest.raises(R.ReconstructionError, match="no ISIN"):
        R.members("Nifty 50", date(2020, 4, 1), BASE_ROWS, ch)


def test_an_official_list_with_a_blank_isin_is_refused():
    with pytest.raises(ValueError, match="blank ISIN"):
        B.read_official_list(b"Company Name,Industry,Symbol,Series,ISIN Code\nA Ltd.,X,AAA,EQ,\nB Ltd.,X,BBB,EQ,INE2\n")


def test_an_in_scope_index_with_a_slightly_different_heading_is_not_silently_out_of_scope():
    from pathlib import Path
    t = (Path(__file__).resolve().parents[1] / "fixtures" / "n1" / "FAOP43881.txt").read_text(encoding="utf-8")
    with pytest.raises(P.ParseError, match="unknown index heading"):
        P.parse_circular(t.replace("NIFTY 50:", "NIFTY 50 INDEX:"), "u")


def test_when_two_later_notices_name_the_same_earlier_one_the_live_successor_wins():
    ch = _chg([("N/1", "", "add", "I9", "2020-03-02", "2020-02-20"), ("N/2", "1", "add", "I9", "2020-03-09", "2020-03-01"), ("N/3", "1,2", "add", "I9", "2020-03-16", "2020-03-05")])
    out, conflicts, _ = S.resolve(ch)
    assert list(out["superseded_by"]) == ["N/3", "N/3", ""] and conflicts == []          # N/2 is itself replaced by N/3, so N/1 points to the live one


# ---- TESTER round 1 findings F4, F5, F6 -----------------------------------------------------------------------
def test_a_conflicted_add_followed_by_a_removal_still_lets_the_verifier_list_the_dates():
    ch = _chg([("N/1", "", "add", "I9", "2020-03-02", "2020-02-20"), ("N/2", "", "add", "I9", "2020-03-23", "2020-03-10"), ("N/3", "", "remove", "I9", "2020-05-04", "2020-04-20")])
    out, conflicts, _ = S.resolve(ch)
    assert out["conflict"].all() and {c["kind"].split(":")[0] for c in conflicts} == {"disagreeing notices", "withheld"}
    bad = V.verify(BASE_ROWS, out, SESS, counts={"Nifty 50": 4})                      # must not raise "remove of a non-member"
    assert bad != []


def test_a_removal_before_the_conflict_is_not_withheld():
    ch = _chg([("N/0", "", "remove", "I0", "2020-02-03", "2020-01-20"), ("N/1", "", "add", "I9", "2020-03-02", "2020-02-20"), ("N/2", "", "add", "I9", "2020-03-23", "2020-03-10")])
    out, _, _ = S.resolve(ch)
    assert list(out["conflict"]) == [False, True, True]


def test_a_reference_cycle_is_reported_as_a_conflict_not_silently_dropped():
    ch = _chg([("N/1", "2", "add", "I9", "2020-03-02", "2020-03-01"), ("N/2", "1", "add", "I9", "2020-03-09", "2020-03-01")])       # announced the same day: only the cycle is wrong
    out, conflicts, _ = S.resolve(ch)
    assert out["conflict"].all() and (out["superseded_by"] == "").all()
    assert len(conflicts) == 1 and conflicts[0]["kind"].startswith("reference cycle") and conflicts[0]["notices"] == ["N/1", "N/2"]


def test_a_notice_cannot_supersede_one_announced_after_it():
    ch = _chg([("N/1", "2", "add", "I9", "2020-03-02", "2020-02-20"), ("N/2", "", "add", "I9", "2020-03-09", "2020-03-01")])
    out, conflicts, _ = S.resolve(ch)
    assert out["conflict"].all() and (out["superseded_by"] == "").all()
    assert len(conflicts) == 1 and conflicts[0]["kind"].startswith("supersession out of order")


def test_an_earlier_removal_of_the_same_member_is_not_withheld_by_a_later_conflict():
    ch = _chg([("N/0", "", "remove", "I0", "2020-02-03", "2020-01-20"), ("N/1", "", "add", "I0", "2020-03-02", "2020-02-20"), ("N/2", "", "add", "I0", "2020-03-23", "2020-03-10")])
    out, _, _ = S.resolve(ch)
    assert list(out["conflict"]) == [False, True, True]                              # the removal took effect before the conflict: it is applied
    m = R.membership_by_session("Nifty 50", BASE_ROWS, out, SESS)
    assert "I0" not in m[date(2020, 2, 3)]


def test_a_removal_effective_the_same_day_as_the_conflict_is_withheld():
    ch = _chg([("N/1", "", "add", "I9", "2020-03-02", "2020-02-20"), ("N/2", "", "add", "I9", "2020-03-02", "2020-02-21"), ("N/3", "", "remove", "I9", "2020-03-02", "2020-02-25")])
    out, _, _ = S.resolve(ch)
    assert out["conflict"].all()
    assert V.verify(BASE_ROWS, out, SESS, counts={"Nifty 50": 4}) != []               # listed, not "remove of a non-member"


# ---- TESTER round 2 finding F7: cycles are found on the named-notice graph, whatever else the group holds -----
@pytest.mark.parametrize("cycle", [
    [("N/1", "2", "add", "I9", "2020-03-02", "2020-02-20"), ("N/2", "1", "add", "I9", "2020-03-02", "2020-02-20")],
    [("N/1", "3", "add", "I9", "2020-03-02", "2020-02-20"), ("N/2", "1", "add", "I9", "2020-03-02", "2020-02-20"), ("N/3", "2", "add", "I9", "2020-03-02", "2020-02-20")],
], ids=["two", "three"])
def test_a_cycle_is_a_conflict_even_when_the_member_leaves_and_returns_later(cycle):
    later = [("N/8", "", "remove", "I9", "2020-05-04", "2020-04-20"), ("N/9", "", "add", "I9", "2020-06-01", "2020-05-20")]
    out, conflicts, _ = S.resolve(_chg(cycle + later))
    loops = [c for c in conflicts if c["kind"].startswith("reference cycle")]
    assert [c["notices"] for c in loops] == [[r[0] for r in cycle]]                    # every notice of the cycle is listed
    assert out["conflict"].all() and (out["superseded_by"] == "").all()                # not applied, and what follows is withheld
    assert V.verify(BASE_ROWS, out, SESS, counts={"Nifty 50": 4}) != []                # listed dates, not "remove of a non-member"


def test_a_later_notice_that_names_a_member_of_a_cycle_settles_it():
    ch = _chg([("N/1", "2", "add", "I9", "2020-03-02", "2020-02-20"), ("N/2", "1", "add", "I9", "2020-03-02", "2020-02-20"),
               ("N/3", "1,2", "add", "I9", "2020-03-16", "2020-03-05")])
    out, conflicts, _ = S.resolve(ch)
    assert conflicts == [] and list(out["superseded_by"]) == ["N/3", "N/3", ""]
