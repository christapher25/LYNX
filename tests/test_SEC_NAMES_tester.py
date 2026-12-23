"""SEC-NAMES blank names, TESTER: the small-file edge, a stored gap read back from disk. Synthetic only."""
from datetime import date

import pandas as pd
import pytest

from data import ingest_sec_names as ing
from data import sec_names as sn
from tests.test_SEC_NAMES import D, LM, csv_text


def test_a_name_of_spaces_counts_as_blank_and_one_blank_of_two_refuses_the_day():
    with pytest.raises(ValueError, match="blank security name for 1 of 2"):
        ing.parse_names(csv_text("A,EQ,   ,5,-", "B,EQ,Bee Ltd,5,-").encode(), D, LM)


def test_the_share_is_of_securities_not_of_repeated_rows():
    rows = [f"S{k},EQ,Name {k} Ltd,5,-" for k in range(99)] + ["S99,EQ,,5,-"] * 5
    frame = ing.parse_names(csv_text(*rows).encode(), D, LM)
    assert len(frame) == 100 and frame["SECURITY_NAME"].isna().sum() == 1


def test_a_missing_name_survives_parquet_as_a_gap(tmp_path, monkeypatch):
    days = [date(2024, 1, d) for d in (1, 2, 3)]
    for day, name in zip(days, ["A Ltd", "", "A Ltd"]):
        rows = [f"X,EQ,{name},5,-"] + [f"S{k},EQ,Name {k} Ltd,5,-" for k in range(120)]
        ing.parse_names(csv_text(*rows).encode(), day, "Mon, 01 Jan 2024 12:00:00 GMT").to_parquet(tmp_path / f"{day}.parquet", index=False)
    monkeypatch.setattr(sn, "trading_sessions", lambda dirs: days)
    monkeypatch.setattr(sn, "session_dates", lambda d: days)
    monkeypatch.setattr(sn, "FIRST_AVAILABLE", days[0])
    names = sn.load_names_pit(tmp_path, tmp_path)
    assert [sn.name_at(names, "X", d) for d in days] == ["A Ltd", None, "A Ltd"]
