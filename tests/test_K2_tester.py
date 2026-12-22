"""K2 TESTER: edge cases for the point-in-time KG edges. Synthetic only, tmp_path only; nothing reads or writes data/. Strict xfail = open defect."""
from __future__ import annotations

import time
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest
from loguru import logger

from kg import edges as E

DEFECT = lambda why: pytest.mark.xfail(strict=True, reason=why)   # flips to a failure when DEV fixes it: then remove the mark
IST = timezone(timedelta(hours=5, minutes=30))
SESS = [d.date() for d in pd.bdate_range("2023-01-02", "2024-06-28")]
SECT = {"Banks": "Banking", "Finance": "Financial Services", "Misc": None}


def _t(y, m, d, hh=10):
    return datetime(y, m, d, hh, 0, tzinfo=IST)


def _ann(rows):
    return pd.DataFrame(rows, columns=["company", "published_at", "industry"])


def _returns(n_sym=10, seed=0, sessions=SESS):
    rng = np.random.default_rng(seed)
    base = rng.normal(0, 0.01, len(sessions))
    cols = {f"S{k:02d}": 0.5 * base + rng.normal(0, 0.01, len(sessions)) for k in range(n_sym)}
    return pd.DataFrame(cols, index=sessions)


def _uni(r, years=(2023, 2024)):
    return {y: set(r.columns) for y in years}


# ---- corr_knn ---------------------------------------------------------------------------------------------------------------------------
def test_a_returns_frame_missing_the_first_session_does_not_leak_day_T_into_the_window():
    r = _returns().iloc[1:]                                               # index no longer equals SESS
    T = [s for s in E.month_starts(SESS) if s > date(2023, 9, 1)][0]
    try:
        a = E.corr_knn_edges(r, SESS, _uni(r), start=T)
    except (ValueError, AssertionError, KeyError):
        return
    r2 = r.copy()
    r2.loc[T] = r2.loc[T].to_numpy()[::-1] * 7.0                           # rewrite the return of day T
    b = E.corr_knn_edges(r2, SESS, _uni(r2), start=T)
    first = lambda df: df[df.valid_from == pd.Timestamp(T)].sort_values(["src", "dst"]).reset_index(drop=True)      # noqa: E731
    pd.testing.assert_frame_equal(first(a).drop(columns=["built_at"]), first(b).drop(columns=["built_at"]))


def test_the_edge_weight_is_the_pairwise_complete_pearson_on_the_trailing_window():
    r = _returns(5, seed=2)
    T = [s for s in E.month_starts(SESS) if s > date(2023, 9, 1)][0]
    i = SESS.index(T)
    r.iloc[i - 60:i - 50, 0] = np.nan                                      # S00 has 10 gaps in the window
    ed = E.corr_knn_edges(r, SESS, _uni(r), start=T)
    row = ed[(ed.valid_from == pd.Timestamp(T)) & (ed.src == "S00") & (ed.dst == "S01")].iloc[0]
    w = r.iloc[i - 120:i][["S00", "S01"]].dropna()
    assert row.weight == pytest.approx(np.corrcoef(w["S00"], w["S01"])[0, 1], abs=1e-12)


def test_fewer_than_k_candidates_gives_all_of_them_and_never_a_self_edge():
    r = _returns(5)
    ed = E.corr_knn_edges(r, SESS, _uni(r), start=date(2023, 9, 1))
    one = ed[ed.valid_from == ed.valid_from.min()]
    assert (one.groupby("src").size() == 4).all() and not (one.src == one.dst).any() and len(one) == 20


def test_a_zero_variance_symbol_gets_no_edges_and_does_not_break_the_others():
    r = _returns(6)
    r["S05"] = 0.001                                                       # a constant return: correlation undefined
    ed = E.corr_knn_edges(r, SESS, _uni(r), start=date(2023, 9, 1))
    assert not ((ed.src == "S05") | (ed.dst == "S05")).any() and len(ed) > 0
    assert np.isfinite(ed.weight).all()


def test_snapshots_tile_time_with_no_gap_and_no_overlap():
    r = _returns(6)
    ed = E.corr_knn_edges(r, SESS, _uni(r), start=date(2023, 7, 1))
    starts = E.month_starts(SESS)
    for day in [s for s in SESS if s >= date(2023, 7, 3)][::17]:
        live = E.as_of(ed, day)
        assert live.valid_from.nunique() == 1, f"{day}: edges of two snapshots are live together"
        assert pd.Timestamp(live.valid_from.iloc[0]).date() == max(s for s in starts if s <= day)
        assert (live.groupby("src").size() <= E.CORR_K).all()


def test_the_last_snapshot_stays_open_and_as_of_far_in_the_future_still_returns_it_info():
    r = _returns(4)
    ed = E.corr_knn_edges(r, SESS, _uni(r), start=date(2023, 7, 1))
    assert ed.valid_to.isna().any()
    assert len(E.as_of(ed, date(2035, 1, 1))) > 0                         # by design: a consumer must cap as_of at the data end


def test_start_filters_whole_months_and_a_start_after_the_data_gives_an_empty_valid_frame():
    r = _returns(4)
    ed = E.corr_knn_edges(r, SESS, _uni(r), start=date(2024, 3, 1))
    assert pd.Timestamp(ed.valid_from.min()).date() >= date(2024, 3, 1)
    none = E.corr_knn_edges(r, SESS, _uni(r), start=date(2031, 1, 1))
    assert len(none) == 0 and list(none.columns) == E.EDGE_COLUMNS


def test_a_month_that_starts_on_a_holiday_uses_the_first_session_present():
    sess = [s for s in SESS if s != date(2023, 10, 2)]
    r = _returns(4, sessions=sess)
    ed = E.corr_knn_edges(r, sess, _uni(r), start=date(2023, 9, 1))
    assert pd.Timestamp(date(2023, 10, 3)) in set(ed.valid_from) and pd.Timestamp(date(2023, 10, 2)) not in set(ed.valid_from)


def test_an_empty_universe_year_or_unknown_columns_give_no_edges_and_no_crash():
    r = _returns(4)
    assert len(E.corr_knn_edges(r, SESS, {2023: set(), 2024: {"NOPE"}}, start=date(2023, 9, 1))) == 0


def test_log_returns_never_make_a_return_from_a_missing_or_non_positive_close():
    close = pd.DataFrame({"A": [10.0, np.nan, 11.0, 12.0, 0.0, 5.0, -1.0, 4.0]})
    r = E.log_returns(close)["A"]
    assert r.isna().tolist() == [True, True, True, False, True, True, True, True]
    assert r.iloc[3] == pytest.approx(np.log(12 / 11))


# ---- same_sector -----------------------------------------------------------------------------------------------------------------------
def test_three_companies_with_staggered_spans_give_exactly_the_hand_computed_edges():
    a = _ann([("A", _t(2023, 3, 6), "Banks"), ("B", _t(2023, 4, 3), "Banks"), ("B", _t(2023, 5, 8), "Finance"),
              ("C", _t(2023, 5, 15), "Banks")])
    ed = E.same_sector_edges(a, SESS, SECT).sort_values(["src", "dst"]).reset_index(drop=True)
    got = [(r.src, r.dst, pd.Timestamp(r.valid_from).date(), None if pd.isna(r.valid_to) else pd.Timestamp(r.valid_to).date()) for r in ed.itertuples()]
    assert got == [("A", "B", date(2023, 4, 3), date(2023, 5, 8)), ("A", "C", date(2023, 5, 15), None)]       # B left Banks before C arrived: no B-C edge


def test_a_company_that_goes_unmapped_then_returns_has_two_separate_spans():
    a = _ann([("A", _t(2023, 3, 6), "Banks"), ("B", _t(2023, 3, 6), "Banks"), ("A", _t(2023, 5, 8), "Misc"), ("A", _t(2023, 8, 7), "Banks")])
    ed = E.same_sector_edges(a, SESS, SECT).sort_values("valid_from").reset_index(drop=True)
    assert [(pd.Timestamp(v).date(), None if pd.isna(t) else pd.Timestamp(t).date()) for v, t in zip(ed.valid_from, ed.valid_to)] == \
        [(date(2023, 3, 6), date(2023, 5, 8)), (date(2023, 8, 7), None)]


def test_two_announcements_on_one_usable_day_with_different_sectors_the_later_one_wins():
    a = _ann([("A", _t(2023, 3, 6, 9), "Banks"), ("A", _t(2023, 3, 6, 15), "Finance"), ("B", _t(2023, 3, 6), "Finance")])
    ed = E.same_sector_edges(a, SESS, SECT)
    assert len(ed) == 1 and ed.iloc[0].source.endswith("Financial Services")


def test_repeating_the_same_announcements_gives_identical_edges():
    a = _ann([("A", _t(2023, 3, 6), "Banks"), ("B", _t(2023, 3, 7), "Banks")])
    one = E.same_sector_edges(a, SESS, SECT, built_at="x")
    two = E.same_sector_edges(pd.concat([a, a], ignore_index=True), SESS, SECT, built_at="x")
    pd.testing.assert_frame_equal(one, two)


def test_naive_timestamps_are_refused_and_an_announcement_after_the_last_session_is_dropped_not_guessed():
    naive = _ann([("A", datetime(2023, 3, 6, 10), "Banks")])
    with pytest.raises(ValueError):
        E.same_sector_edges(naive, SESS, SECT)
    late = _ann([("A", _t(2023, 3, 6), "Banks"), ("B", _t(2030, 1, 1), "Banks")])
    assert len(E.same_sector_edges(late, SESS, SECT)) == 0


def test_a_company_with_only_missing_industry_rows_is_not_in_any_sector():
    a = _ann([("A", _t(2023, 3, 6), None), ("A", _t(2023, 3, 7), None), ("B", _t(2023, 3, 6), "Banks")])
    assert len(E.same_sector_edges(a, SESS, SECT)) == 0


def test_a_big_sector_expands_in_reasonable_time_and_each_pair_is_stored_once_sorted():
    a = _ann([(f"C{k:03d}", _t(2023, 3, 6), "Banks") for k in range(300)])
    t = time.time()
    ed = E.same_sector_edges(a, SESS, SECT)
    assert len(ed) == 300 * 299 // 2 and (ed.src < ed.dst).all() and time.time() - t < 30


# ---- promoter reader ---------------------------------------------------------------------------------------------------------------------
def _csv(tmp_path, rows):
    p = tmp_path / "pg.csv"
    df = pd.DataFrame(rows, columns=["group", "symbol", "valid_from", "valid_to", "verified", "verified_on", "source"])
    df = df.assign(isin=["INE000" + s[0] + "01001" for s in df["symbol"]], filled_by="filler", verified_by="checker", source_url="u", evidence_quote="q")     # K1's reader needs these
    df.to_csv(p, index=False)
    return p


def test_promoter_rows_unverified_or_without_a_verified_date_or_example_are_skipped(tmp_path):
    p = _csv(tmp_path, [("G", "A", "", "", "true", "2025-03-01", "d"), ("G", "B", "", "", "false", "2025-03-01", "d"), ("G", "C", "", "", "true", "", "d"),
                        ("EXAMPLE", "D", "", "", "true", "2025-03-01", "d"), ("EXAMPLE", "E", "", "", "true", "2025-03-01", "d")])
    assert len(E.load_promoter_edges(p)) == 0


def test_promoter_group_of_three_gives_three_edges_from_the_latest_start_and_a_bad_date_is_loud(tmp_path):
    p = _csv(tmp_path, [("G", "A", "", "", "TRUE", "2025-03-01", "d"), ("G", "B", "", "", "true", "2025-04-01", "d"), ("G", "C", "2025-05-01", "", "true", "2025-04-01", "d")])
    ed = E.load_promoter_edges(p)
    assert len(ed) == 3 and set(zip(ed.src, ed.dst)) == {("A", "B"), ("A", "C"), ("B", "C")}
    assert pd.Timestamp(ed[(ed.src == "A") & (ed.dst == "B")].valid_from.iloc[0]).date() == date(2025, 4, 1)      # not backdated before B was verified
    bad = _csv(tmp_path, [("G", "A", "", "", "true", "not-a-date", "d"), ("G", "B", "", "", "true", "2025-04-01", "d")])
    said = []
    sink = logger.add(said.append, format="{message}")
    try:
        assert len(E.load_promoter_edges(bad)) == 0                                  # no edge comes from the bad row
    finally:
        logger.remove(sink)
    assert [m.strip() for m in said] == ["promoter row 2 (G/A) skipped: verified without a valid verified_on date"]      # never silently


def test_promoter_interval_that_ends_before_the_other_member_joins_gives_no_edge(tmp_path):
    p = _csv(tmp_path, [("G", "A", "2024-01-01", "2024-06-01", "true", "2025-01-01", "d"), ("G", "B", "2024-07-01", "", "true", "2025-01-01", "d")])
    assert len(E.load_promoter_edges(p)) == 0


# ---- storage ----------------------------------------------------------------------------------------------------------------------------------
def test_an_empty_edge_frame_round_trips_through_parquet_and_as_of(tmp_path):
    p = E.write_edges(E._empty(), "corr_knn", tmp_path, "v1")
    back = pd.read_parquet(p)
    assert list(back.columns) == E.EDGE_COLUMNS and len(E.as_of(back, date(2024, 1, 2))) == 0


def test_edges_survive_a_parquet_round_trip_with_open_ends_and_as_of_agrees(tmp_path):
    r = _returns(4)
    ed = E.corr_knn_edges(r, SESS, _uni(r), start=date(2023, 7, 1))
    back = pd.read_parquet(E.write_edges(ed, "corr_knn", tmp_path, "v1"))
    for day in (date(2023, 7, 3), date(2023, 12, 15), date(2024, 6, 28)):
        pd.testing.assert_frame_equal(E.as_of(ed, day).reset_index(drop=True), E.as_of(back, day).reset_index(drop=True), check_dtype=False)


# ---- added after the mutant run ------------------------------------------------------------------------------------------------------------
def test_tied_correlations_break_by_symbol_name_not_column_order():
    base = _returns(1)["S00"]
    r = pd.DataFrame({n: base for n in ["Z", "Q", "M", "B", "A"]})                  # identical series, columns deliberately not in name order
    ed = E.corr_knn_edges(r, SESS, _uni(r), k=1, start=date(2023, 9, 1))
    first = ed[ed.valid_from == ed.valid_from.min()].set_index("src").dst
    assert first["Z"] == "A" and first["Q"] == "A" and first["A"] == "B"


@pytest.mark.parametrize("valid, kept", [(99, False), (100, True)])
def test_the_hundred_valid_returns_rule_at_the_boundary(valid, kept):
    r = _returns(4)
    T = [s for s in E.month_starts(SESS) if s > date(2023, 9, 1)][0]
    i = SESS.index(T)
    r.iloc[i - 120:i - 120 + (120 - valid), 0] = np.nan                                # S00 has exactly `valid` returns in the window
    ed = E.corr_knn_edges(r, SESS, _uni(r), start=T)
    live = ed[ed.valid_from == pd.Timestamp(T)]
    assert (("S00" in set(live.src)) == kept) and (("S00" in set(live.dst)) == kept)


# ---- round 1 -----------------------------------------------------------------------------------------------------------------------------
def test_a_returns_frame_with_a_timestamp_index_gives_the_same_edges_not_silence():
    r = _returns(5)
    a = E.corr_knn_edges(r, SESS, _uni(r), start=date(2023, 9, 1), built_at="x")
    r2 = r.copy()
    r2.index = pd.to_datetime(r2.index)
    try:
        b = E.corr_knn_edges(r2, SESS, _uni(r2), start=date(2023, 9, 1), built_at="x")
    except (ValueError, TypeError, KeyError):
        return
    assert len(a) > 0 and len(b) == len(a)


def test_a_frame_with_a_missing_session_gives_the_same_edges_as_the_full_frame_with_a_nan_row():
    r = _returns(5)
    T = [s for s in E.month_starts(SESS) if s > date(2023, 9, 1)][0]
    gap = SESS[SESS.index(T) - 30]
    full = r.copy()
    full.loc[gap] = np.nan
    short = r.drop(index=gap)
    a = E.corr_knn_edges(full, SESS, _uni(r), start=T, built_at="x")
    b = E.corr_knn_edges(short, SESS, _uni(r), start=T, built_at="x")
    pd.testing.assert_frame_equal(a, b)


def test_a_frame_with_extra_sessions_not_in_the_calendar_is_ignored_for_the_window():
    r = _returns(5)
    extra = r.copy()
    extra.loc[date(2023, 9, 3)] = 5.0                              # a Sunday, not a session
    extra = extra.sort_index()
    T = [s for s in E.month_starts(SESS) if s > date(2023, 9, 1)][0]
    pd.testing.assert_frame_equal(E.corr_knn_edges(r, SESS, _uni(r), start=T, built_at="x"), E.corr_knn_edges(extra, SESS, _uni(r), start=T, built_at="x"))


def test_a_frame_with_duplicate_dates_fails_loudly_not_silently():
    r = _returns(4)
    dup = pd.concat([r, r.iloc[[5]]])
    with pytest.raises(ValueError):
        E.corr_knn_edges(dup, SESS, _uni(r), start=date(2023, 9, 1))


@pytest.mark.parametrize("version", ["", ".", "..", "a/b", "a\\b", "../x", "..\\x", "a..b", "x y", "v1;", "C:x", "/abs"])
def test_a_bad_version_is_refused_before_anything_is_created(tmp_path, version):
    with pytest.raises(ValueError):
        E.write_edges(E._empty(), "corr_knn", tmp_path / "kg", version)
    assert not (tmp_path / "kg").exists()


@pytest.mark.parametrize("version", ["v1", "20261216_024555", "2026-12-16", "v1.2"])
def test_a_plain_version_is_accepted(tmp_path, version):
    assert E.write_edges(E._empty(), "corr_knn", tmp_path / "kg", version).exists()


def test_an_edge_type_that_would_leave_the_edges_folder_is_refused(tmp_path):
    with pytest.raises(ValueError):
        E.write_edges(E._empty(), "../../escape", tmp_path / "kg" / "a", "v1")
    assert not (tmp_path / "kg" / "escape__v1.parquet").exists() and not list(tmp_path.rglob("escape__v1.parquet"))


# ---- K2b: same-known-sector exclusion in corr_knn -------------------------------------------------------------------------------------------
def _sp(rows):
    return pd.DataFrame([(c, s, pd.Timestamp(a), pd.NaT if b is None else pd.Timestamp(b)) for c, s, a, b in rows], columns=["company", "sector", "start", "end"])


def _edges_k(spans=None, n=14, k=4, excluded=None):
    r = _returns(n)
    return E.corr_knn_edges(r, SESS, _uni(r), k=k, spans=spans, excluded=excluded, built_at="x")


def test_k2b_no_edge_joins_two_companies_of_one_known_sector_and_every_other_edge_survives_when_k_is_large():
    spans = _sp([(f"S{i:02d}", "A" if i < 7 else "B", "2000-01-01", None) for i in range(14)])
    ed = _edges_k(spans, k=13)
    sec = {f"S{i:02d}": "A" if i < 7 else "B" for i in range(14)}
    assert len(ed) and all(sec[s] != sec[d] for s, d in zip(ed.src, ed.dst))
    base = _edges_k(None, k=13)
    cross = base[[sec[s] != sec[d] for s, d in zip(base.src, base.dst)]]
    pd.testing.assert_frame_equal(ed.sort_values(["valid_from", "src", "dst"]).reset_index(drop=True), cross.sort_values(["valid_from", "src", "dst"]).reset_index(drop=True))


def test_k2b_weights_of_the_surviving_edges_are_unchanged():
    spans = _sp([("S00", "A", "2000-01-01", None), ("S01", "A", "2000-01-01", None)])
    a, b = _edges_k(None), _edges_k(spans)
    m = a.merge(b, on=["src", "dst", "valid_from"], suffixes=("_a", "_b"))
    assert len(m) and (m.weight_a == m.weight_b).all()


def test_k2b_the_exclusion_is_symmetric_in_the_directed_edges():
    spans = _sp([("S03", "A", "2000-01-01", None), ("S05", "A", "2000-01-01", None)])
    ed = _edges_k(spans, k=13)
    pairs = set(zip(ed.src, ed.dst))
    assert ("S03", "S05") not in pairs and ("S05", "S03") not in pairs


def test_k2b_a_sector_change_mid_history_excludes_only_while_the_spans_overlap():
    t = pd.Timestamp("2023-06-01")
    spans = _sp([("S00", "A", "2000-01-01", None), ("S01", "A", "2000-01-01", "2023-06-01"), ("S01", "B", "2023-06-01", None)])
    ed = _edges_k(spans, k=13)
    pre = ed[(ed.src == "S00") & (ed.dst == "S01") & (ed.valid_from < t)]
    post = ed[(ed.src == "S00") & (ed.dst == "S01") & (ed.valid_from >= t)]
    assert pre.empty and not post.empty


def test_k2b_empty_spans_and_spans_for_other_companies_change_nothing():
    base = _edges_k(None)
    pd.testing.assert_frame_equal(_edges_k(_sp([])), base)
    pd.testing.assert_frame_equal(_edges_k(_sp([("ZZZ", "A", "2000-01-01", None), ("YYY", "A", "2000-01-01", None)])), base)


def test_k2b_the_same_spans_twice_give_identical_edges_and_counts():
    spans = _sp([(f"S{i:02d}", "A", "2000-01-01", None) for i in range(5)])
    e1, e2 = {}, {}
    pd.testing.assert_frame_equal(_edges_k(spans, excluded=e1), _edges_k(spans, excluded=e2))
    assert e1 == e2 and e1


def test_k2b_a_company_that_is_everyones_sector_leaves_no_edges_and_does_not_crash():
    spans = _sp([(f"S{i:02d}", "A", "2000-01-01", None) for i in range(14)])
    ex = {}
    ed = _edges_k(spans, excluded=ex)
    assert ed.empty and ex and all(v == 14 * 13 for v in ex.values())


def test_k2b_the_excluded_count_is_zero_without_spans_and_the_dict_stays_untouched_when_not_given():
    ex = {}
    _edges_k(None, excluded=ex)
    assert ex and all(v == 0 for v in ex.values())
    _edges_k(_sp([("S00", "A", "2000-01-01", None)]))                           # excluded=None must not raise


def test_k2b_a_tz_aware_span_start_does_not_crash_or_is_refused_clearly():
    sp = _sp([("S00", "A", "2000-01-01", None), ("S01", "A", "2000-01-01", None)])
    sp["start"] = pd.to_datetime(sp["start"]).dt.tz_localize("Asia/Kolkata")
    try:
        _edges_k(sp)
    except (TypeError, ValueError):
        pass                                                                   # a clear refusal is fine; silent wrong output is not


# ---- K2-edge-type follow-up ----------------------------------------------------------------------------------------------------------------
BAD_NAMES = ["", ".", "..", "a/b", "a\\b", "../x", "..\\x", "a..b", "a b", "a\tb", "a\nb", "v1\n", "C:x", "/abs", "é", "ａｂ", "-x", "x;rm", "x|y", None, 5, b"x", ["a"]]


@pytest.mark.parametrize("bad", BAD_NAMES, ids=lambda b: repr(b)[:12])
def test_a_bad_edge_type_or_version_of_any_shape_is_refused_and_creates_nothing(tmp_path, bad):
    for et, ver in ((bad, "v1"), ("corr_knn", bad)):
        with pytest.raises(ValueError):
            E.write_edges(E._empty(), et, tmp_path / "kg", ver)
    assert not (tmp_path / "kg").exists()


@pytest.mark.parametrize("et", ["same_sector", "corr_knn", "same_promoter_group", "x.y", "A-1"])
def test_every_edge_type_the_code_uses_is_accepted_and_lands_in_the_edges_folder(tmp_path, et):
    p = E.write_edges(E._empty(), et, tmp_path / "kg", "v1")
    assert p.parent == tmp_path / "kg" / "edges" and p.name == f"{et}__v1.parquet"


def test_an_existing_version_is_still_never_overwritten_after_the_validation_change(tmp_path):
    E.write_edges(E._empty(), "corr_knn", tmp_path, "v1")
    with pytest.raises(FileExistsError):
        E.write_edges(E._empty(), "corr_knn", tmp_path, "v1")
    E.write_edges(E._empty(), "same_sector", tmp_path, "v1")                       # another type with the same version is a different file
