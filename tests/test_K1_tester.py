"""K1 TESTER: edge cases for the KG entity table, the promoter loader and the build job. Synthetic only, tmp_path only; nothing reads or writes data/.
Strict xfail = open defect."""
from __future__ import annotations

import itertools
import random
from datetime import date, timedelta

import pandas as pd
import pytest

import tests.test_kg_tables as K
from kg import edges as ke, entities as ent, promoter as pr
from tests.test_kg_tables import D, load, row

DEFECT = lambda why: pytest.mark.xfail(strict=True, reason=why)   # flips to a failure when DEV fixes it: then remove the mark


# ---- entities ---------------------------------------------------------------------------------------------------------------------------
def _naive_overlaps(spans):
    """spans: (isin, symbol, first, last) with last inclusive. True if one symbol has two ISINs, or one ISIN two symbols, on a shared day."""
    for (i1, s1, f1, l1), (i2, s2, f2, l2) in itertools.combinations(spans, 2):
        if not (f1 <= l2 and f2 <= l1):
            continue
        if (s1 == s2 and i1 != i2) or (i1 == i2 and s1 != s2):
            return True
    return False


def test_the_overlap_check_agrees_with_a_brute_force_on_random_span_sets():
    rnd = random.Random(7)
    base = date(2020, 1, 1)
    for _ in range(400):
        spans = []
        for _ in range(rnd.randint(2, 6)):
            f = base + timedelta(days=rnd.randint(0, 40))
            spans.append((f"INE{rnd.randint(1, 3):03d}A01010", rnd.choice(["AA", "BB", "CC"]), f, f + timedelta(days=rnd.randint(0, 25))))
        spans = sorted(set(spans))
        try:
            ent.build_entities(spans)
            got = False
        except ent.EntityOverlapError:
            got = True
        assert got == _naive_overlaps(spans), spans


def test_a_symbol_that_ends_and_another_isin_starts_the_next_day_is_not_an_overlap_but_the_same_day_is():
    ent.build_entities([("INE000A01010", "X", D(2020, 1, 1), D(2020, 1, 10)), ("INE000B01011", "X", D(2020, 1, 11), D(2020, 3, 1))])
    with pytest.raises(ent.EntityOverlapError):
        ent.build_entities([("INE000A01010", "X", D(2020, 1, 1), D(2020, 1, 10)), ("INE000B01011", "X", D(2020, 1, 10), D(2020, 3, 1))])


def test_the_exact_boundaries_of_a_delisted_span():
    t = ent.build_entities([("INE000A01010", "GONE", D(2020, 1, 1), D(2020, 6, 30)), ("INE000B01011", "LIVE", D(2020, 1, 1), D(2021, 1, 4))])
    assert ent.entity_at(t, "GONE", D(2019, 12, 31)) is None
    assert ent.entity_at(t, "GONE", D(2020, 1, 1)) == "NSE:INE000A01010"
    assert ent.entity_at(t, "GONE", D(2020, 6, 30)) == "NSE:INE000A01010"
    assert ent.entity_at(t, "GONE", D(2020, 7, 1)) is None                     # valid_to exclusive: the day after the last session
    assert ent.entity_at(t, "LIVE", D(2030, 1, 1)) == "NSE:INE000B01011"       # open while trading at the master's latest session
    assert ent.symbol_at(t, "NSE:INE000A01010", D(2020, 7, 1)) is None


def test_an_as_of_before_everything_gives_an_empty_table_with_the_columns():
    t = ent.build_entities([("INE000A01010", "A", D(2020, 1, 1), D(2021, 1, 1))], as_of_day=D(2019, 1, 1))
    assert list(t.columns) == ent.ENTITY_COLUMNS and len(t) == 0
    assert ent.entity_at(t, "A", D(2020, 6, 1)) is None


def test_a_window_that_ends_before_it_starts_is_refused():
    with pytest.raises(ValueError):
        ent.build_entities([("INE000A01010", "A", D(2020, 2, 1), D(2020, 1, 1))])


@DEFECT("TESTER F1: the same (ISIN, symbol, first, last) window listed twice gives two identical entity rows; nothing refuses or collapses them, so every "
        "join on the table doubles that company. The master should not produce it, but a second master file or a bad merge would. Fix: drop exact duplicates "
        "(or refuse them)")
def test_an_exactly_duplicated_window_does_not_give_two_rows():
    w = ("INE000A01010", "A", D(2020, 1, 1), D(2021, 1, 1))
    t = ent.build_entities([w, w, ("INE000B01011", "B", D(2020, 1, 1), D(2021, 1, 1))])
    assert len(t) == 2


def test_names_are_taken_only_from_the_map_and_an_unmapped_isin_stays_none():
    t = ent.build_entities([("INE000A01010", "A", D(2020, 1, 1), D(2021, 1, 1)), ("INE000B01011", "B", D(2020, 1, 1), D(2021, 1, 1))], names={"INE000A01010": "Alpha Ltd"})
    nm = t.set_index("symbol").name
    assert nm["A"] == "Alpha Ltd" and pd.isna(nm["B"])


@pytest.mark.parametrize("version", ["", "..", "a/b", "../x", "a\\b", "x y"])
def test_a_bad_entities_version_is_refused_before_anything_is_created(tmp_path, version):
    t = ent.build_entities([("INE000A01010", "A", D(2020, 1, 1), D(2021, 1, 1))])
    with pytest.raises(ValueError):
        ent.write_entities(t, tmp_path / "kg", version)
    assert not (tmp_path / "kg").exists()


def test_entities_survive_a_parquet_round_trip_and_as_of_agrees(tmp_path):
    t = ent.build_entities(K.WINDOWS)
    back = pd.read_parquet(ent.write_entities(t, tmp_path, "v1"))
    for day in (D(2018, 6, 1), D(2020, 6, 30), D(2020, 7, 1), D(2022, 6, 1), D(2026, 3, 2)):
        pd.testing.assert_frame_equal(ke.as_of(t, day).reset_index(drop=True), ke.as_of(back, day).reset_index(drop=True), check_dtype=False)


def test_truncation_replay_equals_the_full_table_on_every_date_up_to_t():
    full = ent.build_entities(K.WINDOWS)
    for t in (D(2019, 6, 1), D(2020, 6, 30), D(2020, 7, 2), D(2021, 6, 1), D(2022, 5, 31)):
        cut = ent.build_entities(K.WINDOWS, as_of_day=t)
        for day in (t - timedelta(days=k) for k in (0, 1, 30, 400)):
            for sym in ("OLDA", "NEWA", "SAME", "DELIST"):
                assert ent.entity_at(cut, sym, day) == ent.entity_at(full, sym, day), (t, day, sym)


# ---- promoter loader ----------------------------------------------------------------------------------------------------------------------
@DEFECT("TESTER F2: dates are parsed with pd.Timestamp, which accepts any format and reads 03/04/2026 as 4 March (month first) where an Indian spreadsheet writes "
        "3 April; the guide warns that a spreadsheet can mangle dates (rule 5). A verified_on, valid_from or valid_to that is not strict YYYY-MM-DD should be "
        "skipped with a reason, not guessed. Fix: parse with format='%Y-%m-%d' only")
@pytest.mark.parametrize("bad", ["03/04/2026", "04.03.2026", "01-02-2026"])
def test_a_non_iso_date_is_skipped_not_guessed(tmp_path, bad):
    e, rep = load(tmp_path, [row(symbol="AAA", verified_on=bad), row(symbol="BBB", isin="INE222B01012", verified_on=bad)])
    assert len(e) == 0 and rep["used_rows"] == 0


def test_an_unparsable_date_is_skipped_with_a_reason(tmp_path):
    e, rep = load(tmp_path, [row(symbol="AAA", verified_on="not-a-date"), row(symbol="BBB", isin="INE222B01012", valid_from="2020-13-45")])
    assert len(e) == 0 and {r[3] for r in rep["skipped"]} >= {"verified without a valid verified_on date", "unparsable valid_from or valid_to"}


@DEFECT("TESTER F5: a verified_on or valid_from with a timezone (2026-12-20T10:00:00+05:30) is parsed as tz-aware and the later comparison with naive dates raises "
        "TypeError, so one odd cell stops the whole load instead of skipping that row with a reason. Fix: strict YYYY-MM-DD parsing (same fix as F2)")
def test_a_timestamp_with_a_timezone_does_not_crash_the_loader(tmp_path):
    try:
        e, rep = load(tmp_path, [row(symbol="AAA", verified_on="2026-12-20T10:00:00+05:30"), row(symbol="BBB", isin="INE222B01012", verified_on="2026-12-20")])
    except TypeError:
        pytest.fail("a tz-aware date crashes the loader instead of being skipped")
    assert rep["rows"] == 2


@DEFECT("TESTER F3: two rows of one group with the SAME ISIN and different symbols (a ticker rename entered twice, an easy data-entry slip) make an edge from the "
        "company to itself under two names. Fix: skip a pair whose ISINs are equal")
def test_two_rows_with_the_same_isin_do_not_make_an_edge(tmp_path):
    e, _ = load(tmp_path, [row(symbol="OLDA", isin="INE111A01011"), row(symbol="NEWA", isin="INE111A01011")])
    assert len(e) == 0


def test_a_single_verified_row_makes_no_edge_and_a_row_verified_by_the_filler_in_any_case_is_skipped(tmp_path):
    e, rep = load(tmp_path, [row(symbol="AAA"), row(symbol="BBB", isin="INE222B01012", filled_by="ab", verified_by=" AB ")])
    assert len(e) == 0 and rep["used_rows"] == 1
    e, rep = load(tmp_path, [row(symbol="AAA"), row(symbol="BBB", isin="INE222B01012", verified_by="agent")])
    assert len(e) == 0 and rep["used_rows"] == 1


@pytest.mark.parametrize("change", [dict(source_url=""), dict(evidence_quote="  "), dict(isin="INE12"), dict(isin="in111a01011"), dict(symbol=" ")])
def test_a_row_missing_its_source_or_with_a_malformed_isin_makes_no_edge(tmp_path, change):
    bad = row(**{**dict(symbol="BBB", isin="INE222B01012"), **change})
    e, rep = load(tmp_path, [row(symbol="AAA"), bad])
    assert len(e) == 0 and rep["skipped"]


def test_a_membership_that_ends_before_the_other_starts_makes_no_edge_and_one_that_touches_makes_none_either(tmp_path):
    e, _ = load(tmp_path, [row(symbol="AAA", valid_from="2019-01-01", valid_to="2020-01-01"), row(symbol="BBB", isin="INE222B01012", valid_from="2020-01-01")])
    assert len(e) == 0                                                          # valid_to is exclusive: A left the day B joined
    e, _ = load(tmp_path, [row(symbol="AAA", valid_from="2019-01-01", valid_to="2020-01-02"), row(symbol="BBB", isin="INE222B01012", valid_from="2020-01-01")])
    assert len(e) == 1 and pd.Timestamp(e.valid_from.iloc[0]) == pd.Timestamp("2020-01-01") and pd.Timestamp(e.valid_to.iloc[0]) == pd.Timestamp("2020-01-02")


def test_a_stated_start_before_the_verification_is_used_as_stated_info(tmp_path):
    """INFO pin of DEV's reading of O-2: only an EMPTY valid_from waits for verified_on; a start taken from a dated public document is used as stated."""
    e, _ = load(tmp_path, [row(symbol="AAA", valid_from="2019-04-01", verified_on="2026-12-20"), row(symbol="BBB", isin="INE222B01012", valid_from="2019-04-01", verified_on="2026-12-20")])
    assert pd.Timestamp(e.valid_from.iloc[0]) == pd.Timestamp("2019-04-01")


def test_the_same_verified_row_twice_gives_one_edge(tmp_path):
    e, _ = load(tmp_path, [row(symbol="AAA"), row(symbol="AAA"), row(symbol="BBB", isin="INE222B01012")])
    assert len(e) == 1


def test_a_company_that_left_and_rejoined_gives_two_separate_edges(tmp_path):
    e, _ = load(tmp_path, [row(symbol="AAA", valid_from="2015-01-01", valid_to="2017-01-01"), row(symbol="AAA", valid_from="2019-01-01"),
                           row(symbol="BBB", isin="INE222B01012", valid_from="2014-01-01")])
    assert len(e) == 2 and e.valid_to.notna().sum() == 1


def test_the_promoter_edge_file_round_trips_through_k2s_writer_and_as_of(tmp_path):
    e, _ = load(tmp_path, K.PAIR)
    back = pd.read_parquet(ke.write_edges(e, "same_promoter_group", tmp_path, "v1"))
    assert list(back.columns) == pr.PROMOTER_EDGE_COLUMNS and len(ke.as_of(back, date(2027, 1, 1))) == 1 and len(ke.as_of(back, date(2026, 12, 19))) == 0


# ---- the job -------------------------------------------------------------------------------------------------------------------------------
@DEFECT("TESTER F4: the job writes the entities file and THEN the edges file; if the edges file of that version already exists (or its write fails) the entities file "
        "of the new version is already on disk, a half-written version. Fix: check both target paths before writing either (or write to a temp folder and move)")
def test_a_job_that_cannot_write_its_second_file_leaves_no_first_file(tmp_path):
    out = tmp_path / "kg"
    (out / "edges").mkdir(parents=True)
    (out / "edges" / "same_promoter_group__v1.parquet").write_bytes(b"x")
    try:
        K.run(tmp_path)
    except FileExistsError:
        pass
    assert not (out / "entities" / "entities__v1.parquet").exists()


def test_a_bad_as_of_or_names_file_does_not_write_anything(tmp_path):
    for extra in (["--as-of", "not-a-date"], ["--names", str(tmp_path / "missing.csv")]):
        try:
            K.run(tmp_path, *extra)
        except Exception:
            pass
        assert not (tmp_path / "kg").exists(), extra


def test_the_job_names_option_fills_names_and_a_missing_one_stays_empty(tmp_path):
    names = tmp_path / "names.csv"
    names.write_text("isin,name\nINE000A01010,Alpha Limited\n", encoding="utf-8")
    assert K.run(tmp_path, "--names", str(names)) == 0
    t = pd.read_parquet(tmp_path / "kg" / "entities" / "entities__v1.parquet")
    assert set(t[t.entity_id == "NSE:INE000A01010"].name) == {"Alpha Limited"} and t[t.entity_id == "NSE:INE000B01011"].name.isna().all()
