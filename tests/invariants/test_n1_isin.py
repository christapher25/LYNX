"""R27-N1: symbol -> ISIN on the effective date. Synthetic bhavcopy folders only."""
from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from constituents import isin as I


def _bhav(tmp_path, rows):
    """rows: (date 'YYYY-MM-DD', symbol, isin)"""
    for d in sorted({r[0] for r in rows}):
        pd.DataFrame([(s, i) for dd, s, i in rows if dd == d], columns=["SYMBOL", "ISIN"]).to_parquet(tmp_path / f"{d}.parquet")
    return tmp_path


def _row(symbol, eff, index="Nifty 50"):
    return {"index": index, "symbol": symbol, "isin": "", "effective_date": date.fromisoformat(eff), "action": "add"}


def test_a_symbol_resolves_to_the_isin_it_carried_on_the_effective_date(tmp_path):
    spans = I.isin_spans(_bhav(tmp_path, [("2020-03-18", "AAA", "INE0001"), ("2020-03-19", "AAA", "INE0001"), ("2020-03-19", "BBB", "INE0002")]))
    out = I.attach_isin([_row("AAA", "2020-03-19")], spans)
    assert out[0]["isin"] == "INE0001" and out[0]["symbol"] == "AAA"


def test_a_symbol_reused_by_another_company_resolves_by_date(tmp_path):
    spans = I.isin_spans(_bhav(tmp_path, [("2015-01-05", "OLD", "INE_A"), ("2015-02-05", "OLD", "INE_A"), ("2020-03-19", "OLD", "INE_B"), ("2020-03-20", "OLD", "INE_B")]))
    assert I.attach_isin([_row("OLD", "2015-01-20")], spans)[0]["isin"] == "INE_A"
    assert I.attach_isin([_row("OLD", "2020-03-20")], spans)[0]["isin"] == "INE_B"
    with pytest.raises(I.IsinError, match="no ISIN covers"):
        I.attach_isin([_row("OLD", "2018-01-01")], spans)             # in the gap between the two companies


def test_unresolved_and_ambiguous_rows_are_all_listed_and_nothing_is_returned(tmp_path):
    spans = I.isin_spans(_bhav(tmp_path, [("2020-03-19", "AAA", "INE1"), ("2020-03-19", "DUP", "INE2"), ("2020-03-19", "DUP", "INE3")]))
    with pytest.raises(I.IsinError) as e:
        I.attach_isin([_row("AAA", "2020-03-19"), _row("MISSING", "2020-03-19"), _row("DUP", "2020-03-19")], spans)
    msg = str(e.value)
    assert "MISSING" in msg and "DUP" in msg and "ambiguous" in msg and "AAA" not in msg


def test_input_rows_are_not_modified_and_an_empty_folder_fails_loudly(tmp_path):
    spans = I.isin_spans(_bhav(tmp_path, [("2020-03-19", "AAA", "INE1")]))
    rows = [_row("AAA", "2020-03-19")]
    I.attach_isin(rows, spans)
    assert rows[0]["isin"] == ""
    with pytest.raises(I.IsinError):
        I.isin_spans(tmp_path / "nothing")


def test_the_range_limits_which_files_are_read(tmp_path):
    folder = _bhav(tmp_path, [("2020-03-18", "AAA", "INE1"), ("2020-04-01", "AAA", "INE1")])
    spans = I.isin_spans(folder, start=date(2020, 3, 25))
    assert spans["first_date"].iloc[0] == date(2020, 4, 1)
