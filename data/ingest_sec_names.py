"""
data/ingest_sec_names.py

SEC-NAMES (owner item AK): the company name NSE's daily security list carried ON each date. data/ingest_sec_list.py reads the
"Security Name" column and discards it, so the files are fetched again here; that module's outputs are not touched.

Owner's conditions: nsearchives.nseindia.com only, at least 3 s between requests, resumable, never 20:30-23:00 IST.

Dates: the sessions data/raw/sec_list already holds (2019-12-30 onward); no other date is ever requested.
The file carries no date inside it, so a date is stored only when its (SYMBOL, SERIES) set equals sec_list's for that date and its
Last-Modified falls on the same IST day as the one sec_list stored.

Output: data/raw/sec_names/<date>.parquet, columns OUTPUT_COLS, plus _manifest.jsonl in the same folder.
Exit codes: 0 done; 1 a date failed (rerun retries it); 3 refused or stopped by the 20:30-23:00 IST window (rerun resumes).

    python -m data.ingest_sec_names                                   # every missing session (LEAD runs the full crawl)
    python -m data.ingest_sec_names --start 2025-03-20 --end 2025-03-21 --out-dir <scratch>
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import sys
import time
from datetime import date, datetime, timedelta
from datetime import time as clock_time
from pathlib import Path
from urllib.parse import urlsplit

import pandas as pd
import requests
from loguru import logger
from tenacity import Retrying, retry_if_exception_type, stop_after_attempt, wait_exponential

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import LOG_DIR, SEC_LIST_DIR, SEC_NAMES_DIR
from data.ingest_common import DEFAULT_HEADERS, DayRecord, Manifest, write_parquet_atomic
from data.ingest_sec_list import EXPECTED_HEADER, EXTENDED_HEADER, build_url, parse_sec_list
from data.ist_clock import now_ist

HOST = "nsearchives.nseindia.com"
MIN_INTERVAL_S = 3.0                          # owner: at least 3 s between requests
QUIET_FROM, QUIET_UNTIL = clock_time(20, 30), clock_time(23, 0)      # IST
ATTEMPTS = 3
MAX_CONSECUTIVE_FAILURES = 5                  # transport, HTTP and host failures: a block or an outage must not be hammered through 1,700 dates
OUTPUT_COLS = ["SYMBOL", "SERIES", "SECURITY_NAME", "TRADE_DATE", "LAST_MODIFIED_UTC"]
EXIT_OK, EXIT_FAILED, EXIT_WINDOW = 0, 1, 3


class HostRefused(Exception):
    pass


class QuietWindow(Exception):
    pass


class Transient(Exception):
    """A connection problem or a 5xx/429: worth another paced attempt."""


class HttpFailed(Exception):
    """Any other status than 200."""


class NotAList(Exception):
    """A 200 reply that is not a security list at all (a block or error page)."""


HOST_FAILURES = (Transient, HttpFailed, HostRefused, NotAList)     # only these count toward the stop; a bad list says nothing about the host


def in_quiet_window(now: datetime) -> bool:
    return QUIET_FROM <= now.time() < QUIET_UNTIL


def check_url(url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.netloc != HOST:
        raise HostRefused(f"refusing {url!r}: only https://{HOST} is allowed")


class Pacer:
    """Holds back every request, retries included: at least MIN_INTERVAL_S apart, and none inside the quiet window."""

    def __init__(self, clock=time.monotonic, sleep=time.sleep):
        self.clock, self.sleep, self.last = clock, sleep, None

    def wait(self) -> None:
        if self.last is not None:
            while (left := self.last + MIN_INTERVAL_S - self.clock()) > 0:
                self.sleep(left)
        if in_quiet_window(now_ist()):
            raise QuietWindow("20:30-23:00 IST: no requests")
        self.last = self.clock()


def _get(session, url: str, pacer: Pacer):
    check_url(url)
    pacer.wait()
    try:
        resp = session.get(url, timeout=60, allow_redirects=False)
    except requests.RequestException as exc:
        raise Transient(f"{type(exc).__name__}: {exc}") from None
    if 300 <= resp.status_code < 400:
        raise HostRefused(f"redirect refused (HTTP {resp.status_code} to {resp.headers.get('Location')!r})")
    if resp.status_code == 429 or resp.status_code >= 500:
        raise Transient(f"HTTP {resp.status_code}")
    if resp.status_code != 200:
        raise HttpFailed(f"HTTP {resp.status_code}")           # the date is in sec_list, so a 404 is a failure, not a holiday
    return resp


MAX_BLANK_SHARE = 0.01          # above this the file itself is suspect


def parse_names(content: bytes, trade_date: date, last_modified: str | None) -> pd.DataFrame:
    """sec_list's own parser validates the file (header, bands, row shape); the name column is then taken as served."""
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("cp1252")
    body = text.lstrip("\ufeff \t\r\n")
    header = [cell.strip() for cell in next(csv.reader(io.StringIO(body)), [])]
    if body.startswith("<") or header not in (EXPECTED_HEADER, EXTENDED_HEADER):
        raise NotAList(f"not a security list: starts {body[:60]!r}")
    checked = parse_sec_list(text, trade_date, last_modified)
    names: dict[tuple[str, str], str | None] = {}
    for row in [r for r in csv.reader(io.StringIO(text.lstrip("﻿"))) if r][1:]:
        symbol, series, name = (cell.strip() for cell in row[:3])
        name = name or None                                          # missing: never filled, never ""
        if names.setdefault((symbol, series), name) != name:
            raise ValueError(f"two names for {symbol} {series}: {names[(symbol, series)]!r} and {name!r}")
    blank = [f"{symbol} {series}" for (symbol, series), name in names.items() if name is None]
    if len(blank) > MAX_BLANK_SHARE * len(names):
        raise ValueError(f"blank security name for {len(blank)} of {len(names)} securities ({', '.join(blank[:5])}): the day is refused")
    if blank:
        logger.warning("{}: blank security name stored as missing: {}", trade_date, ", ".join(blank))
    stamp = checked["LAST_MODIFIED_UTC"].iloc[0]
    return pd.DataFrame([(s, r, n, pd.Timestamp(trade_date), stamp) for (s, r), n in names.items()], columns=OUTPUT_COLS)


def check_against_sec_list(frame: pd.DataFrame, stored: pd.DataFrame) -> None:
    """A stale or wrong-day file is caught here: the file itself has no date."""
    new, old = set(zip(frame["SYMBOL"], frame["SERIES"])), set(zip(stored["SYMBOL"], stored["SERIES"]))
    if new != old:
        raise ValueError(f"securities differ from sec_list: {len(new - old)} only here {sorted(new - old)[:5]}, "
                         f"{len(old - new)} only in sec_list {sorted(old - new)[:5]}")
    a, b = frame["LAST_MODIFIED_UTC"].iloc[0], stored["LAST_MODIFIED_UTC"].iloc[0]
    if pd.isna(a) or pd.isna(b):
        logger.warning("Last-Modified missing (served {}, sec_list {}): only the securities were compared", a, b)
    elif pd.Timestamp(a).tz_convert("Asia/Kolkata").date() != pd.Timestamp(b).tz_convert("Asia/Kolkata").date():
        raise ValueError(f"Last-Modified {a} is from another day than sec_list's {b}")


def session_dates(sec_list_dir: Path, start: date | None = None, end: date | None = None) -> list[date]:
    days = sorted(date.fromisoformat(p.stem) for p in Path(sec_list_dir).glob("????-??-??.parquet"))
    return [d for d in days if (start is None or d >= start) and (end is None or d <= end)]


def failed_dates(manifest_path: Path) -> set[date]:
    """Every date the manifest ever recorded as failed; a line cut short by a crash is skipped."""
    found: set[date] = set()
    if not manifest_path.exists():
        return found
    for line in manifest_path.read_text(encoding="utf-8").splitlines():
        try:
            record = json.loads(line)
            if record["status"] == "failed":
                found.add(date.fromisoformat(record["trade_date"]))
        except (ValueError, KeyError, TypeError):
            continue
    return found


def run(*, out_dir: Path = SEC_NAMES_DIR, sec_list_dir: Path = SEC_LIST_DIR, start: date | None = None, end: date | None = None,
        session=None, clock=time.monotonic, sleep=time.sleep) -> int:
    if in_quiet_window(now_ist()):
        logger.error("refused: it is between 20:30 and 23:00 IST")
        return EXIT_WINDOW
    if session is None:
        session = requests.Session()                 # no transport-level retries: they would not be paced
        session.headers.update(DEFAULT_HEADERS)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest = Manifest(out_dir / "_manifest.jsonl")
    pacer = Pacer(clock, sleep)
    dates = session_dates(sec_list_dir, start, end)
    todo = [d for d in dates if not (out_dir / f"{d.isoformat()}.parquet").exists()]
    before = failed_dates(manifest.path)
    todo.sort(key=lambda d: (d in before, d))     # what failed before goes last, so it cannot hold up the rest
    logger.info("sec_names: {} sessions, {} already stored, {} to fetch", len(dates), len(dates) - len(todo), len(todo))
    ok = failed = in_a_row = 0
    for day in todo:
        try:
            resp = Retrying(stop=stop_after_attempt(ATTEMPTS), wait=wait_exponential(multiplier=MIN_INTERVAL_S, max=60),
                            retry=retry_if_exception_type(Transient), sleep=sleep, reraise=True)(_get, session, build_url(day), pacer)
            frame = parse_names(resp.content, day, resp.headers.get("Last-Modified"))
            check_against_sec_list(frame, pd.read_parquet(Path(sec_list_dir) / f"{day.isoformat()}.parquet",
                                                          columns=["SYMBOL", "SERIES", "LAST_MODIFIED_UTC"]))
        except QuietWindow:
            logger.warning("stopping before {}: the 20:30-23:00 IST window has begun; {} stored this run, rerun to resume", day, ok)
            return EXIT_WINDOW
        except Exception as exc:                     # noqa: BLE001 - one bad date is recorded and the run goes on
            failed += 1
            in_a_row = in_a_row + 1 if isinstance(exc, HOST_FAILURES) else 0
            manifest.add(DayRecord(day.isoformat(), "failed", error=str(exc)[:300]))
            manifest.flush()
            logger.error("{}: FAILED: {}", day, exc)
            if in_a_row >= MAX_CONSECUTIVE_FAILURES:
                logger.error("{} transport or HTTP failures in a row: stopping", in_a_row)
                break
            continue
        write_parquet_atomic(frame, out_dir / f"{day.isoformat()}.parquet")
        manifest.add(DayRecord(day.isoformat(), "ok", rows=len(frame), bytes_downloaded=len(resp.content)))
        manifest.flush()
        ok, in_a_row = ok + 1, 0
    still = sorted(d for d in failed_dates(manifest.path) if not (out_dir / f"{d.isoformat()}.parquet").exists())
    logger.info("sec_names: ok={} failed={}, {} date(s) still failed {}", ok, failed, len(still), [d.isoformat() for d in still[:10]])
    return EXIT_FAILED if still else EXIT_OK


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Company names from NSE's daily security list, one file per session.")
    ap.add_argument("--start", type=date.fromisoformat)
    ap.add_argument("--end", type=date.fromisoformat)
    ap.add_argument("--days", type=int, help="only the last N calendar days")
    ap.add_argument("--out-dir", type=Path, default=SEC_NAMES_DIR)
    args = ap.parse_args(argv)
    start = args.start
    if args.days:
        start = (args.end or now_ist().date()) - timedelta(days=args.days)
    logger.add((args.out_dir if args.out_dir != SEC_NAMES_DIR else LOG_DIR) / "sec_names.log", rotation="10 MB")
    return run(out_dir=args.out_dir, start=start, end=args.end)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
