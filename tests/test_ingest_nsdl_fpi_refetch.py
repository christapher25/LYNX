"""R20-11: data/ingest_nsdl_fpi.py --refetch-start-month.

The weekly data_refresh asks for the months from its start month through the current month: a past month already on disk is
skipped, but the CURRENT month and the START month are always re-fetched. The ingester already re-fetches the newest
`--refresh-months` months; this flag adds the start month. No network: fetch_month and the writer are faked.
"""
import sys
from datetime import date

import pandas as pd
import pytest

from data import ingest_nsdl_fpi as nsdl

TODAY = date(2026, 12, 7)


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    out = tmp_path / "nsdl_fpi"
    out.mkdir()
    monkeypatch.setattr(nsdl, "NSDL_FPI_DIR", out)
    monkeypatch.setattr(nsdl, "MANIFEST_PATH", tmp_path / "nsdl_fpi.jsonl")
    monkeypatch.setattr(nsdl, "LOG_DIR", tmp_path / "logs")
    monkeypatch.setattr(nsdl.time, "sleep", lambda s: None)
    fetched = []

    def fake_fetch(session, month, today):
        fetched.append(month)
        return pd.DataFrame({"DATE": [pd.Timestamp(month)], "ROUTE": ["Sub-total"]}), [], 0

    monkeypatch.setattr(nsdl, "fetch_month", fake_fetch)
    monkeypatch.setattr(nsdl, "write_parquet_atomic", lambda df, path: path.write_bytes(b"new"))
    return out, fetched


def on_disk(out, *months):
    for m in months:
        (out / f"{m}.parquet").write_bytes(b"old")


def test_without_the_flag_a_past_start_month_on_disk_is_skipped(sandbox):
    out, fetched = sandbox
    on_disk(out, "2026-10", "2026-11", "2026-12")
    nsdl.run(start=date(2026, 10, 15), end=TODAY, refresh_months=1, delay=0)
    assert fetched == [date(2026, 12, 1)]


def test_flag_refetches_the_start_month_and_the_current_month_only(sandbox):
    out, fetched = sandbox
    on_disk(out, "2026-10", "2026-11", "2026-12")
    nsdl.run(start=date(2026, 10, 15), end=TODAY, refresh_months=1, delay=0, refetch_start_month=True)
    assert fetched == [date(2026, 10, 1), date(2026, 12, 1)]
    assert (out / "2026-11.parquet").read_bytes() == b"old"


def test_flag_fetches_months_missing_from_disk(sandbox):
    out, fetched = sandbox
    on_disk(out, "2026-10")
    nsdl.run(start=date(2026, 10, 1), end=TODAY, refresh_months=1, delay=0, refetch_start_month=True)
    assert fetched == [date(2026, 10, 1), date(2026, 11, 1), date(2026, 12, 1)]


def test_flag_when_the_start_month_is_the_current_month(sandbox):
    out, fetched = sandbox
    on_disk(out, "2026-11", "2026-12")
    nsdl.run(start=date(2026, 12, 2), end=TODAY, refresh_months=1, delay=0, refetch_start_month=True)
    assert fetched == [date(2026, 12, 1)]


def test_cli_passes_the_flag(monkeypatch):
    seen = {}
    monkeypatch.setattr(nsdl, "run", lambda **kw: seen.update(kw))
    monkeypatch.setattr(sys, "argv", ["x", "--start", "2026-10-01", "--refresh-months", "1", "--refetch-start-month"])
    nsdl.main()
    assert seen["refetch_start_month"] is True and seen["refresh_months"] == 1 and seen["start"] == date(2026, 10, 1)


def test_cli_default_is_off(monkeypatch):
    seen = {}
    monkeypatch.setattr(nsdl, "run", lambda **kw: seen.update(kw))
    monkeypatch.setattr(sys, "argv", ["x"])
    nsdl.main()
    assert seen["refetch_start_month"] is False


def test_flag_across_a_year_end(sandbox):
    out, fetched = sandbox
    on_disk(out, "2026-11", "2026-12", "2027-01")
    nsdl.run(start=date(2026, 11, 20), end=date(2027, 1, 5), refresh_months=1, delay=0, refetch_start_month=True)
    assert fetched == [date(2026, 11, 1), date(2027, 1, 1)]


def test_a_failed_fetch_leaves_the_old_file_and_records_failed(sandbox, monkeypatch):
    out, _ = sandbox
    on_disk(out, "2026-12")

    def boom(session, month, today):
        raise ValueError("parsed to no rows")

    monkeypatch.setattr(nsdl, "fetch_month", boom)
    counts = nsdl.run(start=date(2026, 12, 1), end=TODAY, refresh_months=1, delay=0, refetch_start_month=True)
    assert counts["failed"] == 1
    assert (out / "2026-12.parquet").read_bytes() == b"old"
    assert '"failed"' in nsdl.MANIFEST_PATH.read_text(encoding="utf-8")
