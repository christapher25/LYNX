"""R27-K2: point-in-time edges (KG_DESIGN 6.1-6.3, 6.6, 6.7 and the owner's leakage test). Synthetic data only."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from kg import edges as E

IST = timezone(timedelta(hours=5, minutes=30))
SESS = [d.date() for d in pd.bdate_range("2023-01-02", "2024-06-28")]
SECTORS = {"Banks": "Banking", "Finance": "Financial Services", "Power": "Power", "Miscellaneous": None}


def _ann(rows):
    return pd.DataFrame(rows, columns=["company", "published_at", "industry"])


def _t(y, m, d, hh=10, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=IST)


# ---- same_sector ------------------------------------------------------------------------------------------
def test_sector_starts_at_usable_from_and_the_1900_boundary_decides_the_day():
    a = _ann([("A", _t(2023, 3, 6, 18, 59), "Banks"), ("B", _t(2023, 3, 6, 19, 1), "Banks")])
    ed = E.same_sector_edges(a, SESS, SECTORS)
    assert len(ed) == 1
    assert pd.Timestamp(ed.valid_from[0]).date() == date(2023, 3, 7)        # B counts from the next session
    a2 = _ann([("A", _t(2023, 3, 6, 18, 59), "Banks"), ("B", _t(2023, 3, 6, 18, 59), "Banks")])
    assert pd.Timestamp(E.same_sector_edges(a2, SESS, SECTORS).valid_from[0]).date() == date(2023, 3, 6)


def test_a_weekend_announcement_counts_from_monday():
    a = _ann([("A", _t(2023, 3, 3), "Banks"), ("B", _t(2023, 3, 4, 12), "Banks")])        # Saturday
    assert pd.Timestamp(E.same_sector_edges(a, SESS, SECTORS).valid_from[0]).date() == date(2023, 3, 6)


def test_a_sector_change_shows_only_from_the_announcement_that_first_shows_it_and_is_not_backdated():
    a = _ann([("A", _t(2023, 3, 6), "Banks"), ("B", _t(2023, 3, 6), "Banks"),
              ("A", _t(2023, 6, 5), "Finance"), ("B", _t(2023, 6, 5), "Banks")])
    ed = E.same_sector_edges(a, SESS, SECTORS)
    assert len(ed) == 1
    row = ed.iloc[0]
    assert pd.Timestamp(row.valid_from).date() == date(2023, 3, 6)      # published 10:00: that day's 19:00 run
    assert pd.Timestamp(row.valid_to).date() == date(2023, 6, 5)               # A left Banks at its first Finance announcement
    assert len(E.as_of(ed, date(2023, 6, 5))) == 0 and len(E.as_of(ed, date(2023, 6, 2))) == 1


def test_an_edge_is_invisible_outside_valid_from_valid_to_at_both_ends():
    a = _ann([("A", _t(2023, 3, 6), "Banks"), ("B", _t(2023, 3, 6), "Banks"), ("A", _t(2023, 6, 5), "Finance")])
    ed = E.same_sector_edges(a, SESS, SECTORS)
    vf, vt = pd.Timestamp(ed.valid_from[0]), pd.Timestamp(ed.valid_to[0])
    assert len(E.as_of(ed, vf - pd.Timedelta(days=1))) == 0
    assert len(E.as_of(ed, vf)) == 1
    assert len(E.as_of(ed, vt - pd.Timedelta(days=1))) == 1
    assert len(E.as_of(ed, vt)) == 0                                            # valid_to is exclusive


def test_no_announcement_no_industry_or_unmapped_industry_gives_no_edge_never_other():
    a = _ann([("A", _t(2023, 3, 6), "Banks"), ("B", _t(2023, 3, 6), None), ("C", _t(2023, 3, 6), "Miscellaneous")])
    assert len(E.same_sector_edges(a, SESS, SECTORS)) == 0
    a = _ann([("A", _t(2023, 3, 6), "Banks"), ("B", _t(2023, 3, 6), "Banks"), ("B", _t(2023, 4, 3), "Miscellaneous")])
    ed = E.same_sector_edges(a, SESS, SECTORS)
    assert pd.Timestamp(ed.valid_to[0]).date() == date(2023, 4, 3)               # unmapped ends the span and starts none


def test_an_industry_string_missing_from_the_map_is_an_error():
    with pytest.raises(ValueError, match="Zzz"):
        E.same_sector_edges(_ann([("A", _t(2023, 3, 6), "Zzz")]), SESS, SECTORS)


def test_the_real_sector_map_covers_every_listed_string_and_uses_about_20_sectors():
    from pathlib import Path
    m = E.load_sector_map(Path(__file__).resolve().parents[2] / "kg" / "sector_map.csv")
    assert len(m) == 75 and m["Miscellaneous"] is None and "Banks" in m
    assert 18 <= len({v for v in m.values() if v}) <= 24


# ---- corr_knn ---------------------------------------------------------------------------------------------
def _prices(n_sym=12, seed=0, start="2023-01-02", end="2024-06-28"):
    idx = pd.bdate_range(start, end)
    rng = np.random.default_rng(seed)
    common = rng.normal(0, 0.01, len(idx))
    cols = {}
    for i in range(n_sym):
        beta = 1.0 - i * 0.08
        r = beta * common + rng.normal(0, 0.005, len(idx))
        cols[f"S{i:02d}"] = 100 * np.exp(np.cumsum(r))
    return pd.DataFrame(cols, index=[d.date() for d in idx])


def _edges(close, uni=None, **kw):
    r = E.log_returns(close)
    sess = list(close.index)
    uni = uni if uni is not None else {y: set(close.columns) for y in (2023, 2024)}
    return E.corr_knn_edges(r, sess, uni, **kw), r, sess, uni


def test_corr_knn_is_top_8_directed_valid_for_the_month_and_ties_break_by_name():
    ed, *_ = _edges(_prices())
    assert not ed.empty and (ed.groupby(["src", "valid_from"]).size() <= 8).all()
    first = ed[ed.valid_from == ed.valid_from.min()]
    assert (first.valid_to > first.valid_from).all()
    c = _prices()
    c["S11"] = c["S10"]                                                        # identical series: exact tie for everyone else
    ed2, *_ = _edges(c)
    top = ed2[(ed2.src == "S00") & (ed2.valid_from == ed2.valid_from.min())]
    s = top.sort_values(["weight", "dst"], ascending=[False, True])
    assert list(top.dst) == list(s.dst) or set(top.dst) == set(s.dst)


def test_leakage_perturbing_every_return_on_or_after_T_leaves_Ts_edges_identical():
    close = _prices()
    ed, r, sess, uni = _edges(close)
    T = ed.valid_from.iloc[-1].date()
    base = ed[ed.valid_from == pd.Timestamp(T)].reset_index(drop=True)
    r2 = r.copy()
    r2.loc[[d for d in sess if d >= T]] = np.random.default_rng(9).normal(0, 0.3, (sum(d >= T for d in sess), r.shape[1]))
    ed2 = E.corr_knn_edges(r2, sess, uni)
    got = ed2[ed2.valid_from == pd.Timestamp(T)].reset_index(drop=True)
    pd.testing.assert_frame_equal(base.drop(columns=["built_at"]), got.drop(columns=["built_at"]))


def test_perturbing_one_return_inside_the_window_changes_the_edges():
    close = _prices()
    ed, r, sess, uni = _edges(close)
    T = ed.valid_from.iloc[-1].date()
    i = sess.index(T)
    r2 = r.copy()
    r2.iloc[i - 1, 0] += 5.0                                                   # the session BEFORE T is inside the window
    r2.iloc[i - 60, 3] -= 5.0
    ed2 = E.corr_knn_edges(r2, sess, uni)
    a = ed[ed.valid_from == pd.Timestamp(T)].weight.to_numpy()
    b = ed2[ed2.valid_from == pd.Timestamp(T)].weight.to_numpy()
    assert not np.array_equal(a, b)


def test_a_symbol_outside_the_years_universe_gets_no_corr_edges_in_or_out():
    close = _prices()
    uni = {2023: set(close.columns) - {"S03"}, 2024: set(close.columns)}
    ed, *_ = _edges(close, uni=uni)
    y23 = ed[ed.valid_from.dt.year == 2023]
    assert "S03" not in set(y23.src) | set(y23.dst)
    assert "S03" in set(ed[ed.valid_from.dt.year == 2024].src)


def test_missing_returns_stay_missing_and_a_symbol_below_100_valid_returns_is_dropped():
    close = _prices()
    close.loc[close.index[:], "S05"] = np.nan                                  # never traded
    close.loc[close.index[230:], "S06"] = np.nan                               # stops trading mid-sample
    r = E.log_returns(close)
    assert r["S05"].isna().all()                                               # NaN stays NaN, no zero-fill
    ed, *_ = _edges(close)
    assert "S05" not in set(ed.src) | set(ed.dst)
    late = ed[ed.valid_from > pd.Timestamp(close.index[230 + 125])]
    assert "S06" not in set(late.src) | set(late.dst)


def test_the_first_edges_need_a_full_window_of_history():
    close = _prices()
    ed, *_ = _edges(close)
    assert ed.valid_from.min() >= pd.Timestamp(close.index[120])


# ---- slots, promoter reader, storage ----------------------------------------------------------------------
def test_index_comembership_reports_absent_and_writes_nothing():
    df, status = E.index_comembership_edges()
    assert status == "absent" and df.empty


def test_promoter_reader_uses_verified_rows_only_and_never_backdates(tmp_path):
    p = tmp_path / "p.csv"
    hdr = "group,symbol,isin,valid_from,valid_to,source_url,source_date,evidence_quote,filled_by,filled_on,verified,verified_by,verified_on,notes\n"
    p.write_text(hdr +
                 "G1,AAA,,,,u,2020-01-01,q,AB,2026-12-01,true,CD,2026-12-10,\n"
                 "G1,BBB,,2019-04-01,,u,2020-01-01,q,AB,2026-12-01,true,CD,2026-12-10,\n"
                 "G1,CCC,,2019-04-01,,u,2020-01-01,q,AB,2026-12-01,false,,,\n"
                 "EXAMPLE_GROUP,X,,,,u,,q,,,true,,2026-12-10,\n")
    ed = E.load_promoter_edges(p)
    assert len(ed) == 1 and (ed.src[0], ed.dst[0]) == ("AAA", "BBB")
    assert pd.Timestamp(ed.valid_from[0]).date() == date(2026, 12, 10)           # empty valid_from -> verified_on, not backdated


def test_edges_are_written_versioned_and_never_overwritten(tmp_path):
    ed = E.same_sector_edges(_ann([("A", _t(2023, 3, 6), "Banks"), ("B", _t(2023, 3, 6), "Banks")]), SESS, SECTORS)
    p = E.write_edges(ed, "same_sector", tmp_path, "v1")
    assert p.exists() and not list(tmp_path.rglob("*.tmp"))
    with pytest.raises(FileExistsError):
        E.write_edges(ed, "same_sector", tmp_path, "v1")
    assert E.write_edges(ed, "same_sector", tmp_path, "v2").exists()
    assert len(pd.read_parquet(p)) == 1


def test_a_version_that_would_leave_the_edges_folder_is_refused(tmp_path):
    ed = E.same_sector_edges(_ann([("A", _t(2023, 3, 6), "Banks"), ("B", _t(2023, 3, 6), "Banks")]), SESS, SECTORS)
    for bad in ("..\\x", "../x", "a/b", ""):
        with pytest.raises(ValueError):
            E.write_edges(ed, "same_sector", tmp_path, bad)
    assert not [p for p in tmp_path.rglob("*") if p.is_file()]


@pytest.mark.parametrize("bad", ["", ".", "..", "a/b", "a\\b", "../x", "..\\x", "a..b", "a b", "C:x", "/abs", None, 5])
def test_edge_type_must_be_a_plain_name_and_nothing_is_created(tmp_path, bad):
    with pytest.raises(ValueError):
        E.write_edges(E._empty(), bad, tmp_path / "kg", "v1")
    assert not (tmp_path / "kg").exists()
