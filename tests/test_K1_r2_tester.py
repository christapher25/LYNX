"""K1 round 2 TESTER: the ordinary-share filter's edges, on synthetic windows only."""
import pandas as pd
import pytest

from data.entity_resolution import SymbolMaster
from kg import entities as ent, promoter as pr
from scripts import kg_build_tables as cli

D = pd.Timestamp
LAST = D("2026-03-02").date()
FIRST = D("2020-01-01").date()
EQ = "INE000A01010"


@pytest.mark.parametrize("isin", ["INE010107012", "INE000A10101", "INE000A10010", "ine000a01010", EQ + "\n", EQ[:-1], EQ + "0", "XNE000A01010"])
def test_only_type_01_in_positions_8_and_9_of_a_whole_12_character_isin_is_ordinary(isin):
    assert not ent.is_ordinary(isin)


@pytest.mark.parametrize("isin", [EQ, "INE0A1B01019"])
def test_alphanumeric_issuer_codes_are_ordinary(isin):
    assert ent.is_ordinary(isin)


def test_the_left_out_count_is_as_of_the_replay_day_and_a_repeated_window_counts_once():
    bond = ("INE000A07010", "A", FIRST, LAST)
    later = ("INE000A04010", "A", D("2025-01-01").date(), LAST)
    left = {}
    t = ent.build_entities([(EQ, "A", FIRST, LAST), bond, bond, later], as_of_day=D("2022-01-01").date(), left_out=left)
    assert left == {"INE type 07": 1} and len(t) == 1 and pd.isna(t.iloc[0].valid_to)


def test_a_real_symbol_master_with_missing_and_bad_isins_gives_no_entity_for_them():
    frame = pd.DataFrame([("A", EQ, D("2020-01-01"), D("2026-03-02")), ("NOISIN", None, D("2020-01-01"), D("2026-03-02")),
                          ("STUB", "INE", D("2020-01-01"), D("2026-03-02"))], columns=["SYMBOL", "ISIN", "FIRST_DATE", "LAST_DATE"])
    t = ent.build_entities(ent.windows_of(SymbolMaster.from_frame(frame)))
    assert list(t.symbol) == ["A"]
    assert ent.entity_at(t, "NOISIN", "2022-01-01") is None and ent.entity_at(t, "STUB", "2022-01-01") is None


class Master:
    def __init__(self, rows):
        self._by_isin = {}
        for isin, sym in rows:
            self._by_isin.setdefault(isin, []).append((sym, FIRST, LAST))


def test_the_job_still_refuses_two_ordinary_isins_and_writes_nothing(tmp_path):
    out = tmp_path / "kg"
    master = Master([(EQ, "A"), ("INE000B01011", "A"), ("INE000A07010", "A")])
    assert cli.main(["--out-dir", str(out), "--version", "v1"], master=master) == 3
    assert not out.exists()


def test_a_limit_above_the_number_of_ordinary_isins_keeps_them_all(tmp_path):
    out = tmp_path / "kg"
    assert cli.main(["--out-dir", str(out), "--version", "v1", "--limit", "99"], master=Master([(EQ, "A"), ("IN9000A01010", "A")])) == 0
    assert list(pd.read_parquet(out / "entities" / "entities__v1.parquet").symbol) == ["A"]


@pytest.mark.xfail(strict=True, reason="K1 r2 TESTER F1: a verified promoter row may name a bond or IN9 ISIN, which has no entity")
def test_a_promoter_row_with_an_isin_that_can_have_no_entity_makes_no_edge(tmp_path):
    cols = ["group", "symbol", "isin", "valid_from", "valid_to", "source_url", "evidence_quote", "filled_by", "verified", "verified_by", "verified_on"]
    row = lambda sym, isin: ["G", sym, isin, "2020-01-01", "", "https://x", "q", "a", "true", "b", "2021-01-01"]
    path = tmp_path / "p.csv"
    pd.DataFrame([row("A", EQ), row("B", "INE000B07011")], columns=cols).to_csv(path, index=False)
    edges, _ = pr.load_promoter_groups(path)
    assert len(edges) == 0


def test_a_limit_of_one_keeps_exactly_one_ordinary_isin(tmp_path):
    out = tmp_path / "kg"
    assert cli.main(["--out-dir", str(out), "--version", "v1", "--limit", "1"], master=Master([(EQ, "A"), ("INE000B01011", "B")])) == 0
    assert list(pd.read_parquet(out / "entities" / "entities__v1.parquet").symbol) == ["A"]
