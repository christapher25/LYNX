"""K1: entities and the promoter-group loader on synthetic inputs. No data/, no network."""
from __future__ import annotations

import csv
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

import config
from kg import edges as ke, entities as ent, promoter as pr
from scripts import kg_build_tables as cli

D = date
LATEST = D(2026, 3, 2)
WINDOWS = [
    ("INE000A01010", "OLDA", D(2018, 1, 1), D(2020, 6, 30)),      # renamed: one ISIN, two symbols
    ("INE000A01010", "NEWA", D(2020, 7, 2), LATEST),
    ("INE000B01011", "SAME", D(2018, 1, 1), D(2019, 12, 31)),     # the ticker moved to another ISIN: one symbol, two ISINs, not overlapping
    ("INE000C01012", "SAME", D(2021, 1, 4), LATEST),
    ("INE000D01013", "DELIST", D(2018, 1, 1), D(2022, 5, 31)),
]


def table(windows=WINDOWS, **kw):
    return ent.build_entities(windows, **kw)


def test_a_rename_keeps_one_entity_id_and_symbols_resolve_on_their_own_dates():
    t = table()
    assert set(t[t.symbol.isin(["OLDA", "NEWA"])].entity_id) == {"NSE:INE000A01010"}
    assert ent.entity_at(t, "OLDA", "2019-01-01") == "NSE:INE000A01010"
    assert ent.entity_at(t, "NEWA", "2019-01-01") is None              # the new ticker did not exist yet
    assert ent.symbol_at(t, "NSE:INE000A01010", "2019-01-01") == "OLDA"
    assert ent.symbol_at(t, "NSE:INE000A01010", "2021-01-01") == "NEWA"
    assert (t.source == "isin_bridge").all()


def test_an_isin_change_for_one_symbol_gives_two_entities():
    t = table()
    assert ent.entity_at(t, "SAME", "2019-06-01") == "NSE:INE000B01011"
    assert ent.entity_at(t, "SAME", "2022-06-01") == "NSE:INE000C01012"
    assert t[t.symbol == "SAME"].entity_id.nunique() == 2


def test_outside_every_span_is_none_never_the_nearest_span():
    t = table()
    assert ent.entity_at(t, "SAME", "2020-06-01") is None              # between the two ISINs
    assert ent.entity_at(t, "OLDA", "2021-01-01") is None              # after OLDA ended
    assert ent.entity_at(t, "NEWA", "2020-07-01") is None              # the day before it starts
    assert ent.entity_at(t, "NOSUCH", "2020-07-01") is None
    assert ent.symbol_at(t, "NSE:INE000A01010", "2017-12-31") is None


def test_valid_to_is_exclusive_and_the_symbol_still_trading_is_open():
    t = table()
    d = t[t.symbol == "DELIST"].iloc[0]
    assert d.valid_to == pd.Timestamp("2022-06-01")
    assert ent.entity_at(t, "DELIST", "2022-05-31") == "NSE:INE000D01013"
    assert ent.entity_at(t, "DELIST", "2022-06-01") is None
    assert t[t.symbol == "NEWA"].iloc[0].valid_to is pd.NaT or pd.isna(t[t.symbol == "NEWA"].iloc[0].valid_to)
    assert ent.entity_at(t, "NEWA", "2026-03-02") == "NSE:INE000A01010"


def test_overlapping_spans_fail_loudly_and_are_listed():
    two_isins = WINDOWS + [("INE000E01014", "SAME", D(2019, 6, 1), D(2019, 12, 1))]
    with pytest.raises(ent.EntityOverlapError) as e:
        table(two_isins)
    assert any("SAME" in o and "2019-06-01" in o for o in e.value.overlaps)
    two_symbols = WINDOWS + [("INE000A01010", "OTHER", D(2019, 1, 1), D(2019, 2, 1))]
    with pytest.raises(ent.EntityOverlapError) as e:
        table(two_symbols)
    assert any("INE000A01010" in o for o in e.value.overlaps)
    table(WINDOWS + [("INE000F01015", "OLDA", D(2021, 1, 4), LATEST)])                   # the same ticker reused after it ended is fine


def test_names_come_only_from_the_map_and_missing_stays_none():
    t = table(names={"INE000A01010": "Alpha Industries Limited"})
    assert set(t[t.entity_id == "NSE:INE000A01010"].name) == {"Alpha Industries Limited"}
    assert t[t.entity_id == "NSE:INE000D01013"].name.isna().all()


def test_entity_files_are_versioned_atomic_and_never_overwritten(tmp_path):
    t = table()
    p = ent.write_entities(t, tmp_path, "v1")
    assert p == tmp_path / "entities" / "entities__v1.parquet" and not list((tmp_path / "entities").glob("*.tmp"))
    before = p.read_bytes()
    with pytest.raises(FileExistsError):
        ent.write_entities(t, tmp_path, "v1")
    assert p.read_bytes() == before
    for bad in ("../x", "a/b", "", ".."):
        with pytest.raises(ValueError):
            ent.write_entities(t, tmp_path, bad)
    pd.testing.assert_frame_equal(pd.read_parquet(p), t)


# --------------------------------------------------------------------------------------------------------------- promoter
COLS = ["group", "symbol", "isin", "valid_from", "valid_to", "source_url", "source_date", "evidence_quote", "filled_by", "filled_on",
        "verified", "verified_by", "verified_on", "notes"]


def row(group="TATA", symbol="AAA", isin="INE111A01011", valid_from="", valid_to="", verified="true", filled_by="AB", verified_by="CD", verified_on="2026-12-20", **kw):
    r = {"group": group, "symbol": symbol, "isin": isin, "valid_from": valid_from, "valid_to": valid_to, "source_url": "https://example.org/x", "source_date": "2020-01-01",
         "evidence_quote": "Promoter Group: Tata Sons", "filled_by": filled_by, "filled_on": "2026-12-18", "verified": verified, "verified_by": verified_by,
         "verified_on": verified_on, "notes": ""}
    r.update(kw)
    return r


def csv_of(tmp_path, rows, name="groups.csv"):
    with open(tmp_path / name, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS)
        w.writeheader()
        w.writerows(rows)
    return tmp_path / name


def load(tmp_path, rows):
    return pr.load_promoter_groups(csv_of(tmp_path, rows), built_at="2026-12-20T00:00:00+00:00", code_commit="abc")


PAIR = [row(symbol="AAA", isin="INE111A01011"), row(symbol="BBB", isin="INE222B01012")]


def test_a_verified_pair_gives_one_undirected_edge_with_both_isins_and_the_source(tmp_path):
    e, rep = load(tmp_path, PAIR)
    assert len(e) == 1 and rep["edges"] == 1 and rep["used_rows"] == 2
    r = e.iloc[0]
    assert (r.src, r.dst, r.src_isin, r.dst_isin, r.edge_type) == ("AAA", "BBB", "INE111A01011", "INE222B01012", "same_promoter_group")
    assert "https://example.org/x" in r.source and "Tata Sons" in r.source and r.code_commit == "abc"
    flipped, _ = load(tmp_path, [PAIR[1], PAIR[0]])
    pd.testing.assert_frame_equal(e, flipped)                                           # src < dst whatever the row order


def test_a_group_of_three_gives_three_edges_and_spans_that_do_not_overlap_give_none(tmp_path):
    e, _ = load(tmp_path, PAIR + [row(symbol="CCC", isin="INE333C01013")])
    assert sorted(zip(e.src, e.dst)) == [("AAA", "BBB"), ("AAA", "CCC"), ("BBB", "CCC")]
    e, _ = load(tmp_path, [row(symbol="AAA", valid_from="2015-01-01", valid_to="2018-01-01"), row(symbol="BBB", isin="INE222B01012", valid_from="2019-01-01")])
    assert e.empty
    e, _ = load(tmp_path, [row(symbol="AAA", valid_from="2015-01-01", valid_to="2020-01-01"), row(symbol="BBB", isin="INE222B01012", valid_from="2019-01-01")])
    assert len(e) == 1 and e.iloc[0].valid_from == pd.Timestamp("2019-01-01") and e.iloc[0].valid_to == pd.Timestamp("2020-01-01")


def test_an_unverified_row_changes_no_edge(tmp_path):
    base, _ = load(tmp_path, PAIR)
    extra = row(symbol="CCC", isin="INE333C01013", verified="false", verified_by="", verified_on="")
    e, rep = load(tmp_path, PAIR + [extra])
    pd.testing.assert_frame_equal(base, e)
    assert any(s[2] == "CCC" and s[3] == "not verified" for s in rep["skipped"])
    only_unverified, rep = load(tmp_path, [dict(r, verified="false") for r in PAIR])
    assert only_unverified.empty and rep["edges"] == 0


@pytest.mark.parametrize("change, why", [
    ({"verified_by": "AB"}, "filler"), ({"verified_by": "ab"}, "filler"), ({"verified_by": "AGENT"}, "agent"), ({"verified_by": ""}, "empty"),
    ({"verified_on": ""}, "valid verified_on"), ({"verified_on": "not a date"}, "valid verified_on"), ({"isin": "XX123"}, "ISIN"),
    ({"source_url": ""}, "source"), ({"evidence_quote": ""}, "source"), ({"valid_from": "2020-01-01", "valid_to": "2019-01-01"}, "after the start"),
    ({"valid_from": "yesterday"}, "unparsable"), ({"group": "EXAMPLE_GROUP"}, "example")])
def test_a_row_that_is_not_properly_verified_or_formed_is_listed_and_skipped(tmp_path, change, why):
    e, rep = load(tmp_path, [dict(PAIR[0], **change), PAIR[1]])
    assert e.empty and any(why in s[3] for s in rep["skipped"])


def test_an_unknown_start_is_used_only_from_its_verification_date(tmp_path):
    e, _ = load(tmp_path, [row(symbol="AAA", verified_on="2026-12-20"), row(symbol="BBB", isin="INE222B01012", verified_on="2026-12-10")])
    assert e.iloc[0].valid_from == pd.Timestamp("2026-12-20")                           # the later of the two verifications, never earlier
    assert ke.as_of(e, "2026-12-19").empty and len(ke.as_of(e, "2026-12-20")) == 1
    stated, _ = load(tmp_path, [row(symbol="AAA", valid_from="2019-04-01"), row(symbol="BBB", isin="INE222B01012", valid_from="2020-01-01")])
    assert stated.iloc[0].valid_from == pd.Timestamp("2020-01-01")                      # a stated start is used as stated


def test_validity_is_closed_at_valid_from_and_open_at_valid_to_at_both_ends(tmp_path):
    e, _ = load(tmp_path, [row(symbol="AAA", valid_from="2020-01-10", valid_to="2020-03-10"), row(symbol="BBB", isin="INE222B01012", valid_from="2020-01-10")])
    assert ke.as_of(e, "2020-01-09").empty and len(ke.as_of(e, "2020-01-10")) == 1
    assert len(ke.as_of(e, "2020-03-09")) == 1 and ke.as_of(e, "2020-03-10").empty


def test_the_committed_template_has_no_real_rows_and_gives_zero_edges():
    e, rep = pr.load_promoter_groups(cli.PROMOTER_FILE)
    assert e.empty and rep["edges"] == 0 and rep["used_rows"] == 0 and all(s[3] == "example row" for s in rep["skipped"])
    assert list(e.columns) == pr.PROMOTER_EDGE_COLUMNS


# --------------------------------------------------------------------------------------------------------------- the job
class FakeMaster:
    def __init__(self, windows):
        self._by_isin = {}
        for isin, sym, first, last in windows:
            self._by_isin.setdefault(isin, []).append((sym, first, last))


def run(tmp_path, *extra, master=None, groups=None):
    return cli.main(["--out-dir", str(tmp_path / "kg"), "--version", "v1", *extra], master=master or FakeMaster(WINDOWS),
                    promoter_file=groups or csv_of(tmp_path, [row(group="EXAMPLE_GROUP")]))


def test_the_job_writes_both_tables_and_says_zero_edges(tmp_path):
    from loguru import logger
    msgs = []
    sink = logger.add(msgs.append, level="INFO")
    try:
        assert run(tmp_path) == 0
    finally:
        logger.remove(sink)
    t = pd.read_parquet(tmp_path / "kg" / "entities" / "entities__v1.parquet")
    assert t.entity_id.nunique() == 4 and len(t) == 5
    assert pd.read_parquet(tmp_path / "kg" / "edges" / "same_promoter_group__v1.parquet").empty
    assert any("0 edges" in m for m in msgs) and any("with more than one symbol" in m for m in msgs)


def test_the_job_limit_as_of_and_overlap_failure(tmp_path):
    assert run(tmp_path, "--limit", "2") == 0
    assert pd.read_parquet(tmp_path / "kg" / "entities" / "entities__v1.parquet").entity_id.nunique() == 2
    assert cli.main(["--out-dir", str(tmp_path / "k2"), "--version", "v1", "--as-of", "2019-06-30"], master=FakeMaster(WINDOWS),
                    promoter_file=csv_of(tmp_path, [])) == 0
    t = pd.read_parquet(tmp_path / "k2" / "entities" / "entities__v1.parquet")
    assert "NEWA" not in set(t.symbol) and t.valid_to.isna().sum() == 3
    bad = WINDOWS + [("INE000E01014", "SAME", D(2019, 6, 1), D(2019, 12, 1))]
    assert cli.main(["--out-dir", str(tmp_path / "k3"), "--version", "v1"], master=FakeMaster(bad), promoter_file=csv_of(tmp_path, [])) == 3
    assert not (tmp_path / "k3").exists()                                              # nothing written when the entities are refused
    assert run(tmp_path, "--limit", "0") == 2


def test_the_job_never_overwrites_a_version(tmp_path):
    assert run(tmp_path) == 0
    with pytest.raises(FileExistsError):
        run(tmp_path)


def test_the_new_code_never_prints_and_never_names_the_labeling_folder():
    root = Path(config.PROJECT_ROOT)
    for f in ("kg/entities.py", "kg/promoter.py", "scripts/kg_build_tables.py"):
        src = (root / f).read_text(encoding="utf-8")
        assert "print(" not in src and "LABELING_DIR" not in src, f


# --------------------------------------------------------------------------------------------------------------- TESTER round 1 (K1-test.md)
@pytest.mark.parametrize("cell", ["03/04/2026", "04.03.2026", "01-02-2026", "2026-12-20T10:00:00+05:30", "2026-12-20 10:00", "2026-13-01", "20261220"])
def test_only_a_strict_iso_date_is_read_and_anything_else_skips_the_row(tmp_path, cell):
    e, rep = load(tmp_path, [dict(PAIR[0], verified_on=cell), PAIR[1]])
    assert e.empty and any("verified_on" in s[3] for s in rep["skipped"])
    e, rep = load(tmp_path, [dict(PAIR[0], valid_from=cell), PAIR[1]])
    assert e.empty and any("unparsable" in s[3] for s in rep["skipped"])


def test_two_rows_with_the_same_isin_never_make_an_edge(tmp_path):
    e, _ = load(tmp_path, [row(symbol="AAA", isin="INE111A01011"), row(symbol="AAA2", isin="INE111A01011")])
    assert e.empty


def test_an_empty_filled_by_does_not_let_any_verifier_through(tmp_path):
    e, rep = load(tmp_path, [dict(PAIR[0], filled_by=""), PAIR[1]])
    assert e.empty and any("filled_by" in s[3] for s in rep["skipped"])


def test_a_window_listed_twice_is_one_span():
    t = table(WINDOWS + [WINDOWS[0]])
    assert len(t) == len(table())


def test_a_job_that_cannot_write_its_second_file_leaves_no_first_file(tmp_path):
    edges_dir = tmp_path / "kg" / "edges"
    edges_dir.mkdir(parents=True)
    (edges_dir / "same_promoter_group__v1.parquet").write_bytes(b"taken")
    with pytest.raises(FileExistsError):
        run(tmp_path)
    assert not (tmp_path / "kg" / "entities").exists()


def test_a_bad_as_of_or_names_file_ends_cleanly_and_writes_nothing(tmp_path):
    assert run(tmp_path, "--as-of", "not a date") == 2
    assert run(tmp_path, "--names", str(tmp_path / "missing.csv")) == 2
    assert not (tmp_path / "kg").exists()


# --------------------------------------------------------------------------------------------------------------- round 2: ordinary shares only
NOT_ORDINARY = [("INE000A07010", "NEWA", D(2019, 1, 1), LATEST),      # a bond under the share's symbol
                ("INE000A04010", "NEWA", D(2019, 1, 1), LATEST),      # a preference share
                ("IN9000A01010", "NEWA", D(2019, 1, 1), LATEST),      # an IN9 (partly paid / DVR) share
                ("INF000A01010", "FUND", D(2019, 1, 1), LATEST),      # a fund unit
                ("IN0020200010", "GOVT", D(2019, 1, 1), LATEST),      # government paper
                ("INE", "STUB", D(2019, 1, 1), LATEST)]               # a broken ISIN


def test_bonds_preference_and_in9_shares_under_a_symbol_leave_one_ordinary_entity():
    left = {}
    t = table(WINDOWS + NOT_ORDINARY, left_out=left)
    pd.testing.assert_frame_equal(t, table())
    assert set(t[t.symbol == "NEWA"].entity_id) == {"NSE:INE000A01010"}
    assert ent.entity_at(t, "NEWA", "2022-01-01") == "NSE:INE000A01010"
    for sym in ("FUND", "GOVT", "STUB"):
        assert ent.entity_at(t, sym, "2022-01-01") is None              # no ordinary-share ISIN: no entity, never a guess
    assert left == {"INE type 07": 1, "INE type 04": 1, "IN9": 1, "INF": 1, "IN0": 1, "malformed": 1}


def test_two_ordinary_isins_on_the_same_days_still_fail_with_the_filter_in_place():
    with pytest.raises(ent.EntityOverlapError):
        table(WINDOWS + NOT_ORDINARY + [("INE000Z01019", "NEWA", D(2021, 1, 4), LATEST)])


def test_a_table_of_left_out_securities_only_is_empty_not_an_error():
    t = table(NOT_ORDINARY)
    assert t.empty and list(t.columns) == ent.ENTITY_COLUMNS


def test_a_span_is_open_only_at_the_masters_latest_session_even_if_only_a_bond_traded_then():
    t = table([("INE000A01010", "A", D(2020, 1, 1), D(2021, 1, 1)), ("INE000B07011", "BOND", D(2020, 1, 1), D(2021, 6, 1))])
    assert t.iloc[0].valid_to == pd.Timestamp("2021-01-02")


def test_the_job_logs_what_it_left_out_and_the_limit_counts_ordinary_isins(tmp_path):
    from loguru import logger
    msgs = []
    sink = logger.add(msgs.append, level="INFO")
    try:
        assert run(tmp_path, "--limit", "2", master=FakeMaster(WINDOWS + NOT_ORDINARY)) == 0
    finally:
        logger.remove(sink)
    assert pd.read_parquet(tmp_path / "kg" / "entities" / "entities__v1.parquet").entity_id.nunique() == 2
    line, = [m for m in msgs if "left out" in m]
    assert "6 window(s)" in line and "IN9: 1" in line and "INE type 07: 1" in line
