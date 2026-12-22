"""K2c TESTER: nothing after the day may change what as_of(..., traded) answers, and both CLI paths fill the ISINs."""
from __future__ import annotations

import importlib.util
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from kg import edges as E
from kg import entities as K

ROOT = Path(__file__).resolve().parents[1]
SYMBOLS = ["A", "B", "C", "D"]


def _edges(pairs, vf="2024-01-01", vt=pd.NaT):
    rows = []
    for s, d in pairs:
        row = {c: None for c in E.EDGE_COLUMNS}
        row.update(src=s, dst=d, edge_type="same_sector", valid_from=pd.Timestamp(vf), valid_to=vt)
        rows.append(row)
    return pd.DataFrame(rows, columns=E.EDGE_COLUMNS)


ALL_PAIRS = _edges([(a, b) for a in SYMBOLS for b in SYMBOLS if a < b])


def _panel(seed):
    """Sessions x symbols with holes, keyed by datetime.date as the CLI builds it."""
    rng = np.random.default_rng(seed)
    days = [d.date() for d in pd.bdate_range("2024-01-01", periods=40)]
    close = pd.DataFrame(rng.uniform(1, 2, (40, 4)), index=days, columns=SYMBOLS)
    return close.mask(rng.random((40, 4)) < 0.4)


@pytest.mark.parametrize("seed", range(5))
def test_on_every_day_the_future_and_the_past_change_nothing(seed):
    close = _panel(seed)
    later = close.copy()
    for i, day in enumerate(close.index):
        later.iloc[:] = close.to_numpy()
        later.iloc[i + 1:] = _panel(seed + 100).to_numpy()[i + 1:]                    # any other future
        later.iloc[:i] = np.nan                                                       # and no past at all
        got = E.traded_on(close, day)
        assert got == {s for s in SYMBOLS if pd.notna(close.at[day, s])}
        assert got == E.traded_on(later, day) == E.traded_on(close.iloc[: i + 1], day) == E.traded_on(close.iloc[::-1], day)
        live = E.as_of(ALL_PAIRS, day, traded=got)
        assert set(zip(live.src, live.dst)) == {(a, b) for a, b in zip(ALL_PAIRS.src, ALL_PAIRS.dst) if a in got and b in got}


@pytest.mark.parametrize("day", [date(2024, 1, 2), pd.Timestamp("2024-01-02 15:30"), "2024-01-02"])
def test_the_day_may_be_a_date_a_clock_time_or_text(day):
    close = pd.DataFrame({"A": [np.nan, 1.0], "B": [1.0, np.nan]}, index=[date(2024, 1, 1), date(2024, 1, 2)])
    assert E.traded_on(close, day) == {"A"}


def test_the_cap_never_brings_back_an_edge_outside_its_interval():
    e = _edges([("A", "B")], vf="2024-02-01", vt=pd.Timestamp("2024-03-01"))
    for day in (date(2024, 1, 31), date(2024, 3, 1)):
        assert len(E.as_of(e, day, traded={"A", "B"})) == 0
    assert len(E.as_of(e, date(2024, 2, 1), traded={"A", "B"})) == 1


@pytest.mark.xfail(strict=True, reason="K2c TESTER F1: a tz-aware or clock-timed close index matches no day, silently, so every edge is dropped")
@pytest.mark.parametrize("index", [pd.DatetimeIndex(["2024-01-02"]).tz_localize("Asia/Kolkata"), pd.DatetimeIndex(["2024-01-02 15:30"])])
def test_a_close_index_that_cannot_be_matched_is_not_silently_read_as_nobody_traded(index):
    close = pd.DataFrame({"A": [1.0]}, index=index)
    try:
        got = E.traded_on(close, date(2024, 1, 2))
    except (TypeError, ValueError):
        return
    assert got == {"A"}


def test_the_capped_answer_does_not_depend_on_what_the_entity_table_learnt_later():
    """A span covers a suspension only if the share trades again, so the ISIN cell of an edge dated inside it depends on the future. The capped view
    on a day without a bar must still be the same either way."""
    day = date(2024, 3, 29)
    e = _edges([("A", "S")], vf="2024-03-25")
    windows = [("INE000A01001", "A", "2023-01-02", "2024-05-31"), ("INE000S01009", "S", "2023-01-02", "2024-03-22")]
    resumed = [windows[0], ("INE000S01009", "S", "2023-01-02", "2024-05-31")]
    got = [E.as_of(E.attach_isins(e, K.build_entities(w))[0], day, traded={"A"}) for w in (windows, resumed)]
    pd.testing.assert_frame_equal(got[0], got[1])
    assert len(got[0]) == 0


def test_a_symbol_that_changed_isin_gets_the_isin_of_each_edges_own_date():
    table = K.build_entities([("INE000A01001", "A", "2023-01-02", "2023-06-30"), ("INE000A01019", "A", "2023-07-03", "2024-06-28"),
                              ("INE000B01002", "B", "2023-01-02", "2024-06-28")])
    e = pd.concat([_edges([("A", "B")], vf="2023-06-30"), _edges([("A", "B")], vf="2023-07-03"), _edges([("A", "B")], vf="2023-07-01")],
                  ignore_index=True)
    out, blank = E.attach_isins(e, table)
    assert list(out.src_isin[:2]) == ["INE000A01001", "INE000A01019"] and pd.isna(out.src_isin[2]) and blank == 1
    assert e.src_isin.isna().all()                                                    # the input is not changed


def test_attaching_to_no_edges_gives_the_full_schema_and_no_blanks():
    out, blank = E.attach_isins(E._empty(), K.build_entities([("INE000A01001", "A", "2023-01-02", "2023-06-30")]))
    assert list(out.columns) == E.EDGE_COLUMNS and len(out) == 0 and blank == 0


def test_the_corr_knn_path_of_the_cli_fills_the_isins_too(tmp_path, monkeypatch, capsys):
    import config
    import data.trading_calendar as cal
    spec = importlib.util.spec_from_file_location("kg_build_edges_k2c_tester", ROOT / "scripts" / "kg_build_edges.py")
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    days = [d.date() for d in pd.bdate_range("2023-01-02", "2023-09-29")]
    ann, uni, adj = tmp_path / "ann", tmp_path / "uni", tmp_path / "adj"
    for d in (ann, uni, adj):
        d.mkdir()
    at = pd.Timestamp("2023-01-02 10:00", tz="Asia/Kolkata")
    pd.DataFrame({"PUBLISHED_AT": [at], "TICKER": ["A"], "INDUSTRY": ["Banks"]}).to_parquet(ann / "a.parquet", index=False)
    pd.DataFrame({"SYMBOL": ["A", "B", "C"]}).to_parquet(uni / "2023.parquet", index=False)
    rng = np.random.default_rng(0)
    for s in ("A", "B", "C"):
        pd.DataFrame({"DATE": days, "ADJ_CLOSE": 100 * np.exp(rng.normal(0, 0.01, len(days)).cumsum())}).to_parquet(adj / f"{s}.parquet", index=False)
    monkeypatch.setattr(config, "ANNOUNCEMENTS_DIR", ann)
    monkeypatch.setattr(config, "UNIVERSE_DIR", uni)
    monkeypatch.setattr(config, "ADJUSTED_PRICES_DIR", adj)
    monkeypatch.setattr(cal, "trading_sessions", lambda *a, **k: days)
    monkeypatch.setattr(cli, "_commit", lambda: "test")
    table = tmp_path / "entities.parquet"
    K.build_entities([("INE000A01001", "A", "2023-01-02", "2023-09-29"), ("INE000B01002", "B", "2023-01-02", "2023-09-29")]).to_parquet(table, index=False)
    out = tmp_path / "out"
    assert cli.main(["--types", "corr_knn", "--start", "2023-08-01", "--out-dir", str(out), "--entities", str(table)]) == 0
    e = pd.read_parquet(next((out / "edges").glob("corr_knn__*.parquet")))
    assert list(e.columns) == E.EDGE_COLUMNS and len(e)
    assert set(e.src_isin[e.src == "A"]) == {"INE000A01001"} and e.src_isin[e.src == "C"].isna().all()
    blank = int(e[["src_isin", "dst_isin"]].isna().sum().sum())
    assert blank > 0 and f"{blank} ISIN cell(s) blank" in capsys.readouterr().out
