"""R27-N1: base snapshot by reverse reconstruction, and the end-to-end property: today's list -> undo -> forward reconstruction gives today's list back."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pandas as pd
import pytest

from constituents import build as B
from constituents import reconstruct as R
from constituents import verify as V
from constituents.schema import CHANGE_COLUMNS, INDEX_COUNTS

IST = timezone(timedelta(hours=5, minutes=30))
CSV = "Company Name,Industry,Symbol,Series,ISIN Code\nAlpha Ltd.,X,AAA,EQ,INE001\nBeta Ltd.,X,BBB,EQ,INE002\nGamma Ltd.,X,CCC,EQ,INE003\n"


def _today(index="Nifty 50", raw=CSV):
    return {index: {"rows": B.read_official_list(raw.encode()), "url": "https://nsearchives.nseindia.com/content/indices/ind_x.csv", "fetched_at": "t", "sha256": "h"}}


def _chg(rows, index="Nifty 50"):
    """rows: (action, symbol, isin, effective, announced)"""
    return pd.DataFrame([(index, s, i, e, a, f"https://doc/{e}.pdf", f"quote {a} {s}", datetime.fromisoformat(an).replace(tzinfo=IST, hour=18))
                         for a, s, i, e, an in rows], columns=CHANGE_COLUMNS)


def _only(index, today):
    """Build with the other six indices empty-handed: pad their lists so build_base has all seven."""
    full = {i: {"rows": [], "url": "u", "fetched_at": "t", "sha256": "h"} for i in INDEX_COUNTS}
    full.update(today)
    return full


def test_the_official_list_is_read_with_verbatim_csv_line_quotes():
    rows = B.read_official_list(CSV.encode())
    assert [r["isin"] for r in rows] == ["INE001", "INE002", "INE003"]
    assert all(r["quote"] in CSV for r in rows) and rows[0]["quote"] == "Alpha Ltd.,X,AAA,EQ,INE001"
    with pytest.raises(ValueError, match="lacks columns"):
        B.read_official_list(b"a,b\n1,2\n")
    with pytest.raises(ValueError, match="duplicate ISIN"):
        B.read_official_list((CSV + "Dup,X,DDD,EQ,INE001\n").encode())


def test_undoing_an_add_removes_the_member_and_undoing_a_remove_puts_it_back_with_that_changes_own_source():
    ch = _chg([("add", "CCC", "INE003", "2020-03-19", "2020-03-16"), ("remove", "OLD", "INE000", "2020-03-19", "2020-03-16")])
    base, rep = B.build_base(_only("Nifty 50", _today()), ch, date(2015, 1, 1))
    b = base[base["index"] == "Nifty 50"].set_index("isin")
    assert set(b.index) == {"INE000", "INE001", "INE002"}                      # CCC was added after the base; OLD was still a member
    assert b.loc["INE000", "source_url"] == "https://doc/2020-03-19.pdf" and b.loc["INE000", "quote"].startswith("quote")
    assert b.loc["INE001", "quote"] == "Alpha Ltd.,X,AAA,EQ,INE001"
    assert rep["conflicts"] == [] and len(rep["undone"]) == 2 and rep["counts"]["Nifty 50"] == 3


def test_changes_not_after_the_base_date_are_left_alone():
    ch = _chg([("add", "CCC", "INE003", "2014-06-02", "2014-05-20")])
    base, rep = B.build_base(_only("Nifty 50", _today()), ch, date(2015, 1, 1))
    assert set(base[base["index"] == "Nifty 50"]["isin"]) == {"INE001", "INE002", "INE003"} and rep["undone"] == []


def test_a_change_that_cannot_be_undone_is_listed_as_a_conflict_not_repaired():
    ch = _chg([("add", "ZZZ", "INE999", "2020-03-19", "2020-03-16"), ("remove", "AAA", "INE001", "2019-01-02", "2019-01-01")])
    base, rep = B.build_base(_only("Nifty 50", _today()), ch, date(2015, 1, 1))
    assert [c[3] for c in rep["conflicts"]] == ["INE999", "INE001"] and all(c[0] == "Nifty 50" for c in rep["conflicts"])
    assert set(base[base["index"] == "Nifty 50"]["isin"]) == {"INE001", "INE002", "INE003"}      # untouched by the conflicting changes


def test_a_missing_official_list_fails_loudly():
    with pytest.raises(ValueError, match="no official list"):
        B.build_base(_today(), _chg([]), date(2015, 1, 1))


def test_round_trip_forward_reconstruction_from_the_built_base_gives_todays_list_back_on_every_session():
    ch = _chg([("add", "CCC", "INE003", "2020-03-19", "2020-03-16"), ("remove", "OLD", "INE000", "2020-03-19", "2020-03-16"),
               ("add", "OLD", "INE000", "2016-01-04", "2015-12-20"), ("remove", "BBB", "INE002", "2022-06-01", "2022-05-20"),
               ("add", "BBB", "INE002", "2022-09-01", "2022-08-20")])
    full = _only("Nifty 50", _today())
    base, rep = B.build_base(full, ch, date(2015, 1, 1))
    assert rep["conflicts"] == []
    sessions = [d.date() for d in pd.bdate_range("2015-01-01", "2023-01-31")]
    m = R.membership_by_session("Nifty 50", base, ch, sessions)
    assert m[sessions[-1]] == frozenset({"INE001", "INE002", "INE003"})
    assert m[date(2020, 3, 18)] == frozenset({"INE000", "INE001", "INE002"}) and m[date(2020, 3, 19)] == frozenset({"INE001", "INE002", "INE003"})
    assert 2 in {len(v) for v in m.values()}                                   # BBB's gap shows up as a count change the verifier will list
    bad = V.verify(base, ch, sessions, counts={"Nifty 50": 3})
    assert {d for _, d, _, _ in bad} == {s for s in sessions if s < date(2016, 1, 4) or date(2022, 6, 1) <= s < date(2022, 9, 1)}   # OLD joined in 2016; BBB left for 3 months
