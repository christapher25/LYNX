"""K2c: one edge schema, one promoter reader, the frozen sector map, ISINs through K1's entity table and the delisted cap."""
from __future__ import annotations

import hashlib
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from kg import edges as E
from kg import entities as K
from kg import promoter as P

ROOT = Path(__file__).resolve().parents[1]
SECTOR_MAP_SHA256 = "16fda8476b05ea1020148d35223f8b1c5da9c6a3c5e192c2319c6575bf961504"     # LF line endings, LEAD's seven moves of K2c


def _entities():
    # A and B trade to the latest session (2024-06-28); D's last session is 2024-03-28
    return K.build_entities([("INE000A01001", "A", "2023-01-02", "2024-06-28"), ("INE000B01002", "B", "2023-01-02", "2024-06-28"),
                             ("INE000D01004", "D", "2023-01-02", "2024-03-28")])


def _edge(src, dst, kind="same_sector", vf="2023-03-06", vt=pd.NaT):
    row = {c: None for c in E.EDGE_COLUMNS}
    row.update(src=src, dst=dst, edge_type=kind, valid_from=pd.Timestamp(vf), valid_to=vt)
    return pd.DataFrame([row], columns=E.EDGE_COLUMNS)


def test_all_three_edge_types_have_the_same_columns_including_the_isins():
    assert E.EDGE_COLUMNS[-2:] == ["src_isin", "dst_isin"] and len(set(E.EDGE_COLUMNS)) == len(E.EDGE_COLUMNS)
    assert P.PROMOTER_EDGE_COLUMNS == E.EDGE_COLUMNS                       # needs a one-line change in kg/promoter.py (outside the brief's paths: ask LEAD)


def test_isins_are_resolved_at_valid_from_and_an_unresolvable_one_is_blank_and_counted():
    out, unresolved = E.attach_isins(pd.concat([_edge("A", "B"), _edge("A", "ZZZ"), _edge("A", "D", vf="2024-04-01")]), _entities())
    assert list(out["src_isin"]) == ["INE000A01001"] * 3
    assert out["dst_isin"].iloc[0] == "INE000B01002" and pd.isna(out["dst_isin"].iloc[1]) and pd.isna(out["dst_isin"].iloc[2])      # never the nearest span
    assert unresolved == 2


def test_a_non_iso_date_is_refused_the_same_way_through_both_import_paths(tmp_path):
    head = "group,symbol,isin,verified,verified_on,verified_by,filled_by,source_url,evidence_quote,valid_from,valid_to\n"
    row = "G,{s},{i},true,2026-01-05,checker,filler,http://x,q,03/04/2025,\n"
    f = tmp_path / "p.csv"
    f.write_text(head + row.format(s="A", i="INE000A01001") + row.format(s="B", i="INE000B01002"), encoding="utf-8")
    edges, report = P.load_promoter_groups(f)
    assert len(edges) == 0 and len(report["skipped"]) == 2
    assert len(E.load_promoter_edges(f)) == 0


def test_the_sector_map_is_frozen():
    raw = (ROOT / "kg" / "sector_map.csv").read_bytes().replace(b"\r\n", b"\n")         # autocrlf must not change the hash
    assert hashlib.sha256(raw).hexdigest() == SECTOR_MAP_SHA256, "the sector map is frozen: a change needs LEAD's sign-off and a new edge version"


def test_an_empty_promoter_result_has_the_shared_columns_once(tmp_path):
    f = tmp_path / "p.csv"
    f.write_text("group,symbol,isin,verified,verified_on,verified_by,filled_by,source_url,evidence_quote,valid_from,valid_to\n", encoding="utf-8")
    edges, _ = P.load_promoter_groups(f)
    assert len(edges) == 0 and list(edges.columns) == E.EDGE_COLUMNS


# ---- the delisted cap: only what traded ON the day -------------------------------------------------------------
def _bars():
    """Close by session x symbol. S and N are identical through 2024-03-29 and have no bar from 2024-03-25; S resumes later, N never does."""
    days = pd.bdate_range("2024-03-01", "2024-05-31")
    close = pd.DataFrame(100.0, index=days, columns=["A", "B", "S", "N"])
    close.loc["2024-03-25":, ["S", "N"]] = float("nan")
    close.loc["2024-05-02":, "S"] = 100.0
    return close


def test_two_suspended_symbols_alike_through_the_day_get_the_same_answer_whatever_happens_later():
    close, day = _bars(), date(2024, 3, 29)
    e = pd.concat([_edge("A", "B"), _edge("A", "S"), _edge("A", "N"), _edge("N", "S")], ignore_index=True)
    live = E.as_of(e, day, traded=E.traded_on(close, day))
    assert list(zip(live.src, live.dst)) == [("A", "B")]                            # either endpoint without a bar drops the edge
    assert E.traded_on(close.loc[:pd.Timestamp(day)], day) == E.traded_on(close, day) == {"A", "B"}       # truncating after the day changes nothing
    assert len(E.as_of(e, date(2024, 5, 2), traded=E.traded_on(close, date(2024, 5, 2)))) == 2            # S is back, N is not


def test_without_traded_nothing_is_capped_and_a_day_without_bars_trades_nothing():
    e = _edge("A", "N")
    assert len(E.as_of(e, date(2024, 3, 29))) == 1
    assert E.traded_on(_bars(), date(2024, 3, 30)) == set() and len(E.as_of(e, date(2024, 3, 30), traded=set())) == 0


# ---- K1 follow-up: only ordinary shares have an entity ----------------------------------------------------------
@pytest.mark.parametrize("isin", ["INE000B07010", "IN9000B01012", "INE000B04017"])
def test_a_promoter_row_whose_isin_is_not_an_ordinary_share_is_skipped_and_counted(tmp_path, isin):
    head = "group,symbol,isin,verified,verified_on,verified_by,filled_by,source_url,evidence_quote,valid_from,valid_to\n"
    row = "G,{s},{i},true,2026-01-05,checker,filler,http://x,q,,\n"
    f = tmp_path / "p.csv"
    f.write_text(head + row.format(s="A", i="INE000A01001") + row.format(s="B", i=isin) + row.format(s="C", i="INE000C01003"), encoding="utf-8")
    edges, report = P.load_promoter_groups(f)
    assert [(s, d) for s, d in zip(edges.src, edges.dst)] == [("A", "C")] and report["used_rows"] == 2
    assert [(s[2], s[3]) for s in report["skipped"]] == [("B", "ISIN is not an ordinary share")]


# ---- the CLI ----------------------------------------------------------------------------------------------------
def test_the_cli_fills_the_isins_from_the_entity_table_and_reports_the_blank_cells(tmp_path, monkeypatch, capsys):
    import importlib.util
    import config
    import data.trading_calendar as cal
    spec = importlib.util.spec_from_file_location("kg_build_edges_k2c", ROOT / "scripts" / "kg_build_edges.py")
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    ann = tmp_path / "ann"
    ann.mkdir()
    at = pd.Timestamp("2023-03-06 10:00", tz="Asia/Kolkata")
    pd.DataFrame({"PUBLISHED_AT": [at, at, at], "TICKER": ["A", "B", "ZZZ"], "INDUSTRY": ["Banks"] * 3}).to_parquet(ann / "a.parquet", index=False)
    monkeypatch.setattr(config, "ANNOUNCEMENTS_DIR", ann)
    monkeypatch.setattr(config, "UNIVERSE_DIR", tmp_path / "none")
    monkeypatch.setattr(cal, "trading_sessions", lambda *a, **k: [d.date() for d in pd.bdate_range("2023-01-02", "2023-04-28")])
    monkeypatch.setattr(cli, "_commit", lambda: "test")
    table = tmp_path / "entities.parquet"
    _entities().to_parquet(table, index=False)
    out = tmp_path / "out"
    assert cli.main(["--types", "same_sector", "--out-dir", str(out), "--entities", str(table)]) == 0
    e = pd.read_parquet(next((out / "edges").glob("same_sector__*.parquet")))
    assert list(e.columns) == E.EDGE_COLUMNS and len(e) == 3
    assert set(e.src_isin) == {"INE000A01001", "INE000B01002"} and int(e.dst_isin.isna().sum()) == 2
    assert "2 ISIN cell(s) blank" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        cli.main(["--types", "same_sector", "--out-dir", str(out)])                  # no entity table: refused, never blank by default


# ---- follow-up: an index that could never match a day is refused, not read as "nothing traded" -----------------
@pytest.mark.parametrize("index", [
    pd.DatetimeIndex(["2024-03-28", "2024-03-29"]).tz_localize("Asia/Kolkata"),
    pd.DatetimeIndex(["2024-03-28 15:30", "2024-03-29 15:30"]),
    pd.DatetimeIndex(["2024-03-28", "2024-03-29 00:00:01"]),
])
def test_a_timezone_aware_or_clock_timed_close_index_is_refused(index):
    close = pd.DataFrame(100.0, index=index, columns=["A"])
    with pytest.raises(ValueError, match="plain dates"):
        E.traded_on(close, date(2024, 3, 29))


def test_plain_dates_of_either_kind_still_work_and_a_missing_day_is_empty():
    for index in (pd.DatetimeIndex(["2024-03-29"]), pd.Index([date(2024, 3, 29)])):
        close = pd.DataFrame(100.0, index=index, columns=["A"])
        assert E.traded_on(close, date(2024, 3, 29)) == {"A"} and E.traded_on(close, date(2024, 3, 30)) == set()
