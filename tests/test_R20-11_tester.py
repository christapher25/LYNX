"""TESTER edge cases for R20-11 (nsdl_fpi step in run_data_refresh; R20-10 follow-ups A and B; ingester --refetch-start-month).
No network, no real subprocess: the wrapper module's fixtures and fakes are reused; everything under tmp_path."""
from datetime import date

import pandas as pd
import pytest

from data import ingest_nsdl_fpi as nsdl
from scripts import run_data_refresh as rdr
from tests.test_run_data_refresh import (NSDL, chunk, ann_calls, fake, nsdl_calls, nsdl_month, run_ann, run_nsdl,  # noqa: F401
                                         sandbox, sessions, today12, write_manifest)
from tests import test_run_data_refresh as base

WEEK = base.WEEK


# ---------------------------------------------------------------------------------------------- lag and newest day
def test_future_dated_session_file_does_not_inflate_the_lag(fake, sandbox):
    """Sessions are bhavcopy files dated <= today; a stray file dated after today must not count."""
    sessions(sandbox, *WEEK, "2026-11-11", "2026-11-12")
    nsdl_month(sandbox, "2026-11", ["2026-11-05"])                    # 06, 09, 10 = 3 (11 and 12 are after today 11-10)
    rc, text = run_nsdl("--start", "2026-11-03")
    assert rc == 0 and "trails" not in text


def test_non_dated_bhavcopy_files_are_not_sessions(fake, sandbox):
    sessions(sandbox, *WEEK)
    (sandbox / "data" / "bhavcopy" / "_index.parquet").write_bytes(b"")
    (sandbox / "data" / "bhavcopy" / "bhav_2026-13-45.parquet").write_bytes(b"")   # not a date: ignored, no crash
    nsdl_month(sandbox, "2026-11", ["2026-11-05"])
    rc, text = run_nsdl("--start", "2026-11-03")
    assert rc == 0 and "trails" not in text


def test_nsdl_day_newer_than_every_session_is_lag_zero(fake, sandbox):
    sessions(sandbox, "2026-11-02", "2026-11-03")
    nsdl_month(sandbox, "2026-11", ["2026-11-06"])
    rc, text = run_nsdl("--start", "2026-11-03")
    assert rc == 0 and "trails" not in text


def test_stray_month_like_files_do_not_become_the_newest_month(sandbox):
    nsdl_month(sandbox, "2026-10", ["2026-10-30"])
    pd.DataFrame({"DATE": pd.to_datetime(["2027-01-05"])}).to_parquet(sandbox / "data" / NSDL / "2026-11_backup.parquet")
    pd.DataFrame({"DATE": pd.to_datetime(["2027-01-05"])}).to_parquet(sandbox / "data" / NSDL / "2026-13x.parquet")
    assert rdr.nsdl_newest_day() == date(2026, 10, 30)


def test_newest_month_with_only_missing_dates_gives_none_and_warns(fake, sandbox):
    sessions(sandbox, *WEEK)
    pd.DataFrame({"DATE": pd.to_datetime([None, None]), "ASSET": "Equity"}).to_parquet(sandbox / "data" / NSDL / "2026-11.parquet")
    assert rdr.nsdl_newest_day() is None
    rc, text = run_nsdl("--start", "2026-11-03")
    assert rc == 0 and "no NSDL day on disk" in text


def test_lag_counts_sessions_not_calendar_days(fake, sandbox):
    """Fri 11-06 newest; sessions after: Mon 11-09, Tue 11-10 = 2 (the weekend is not counted)."""
    sessions(sandbox, *WEEK)
    nsdl_month(sandbox, "2026-11", ["2026-11-06"])
    rc, text = run_nsdl("--start", "2026-11-03")
    assert rc == 0 and "trails" not in text


# ---------------------------------------------------------------------------------------------- manifest window
def test_failed_middle_month_in_the_window_fails_the_step(fake, sandbox):
    """Dev note 3: a failed month between the start month and the current month is a failure (last record wins)."""
    write_manifest(sandbox, NSDL, [("2026-10-01", "failed")])
    assert rdr.main(["--only", NSDL, "--start", "2026-09-15"]) != 0


def test_long_days_window_reaches_back_to_its_start_month(fake, sandbox):
    """--days 45 from 2026-11-10 starts 2026-09-26: asks from 2026-09-01 and checks that month's manifest key."""
    assert rdr.main(["--only", NSDL, "--days", "45"]) == 0
    assert [c[3:5] for c in nsdl_calls(fake)] == [["--start", "2026-09-01"]]
    write_manifest(sandbox, NSDL, [("2026-09-01", "failed")])
    assert rdr.main(["--only", NSDL, "--days", "45"]) != 0


def test_empty_month_record_is_not_a_failure(fake, sandbox):
    write_manifest(sandbox, NSDL, [("2026-11-01", "empty")])
    assert rdr.main(["--only", NSDL, "--start", "2026-11-03"]) == 0


# ---------------------------------------------------------------------------------------------- follow-ups A and B
def test_followup_a_chunk_wholly_in_the_future_is_ignored(fake, sandbox, today12):
    chunk(sandbox, "2026-11-01", "2026-11-09")
    chunk(sandbox, "2027-01-01", "2027-01-31")
    rc, text = run_ann(start="2026-11-09")
    assert rc == 0 and [c[3:] for c in ann_calls(fake)] == [["--start", "2026-11-10"]]
    assert "announcements_2027-01-01_2027-01-31.parquet" in text


def test_followup_a_only_future_chunks_means_no_chunk(fake, sandbox, today12):
    chunk(sandbox, "2026-11-20", "2026-12-31")
    rc, text = run_ann(start="2026-11-09")
    assert rc == 0 and [c[3:] for c in ann_calls(fake)] == [["--start", "2026-11-09"]]


def test_followup_b_adjacent_chunks_leave_no_hole(fake, sandbox, today12):
    chunk(sandbox, "2026-10-01", "2026-10-10")
    chunk(sandbox, "2026-10-11", "2026-11-09")
    rc, text = run_ann(start="2026-10-01")
    assert rc == 0 and "not covered" not in text


def test_followup_b_nested_and_overlapping_chunks_cover_their_union(fake, sandbox, today12):
    chunk(sandbox, "2026-10-01", "2026-10-20")
    chunk(sandbox, "2026-10-05", "2026-10-08")                        # nested
    chunk(sandbox, "2026-10-15", "2026-10-25")                        # overlapping
    chunk(sandbox, "2026-10-28", "2026-11-09")
    rc, text = run_ann(start="2026-10-02")
    assert rc == 0 and "2026-10-26..2026-10-27" in text
    assert text.count("..") >= 1 and "2026-10-02.." not in text


def test_followup_b_single_day_hole_and_start_inside_the_newest_chunk(fake, sandbox, today12):
    chunk(sandbox, "2026-10-01", "2026-10-10")
    chunk(sandbox, "2026-10-12", "2026-11-09")
    rc, text = run_ann(start="2026-10-01")
    assert "2026-10-11..2026-10-11" in text
    rc2, text2 = run_ann(start="2026-10-20")                          # inside the newest chunk: nothing to warn about
    assert rc2 == 0 and "not covered" not in text2


# ---------------------------------------------------------------------------------------------- ingester flag
@pytest.fixture
def ing(tmp_path, monkeypatch):
    out = tmp_path / "nsdl_fpi"
    out.mkdir()
    monkeypatch.setattr(nsdl, "NSDL_FPI_DIR", out)
    monkeypatch.setattr(nsdl, "MANIFEST_PATH", tmp_path / "nsdl_fpi.jsonl")
    monkeypatch.setattr(nsdl, "LOG_DIR", tmp_path / "logs")
    monkeypatch.setattr(nsdl.time, "sleep", lambda s: None)
    fetched = []
    monkeypatch.setattr(nsdl, "fetch_month", lambda s, m, t: (fetched.append(m),
                        (pd.DataFrame({"DATE": [pd.Timestamp(m)], "ROUTE": ["Sub-total"]}), [], 0))[1])
    monkeypatch.setattr(nsdl, "write_parquet_atomic", lambda df, path: path.write_bytes(b"new"))
    return out, fetched


def test_flag_with_a_start_before_the_first_daily_month(ing):
    out, fetched = ing
    first = nsdl.FIRST_DAILY.replace(day=1)
    (out / f"{first:%Y-%m}.parquet").write_bytes(b"old")
    nsdl.run(start=date(1990, 1, 1), end=date(first.year, first.month + 1 if first.month < 12 else 1, 15) if first.month < 12
             else date(first.year + 1, 1, 15), refresh_months=1, delay=0, refetch_start_month=True)
    assert fetched[0] == first                                         # the clamped first month is the start month: re-fetched


def test_flag_never_deletes_a_month_file(ing):
    out, fetched = ing
    for m in ("2026-09", "2026-10", "2026-11", "2026-12"):
        (out / f"{m}.parquet").write_bytes(b"old")
    nsdl.run(start=date(2026, 9, 20), end=date(2026, 12, 7), refresh_months=1, delay=0, refetch_start_month=True)
    assert fetched == [date(2026, 9, 1), date(2026, 12, 1)]
    assert sorted(p.name for p in out.glob("*.parquet")) == ["2026-09.parquet", "2026-10.parquet", "2026-11.parquet", "2026-12.parquet"]
    assert (out / "2026-10.parquet").read_bytes() == b"old" and (out / "2026-12.parquet").read_bytes() == b"new"


def test_flag_empty_archive_month_keeps_the_old_file(ing, monkeypatch):
    out, fetched = ing
    (out / "2026-12.parquet").write_bytes(b"old")
    monkeypatch.setattr(nsdl, "fetch_month", lambda s, m, t: None)      # archive returns nothing for the month
    nsdl.run(start=date(2026, 12, 1), end=date(2026, 12, 7), refresh_months=1, delay=0, refetch_start_month=True)
    assert (out / "2026-12.parquet").read_bytes() == b"old"
