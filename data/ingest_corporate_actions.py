"""
Stage 4 — Corporate action ingestion.

Fetches, parses, and stores every corporate action (bonus, split, dividend,
rights, buyback) for every symbol that has ever appeared in the bhavcopy
history. This is the raw action log — NOT the price adjustment itself.
That's a separate step (adjust_prices.py) that reads this output plus the
bhavcopy series and produces adjusted prices, kept separate so each piece
can be tested independently, same discipline as every other stage tonight.

Access pattern differs from bhavcopy/delivery: this hits NSE's dynamic API
(nseindia.com/api/...), which is per-symbol rather than per-date, and
appears capped around 20 records per request (confirmed via probing) — so
each symbol is queried in yearly chunks, not one wide range.

Universe bootstrap: NSE's corporate-actions endpoint has no bulk/all-symbols
mode, so we need a symbol list to iterate over. Stage 5 (proper point-in-time
universe construction) hasn't happened yet, so this bootstraps from the
distinct SYMBOL values already sitting in the completed bhavcopy backfill —
a strict superset including delisted names, which is the historically
CORRECT superset for this purpose (a delisted stock's old corporate actions
still matter for any fold that trained on it while it was listed).

Modes:
  default (no flags): per-symbol full history; a symbol that already has a file is skipped, never refetched.
  --refresh-from YYYY-MM-DD: for every symbol that ALREADY has a file, request only the year chunks covering
    [refresh_from, today] and append actions not already present (key: symbol, ex_date, raw_subject; the existing row wins a
    tie). Existing rows are never altered or removed; a file is rewritten atomically only when there are new rows dated on or
    after refresh_from (a new row dated earlier is reported and NOT added, so history before refresh_from cannot change). Any
    failed year request or failed write fails that symbol and leaves its file untouched. A fetched factor-bearing row with the
    same ex_date/type/factor as an existing row (reworded subject) is NOT appended (it would double-adjust) and is warned;
    an existing row dated >= refresh_from that is missing from the fetch is warned. Symbols without a file are ignored.
    Expected requests = (symbols with a file) x (today.year - refresh_from.year + 1), at REQUEST_DELAY per request across
    MAX_WORKERS workers. --symbols SYM [SYM ...] restricts the refresh to the named symbols (each must have a file).
    Symbols that fail the pass are retried, only they, after RETRY_WAIT_SECONDS, up to RETRY_ROUNDS rounds (same rate limit and
    merge rules); a recovered symbol is recorded and counted as a normal success. Exit 1 only if a symbol still fails after
    the last round (recorded `failed` in the manifest and named in the summary).
"""

from __future__ import annotations

import argparse
import json
import random
import socket
from collections import Counter
import sys
import time
from dataclasses import asdict
from datetime import date
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
import threading

MAX_WORKERS = 4   # each with its own session; total request rate stays similar

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import requests
from requests.adapters import HTTPAdapter
from tenacity import Retrying, retry_if_exception_type, stop_after_attempt

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import BHAVCOPY_DIR, PROJECT_ROOT
try:
    from corporate_action_parser import parse_subject, adjustment_factor   # run as a script: data/ is on sys.path
except ModuleNotFoundError:
    from data.corporate_action_parser import parse_subject, adjustment_factor   # run as a module / imported by tests
from loguru import logger as log
from urllib3.connection import HTTPConnection, HTTPSConnection
from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool
from data.ingest_common import get_logger, write_parquet_atomic, Manifest, DayRecord

OUTPUT_DIR = PROJECT_ROOT / "data" / "raw" / "corporate_actions"
MANIFEST_PATH = PROJECT_ROOT / "data" / "raw" / "_manifests" / "corporate_actions.jsonl"
LOG_DIR = PROJECT_ROOT / "logs"

BASE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "*/*",
}

# Confirmed via probe: requests capped around 20 records. One-year windows
# keep well under that even for the most dividend-active names.
CHUNK_YEARS = 1
REQUEST_DELAY = 0.6   # gentler than the archive fetches — this is NSE's
                       # more fragile dynamic API, not the static archive
# refresh mode: symbols that failed the pass are retried (only they) after RETRY_WAIT_SECONDS, up to RETRY_ROUNDS more times
RETRY_ROUNDS = 2
RETRY_WAIT_SECONDS = 60

# R26b: a request can never stall the scan. `timeout=` in requests limits each socket read, not the request, so a server that
# trickles bytes could hold one open for ever; the body is therefore streamed against a monotonic deadline and a size cap.
REQUEST_DEADLINE_S = 60                  # wall clock for one request (headers + body); a timer thread kills the socket at the deadline
CONNECT_TIMEOUT_S, READ_TIMEOUT_S = 10, 20
MAX_BODY_BYTES = 5 * 1024 * 1024
MAX_ATTEMPTS = 3                         # per request, with tenacity backoff of BACKOFF_S[i] + up to BACKOFF_JITTER_S between attempts
BACKOFF_S = (2, 5)
BACKOFF_JITTER_S = 1.0
PROGRESS_EVERY = 100                     # refresh mode: one INFO line per this many symbols
STALL_SECONDS = 300                      # refresh mode: no symbol finished for this long -> a WARNING naming the in-flight symbols
WATCHDOG_POLL_S = 15


class RequestDeadlineError(requests.Timeout):
    """One request took longer than REQUEST_DEADLINE_S of wall clock."""


def _backoff_sleep(seconds: float) -> None:
    time.sleep(seconds)


def _kill_socket(sock) -> None:
    """Unblock a recv() that another thread is waiting in: shutdown, then really close the descriptor (never raises).
    socket.close() alone is not enough: while a makefile() reader exists (http.client's response has one) it only marks the object
    closed and keeps the descriptor open, so the blocked read would sleep on. detach() hands the descriptor over and a new object
    closes it for real; on Windows that is what wakes the waiting recv (shutdown alone does not)."""
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    try:
        fd = sock.detach()
    except OSError:
        return
    if fd != -1:
        try:
            socket.socket(fileno=fd).close()
        except OSError:
            pass


class _DeadlineHolder:
    """The per-request deadline state. A timer thread calls expire() at the deadline; the connection classes below hand it the request's
    socket (set_sock) as soon as one exists, so a socket that appears AFTER the deadline is killed at once. finish() disarms it."""

    def __init__(self):
        self._lock = threading.Lock()
        self.sock = None
        self.expired = False
        self.done = False

    def set_sock(self, sock) -> None:
        with self._lock:
            self.sock = sock
            kill = self.expired
        if kill:
            _kill_socket(sock)

    def expire(self) -> None:
        with self._lock:
            if self.done:
                return
            self.expired = True
            sock = self.sock
        if sock is not None:
            _kill_socket(sock)

    def finish(self) -> None:
        with self._lock:
            self.done = True


_tls = threading.local()      # the holder of the request running on this thread (requests does its network work on the calling thread)


def _note_socket(sock) -> None:
    holder = getattr(_tls, "holder", None)
    if holder is not None and sock is not None:
        holder.set_sock(sock)


class _GuardMixin:
    """Tells the request's _DeadlineHolder about the socket: when it is created, when the connection is up (the TLS socket), and again
    before the response is read, which is also what covers a keep-alive connection that is reused without connecting."""

    def _new_conn(self):
        sock = super()._new_conn()
        _note_socket(sock)
        return sock

    def connect(self):
        super().connect()
        _note_socket(self.sock)

    def getresponse(self, *args, **kwargs):
        _note_socket(self.sock)
        return super().getresponse(*args, **kwargs)


class _GuardedHTTPConnection(_GuardMixin, HTTPConnection):
    pass


class _GuardedHTTPSConnection(_GuardMixin, HTTPSConnection):
    pass


class _GuardedHTTPPool(HTTPConnectionPool):
    ConnectionCls = _GuardedHTTPConnection


class _GuardedHTTPSPool(HTTPSConnectionPool):
    ConnectionCls = _GuardedHTTPSConnection


class _GuardedAdapter(HTTPAdapter):
    def init_poolmanager(self, *args, **kwargs):
        super().init_poolmanager(*args, **kwargs)
        self.poolmanager.pool_classes_by_scheme = {"http": _GuardedHTTPPool, "https": _GuardedHTTPSPool}


def _ensure_guard(session) -> None:
    """Mount the guarded adapter once per real requests session (a test double without .mount is left alone)."""
    if hasattr(session, "mount") and not getattr(session, "_ca_guarded", False):
        adapter = _GuardedAdapter()
        session.mount("http://", adapter)
        session.mount("https://", adapter)
        session._ca_guarded = True


def _http_get(session, url: str, params: dict | None = None, headers: dict | None = None) -> bytes:
    """GET with a TOTAL deadline of REQUEST_DEADLINE_S that holds in every phase.
    A timer thread shuts the request's socket down at the deadline, which unblocks a recv() that is waiting for headers, for a
    Content-Length body or for a chunk, however slowly the server trickles (requests' own timeout restarts on every byte). The
    resulting error becomes RequestDeadlineError (a requests.Timeout). The deadline is also checked between chunks, a size cap
    refuses a big body, connect/read timeouts (10, 20) bound a silent peer, and the response is always closed. A socket killed by the
    deadline is never reused: the session's pools are closed. If no socket exists yet at the deadline (connect pending), it is
    killed the moment it appears; the connect timeout bounds that phase."""
    _ensure_guard(session)
    holder = _DeadlineHolder()
    timer = threading.Timer(REQUEST_DEADLINE_S, holder.expire)
    timer.name, timer.daemon = "ca-request-deadline", True
    deadline = time.monotonic() + REQUEST_DEADLINE_S
    _tls.holder = holder
    resp = None
    timer.start()
    try:
        try:
            resp = session.get(url, params=params, headers=headers, timeout=(CONNECT_TIMEOUT_S, READ_TIMEOUT_S), stream=True)
            if resp.status_code != 200:
                raise ValueError(f"HTTP {resp.status_code}")
            if time.monotonic() > deadline:
                raise RequestDeadlineError(f"no response within {REQUEST_DEADLINE_S} s")
            if not hasattr(resp, "iter_content"):      # a minimal test double that only has .json(); a real requests.Response always streams
                return json.dumps(resp.json()).encode("utf-8")
            body, size = [], 0
            for chunk in resp.iter_content(chunk_size=8192):
                size += len(chunk)
                if size > MAX_BODY_BYTES:
                    raise ValueError(f"response body too large (> {MAX_BODY_BYTES} bytes)")
                body.append(chunk)
                if time.monotonic() > deadline:
                    raise RequestDeadlineError(f"response not complete within {REQUEST_DEADLINE_S} s")
            if holder.expired:                         # the socket was shut down: an early EOF may look like a short body
                raise RequestDeadlineError(f"response not complete within {REQUEST_DEADLINE_S} s")
            return b"".join(body)
        except RequestDeadlineError:
            raise
        except Exception as exc:                       # noqa: BLE001 - whatever the killed socket surfaced as
            if holder.expired:
                raise RequestDeadlineError(f"request cut at the {REQUEST_DEADLINE_S} s deadline ({type(exc).__name__})") from exc
            raise
    finally:
        holder.finish()
        timer.cancel()
        timer.join(timeout=2)
        _tls.holder = None
        if resp is not None:
            getattr(resp, "close", lambda: None)()
        if holder.expired and hasattr(session, "close"):
            session.close()                            # never reuse a pool that held the killed connection


def _retry_wait(seconds: float) -> None:
    """The wait before a retry round (tests replace it so they never sleep)."""
    time.sleep(seconds)


def get_universe_from_bhavcopy() -> dict[str, tuple[int, int]]:
    """
    Every distinct EQ symbol that has ever appeared in bhavcopy, mapped to
    its own (first_year, last_year) trading range — not a fixed 2000-2026
    window for all 5,326 symbols regardless of when each actually listed.

    Without this, every symbol queries all 27 years even if it IPO'd in
    2021 or delisted in 2010, which is why the naive version was on pace
    for ~28 hours. Scoping each symbol to its real range cuts total
    requests by roughly the average unused-year fraction across the
    universe — most symbols have far shorter real histories than 27 years.
    """
    files = sorted(BHAVCOPY_DIR.glob("*.parquet"))
    sampled = files[::20]   # monthly-granularity sample, same as before

    first_seen: dict[str, int] = {}
    last_seen: dict[str, int] = {}

    for f in sampled:
        year = int(f.stem[:4])
        df = pd.read_parquet(f, columns=["SYMBOL", "SERIES"])
        eq_symbols = df.loc[df["SERIES"] == "EQ", "SYMBOL"].unique()
        for sym in eq_symbols:
            if sym not in first_seen or year < first_seen[sym]:
                first_seen[sym] = year
            if sym not in last_seen or year > last_seen[sym]:
                last_seen[sym] = year

    # Pad one year either side to cover the monthly-sampling gap.
    return {
        sym: (max(2000, first_seen[sym] - 1), min(date.today().year, last_seen[sym] + 1))
        for sym in first_seen
    }


class RateLimiter:
    """Process-wide pacing: the START of any two consecutive requests, across all threads, is at least `interval` seconds apart.
    The lock is held while waiting, so threads queue; MAX_WORKERS threads then only overlap in network latency.
    clock/sleep are injectable so tests need no real waiting; on_start(t) (tests) is called under the lock with the start time."""

    def __init__(self, clock=time.monotonic, sleep=time.sleep, on_start=None):
        self._clock, self._sleep, self._on_start = clock, sleep, on_start
        self._lock = threading.Lock()
        self._last: float | None = None

    def wait(self, interval: float) -> None:
        with self._lock:
            if self._last is not None:
                remainder = self._last + interval - self._clock()
                if remainder > 0:
                    self._sleep(remainder)
            self._last = self._clock()
            if self._on_start is not None:
                self._on_start(self._last)


_LIMITER = RateLimiter()


def _rate_limit() -> None:
    _LIMITER.wait(REQUEST_DELAY)   # REQUEST_DELAY is read at call time


def get_session() -> requests.Session:
    session = requests.Session()
    _rate_limit()
    session.headers.update(BASE_HEADERS)
    try:
        _http_get(session, "https://www.nseindia.com")
    except (requests.RequestException, ValueError):
        pass   # confirmed in probing: the API responds even when this 403s; a stalled or oversized bootstrap is treated the same
    return session


def _backoff_wait(retry_state) -> float:
    """tenacity wait: BACKOFF_S[attempt-1] plus jitter."""
    i = min(retry_state.attempt_number, len(BACKOFF_S)) - 1
    return BACKOFF_S[i] + random.uniform(0, BACKOFF_JITTER_S)


def fetch_symbol_year(
    session: requests.Session, symbol: str, year: int
) -> list[dict]:
    """One symbol, one calendar year. Returns raw NSE records (unparsed). Up to MAX_ATTEMPTS tries (tenacity backoff), each
    bounded by REQUEST_DEADLINE_S; the last error is raised."""
    url = "https://www.nseindia.com/api/corporates-corporateActions"
    params = {
        "index": "equities",
        "symbol": symbol,
        "from_date": f"01-01-{year}",
        "to_date": f"31-12-{year}",
    }

    def _before_sleep(state) -> None:
        log.warning("{} {}: attempt {}/{} failed: {}; retrying", symbol, year, state.attempt_number, MAX_ATTEMPTS,
                    state.outcome.exception())

    for attempt in Retrying(stop=stop_after_attempt(MAX_ATTEMPTS), wait=_backoff_wait, sleep=lambda s: _backoff_sleep(s),
                            retry=retry_if_exception_type((requests.RequestException, ValueError)),
                            before_sleep=_before_sleep, reraise=True):
        with attempt:
            _rate_limit()
            body = _http_get(session, url, params=params,
                             headers={"Referer": "https://www.nseindia.com/companies-listing/corporate-filings-actions"})
            data = json.loads(body)
            if not isinstance(data, list):
                raise ValueError(f"unexpected response shape: {type(data)}")
    return data


def parse_nse_date(s: str) -> pd.Timestamp | None:
    """NSE dates arrive as 'DD-Mon-YYYY' or '-' for not-applicable."""
    if not s or s == "-":
        return None
    try:
        return pd.to_datetime(s, format="%d-%b-%Y")
    except (ValueError, TypeError):
        return None


def _today() -> date:
    return date.today()


def ingest_symbol(
    session: requests.Session, symbol: str, start_year: int, end_year: int, raise_on_fetch_error: bool = False
) -> pd.DataFrame:
    """Fetch and parse one symbol's corporate-action history for the given years.

    Default: a failed year is logged and skipped (original behaviour). raise_on_fetch_error=True (refresh mode): the first
    failed year raises, because a silently missing year would look like "no new actions"."""
    all_records = []

    for year in range(start_year, end_year + 1):
        try:
            raw_records = fetch_symbol_year(session, symbol, year)
        except (requests.RequestException, ValueError) as e:
            if raise_on_fetch_error:
                raise RuntimeError(f"{symbol} {year}: fetch failed: {e}") from e
            # One bad year for one symbol shouldn't abort the whole symbol —
            # log it and continue to the next year.
            log.warning("{} {}: FETCH FAILED — {}", symbol, year, e)
            continue

        for raw in raw_records:
            subject = raw.get("subject", "")
            face_val = raw.get("faceVal")
            parsed = parse_subject(subject, face_val)
            factor = adjustment_factor(parsed)

            all_records.append({
                "symbol": symbol,
                "ex_date": parse_nse_date(raw.get("exDate", "")),
                "record_date": parse_nse_date(raw.get("recDate", "")),
                "bc_start_date": parse_nse_date(raw.get("bcStartDate", "")),
                "bc_end_date": parse_nse_date(raw.get("bcEndDate", "")),
                "isin": raw.get("isin"),
                "series": raw.get("series"),
                "face_value": face_val,
                "raw_subject": subject,
                "action_type": parsed.action_type.value,
                "ratio_new": parsed.ratio_new,
                "ratio_old": parsed.ratio_old,
                "face_value_from": parsed.face_value_from,
                "face_value_to": parsed.face_value_to,
                "dividend_amount": parsed.dividend_amount,
                "dividend_percent": parsed.dividend_percent,
                "parse_confidence": parsed.parse_confidence,
                "adjustment_factor": factor,
            })

    df = pd.DataFrame(all_records)
    if not df.empty:
        df = df.drop_duplicates(
            subset=["symbol", "ex_date", "raw_subject"]
        ).sort_values("ex_date")
    return df


def process_symbol(symbol: str, sym_start: int, sym_end: int) -> dict:
    """One symbol, own session — runs inside a worker thread."""
    out_path = OUTPUT_DIR / f"{symbol}.parquet"
    if out_path.exists():
        return {"symbol": symbol, "status": "skipped"}

    session = get_session()
    try:
        df = ingest_symbol(session, symbol, sym_start, sym_end)
    except Exception as e:                               # noqa: BLE001
        return {"symbol": symbol, "status": "failed", "error": str(e)[:300]}

    if df.empty:
        return {"symbol": symbol, "status": "empty"}

    write_parquet_atomic(df, out_path)
    unparseable = int((df["parse_confidence"] == "failed").sum())
    return {"symbol": symbol, "status": "ok", "rows": len(df), "unparseable": unparseable}


def main(start_year: int = 2000, end_year: int | None = None) -> None:
    if end_year is None:
        end_year = date.today().year

    logger = get_logger("corporate_actions", LOG_DIR)
    manifest = Manifest(MANIFEST_PATH)
    manifest_lock = threading.Lock()
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    logger.info("Bootstrapping universe from bhavcopy...")
    universe = get_universe_from_bhavcopy()
    total_requests = sum(hi - lo + 1 for lo, hi in universe.values())
    logger.info(
        f"Universe: {len(universe):,} symbols | {total_requests:,} year-requests | "
        f"{MAX_WORKERS} workers | est. {total_requests * REQUEST_DELAY / 60:.0f} min"
    )

    flagged_unparseable = 0
    total_actions = 0
    completed = 0
    started = time.monotonic()

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = {
            pool.submit(process_symbol, sym, lo, hi): sym
            for sym, (lo, hi) in universe.items()
        }

        for future in as_completed(futures):
            result = future.result()
            completed += 1

            with manifest_lock:
                if result["status"] == "ok":
                    total_actions += result["rows"]
                    flagged_unparseable += result["unparseable"]
                    manifest.add(DayRecord(result["symbol"], "ok", rows=result["rows"]))
                    if result["unparseable"] > 0:
                        logger.warning(
                            f"{result['symbol']}: {result['unparseable']} "
                            f"action(s) unparseable — flagged for review"
                        )
                elif result["status"] == "failed":
                    manifest.add(DayRecord(result["symbol"], "failed", error=result["error"]))
                    logger.warning(f"{result['symbol']}: FAILED — {result['error']}")
                elif result["status"] == "empty":
                    manifest.add(DayRecord(result["symbol"], "empty"))

                if completed % 25 == 0:
                    elapsed = time.monotonic() - started
                    rate = completed / elapsed if elapsed > 0 else 0
                    eta_min = (len(universe) - completed) / rate / 60 if rate > 0 else 0
                    logger.info(
                        f"[{completed}/{len(universe)}] total_actions={total_actions:,} "
                        f"unparseable={flagged_unparseable} | "
                        f"elapsed {elapsed/60:.1f}m | eta {eta_min:.0f}m"
                    )
                    manifest.flush()

    manifest.flush()
    logger.info(
        f"Complete. {total_actions:,} actions across {len(universe)} symbols. "
        f"{flagged_unparseable} flagged for manual review."
    )


# --------------------------------------------------------------------------------------------- refresh mode
_KEY = ["symbol", "ex_date", "raw_subject"]


def _existing_symbols() -> list[str]:
    return sorted(path.stem for path in OUTPUT_DIR.glob("*.parquet"))


def _select_symbols(symbols: list[str] | None) -> list[str]:
    """All symbols with a file, or the named ones (deduplicated, in the given order). A named symbol with no file is an error:
    refresh mode never creates a file."""
    existing = _existing_symbols()
    if symbols is None:
        return existing
    chosen = list(dict.fromkeys(symbols))
    missing = [s for s in chosen if s not in set(existing)]
    if missing:
        raise ValueError(f"no existing corporate-actions file for: {missing} (refresh mode only updates existing files)")
    return chosen


def expected_refresh_requests(refresh_from: date, symbols: list[str] | None = None) -> int:
    """(symbols that already have a file, or the named ones) x (year chunks covering refresh_from..today)."""
    return len(_select_symbols(symbols)) * (_today().year - refresh_from.year + 1)


def _semantic_key(ex_date, action_type, factor):
    """Wording-independent identity of an action: (ex_date, type, adjustment_factor)."""
    d = None if pd.isna(ex_date) else str(pd.Timestamp(ex_date))[:10]
    f = None if pd.isna(factor) else round(float(factor), 12)
    return d, action_type, f


class _ArrowTableWriter:
    """Lets write_parquet_atomic (temp file + os.replace) write an Arrow table: it only calls .to_parquet(path, ...)."""

    def __init__(self, table: pa.Table):
        self.table = table

    def to_parquet(self, path, index=False, compression="snappy"):
        pq.write_table(self.table, path, compression=compression)


def _table_with_stored_schema(merged: pd.DataFrame, stored: pa.Schema, added: pd.DataFrame) -> pa.Table:
    """The merged frame as an Arrow table whose fields are the stored file's, field by field. One exception: a stored `null` field
    for which an added row holds a value takes the type of the values. Raises (pyarrow error / ValueError) if an added value cannot
    be cast to a stored non-null type without loss."""
    if list(merged.columns) != stored.names:
        raise ValueError(f"column set/order differs from the stored schema: {list(merged.columns)} vs {stored.names}")
    fields = []
    for field in stored:
        typ = field.type
        if pa.types.is_null(typ) and added[field.name].notna().any():
            typ = pa.Array.from_pandas(merged[field.name]).type
        fields.append(pa.field(field.name, typ))
    return pa.Table.from_pandas(merged, schema=pa.schema(fields), preserve_index=False, safe=True)


def refresh_symbol(symbol: str, refresh_from: date, end_year: int) -> dict:
    """One symbol with an existing file: fetch refresh_from.year..end_year, append unseen rows dated >= refresh_from.
    Never alters or removes an existing row; writes only when there are new rows; any fetch or write failure leaves the file
    untouched and marks the symbol failed.

    Guards: (1) a fetched row with an adjustment factor is NOT appended if an existing row has the same ex_date, type and factor
    (NSE reworded the subject; appending would double-adjust prices); (2) an existing row dated >= refresh_from that does not
    reappear in the fetch only logs a WARNING (an empty 200 or rate limit), it does not fail the symbol."""
    path = OUTPUT_DIR / f"{symbol}.parquet"
    if not path.exists():
        return {"symbol": symbol, "status": "skipped"}
    try:
        existing = pd.read_parquet(path)
        fetched = ingest_symbol(get_session(), symbol, refresh_from.year, end_year, raise_on_fetch_error=True)
    except Exception as e:                                       # noqa: BLE001
        return {"symbol": symbol, "status": "failed", "error": str(e)[:300]}

    cutoff = pd.Timestamp(refresh_from)
    window = existing[pd.to_datetime(existing["ex_date"]) >= cutoff]
    fetched_keys = set() if fetched.empty else set(map(tuple, fetched[_KEY].itertuples(index=False, name=None)))
    fetched_sem = set() if fetched.empty else {_semantic_key(r.ex_date, r.action_type, r.adjustment_factor)
                                               for r in fetched.itertuples()}
    missing = [r for r in window.itertuples()
               if tuple(getattr(r, c) for c in _KEY) not in fetched_keys
               and _semantic_key(r.ex_date, r.action_type, r.adjustment_factor) not in fetched_sem]
    if missing:
        log.warning("{}: existing action missing from fetch: {} row(s) dated >= {} not returned (empty answer or rate limit?): {}",
                    symbol, len(missing), refresh_from, [(str(r.ex_date)[:10], r.action_type) for r in missing])
    if fetched.empty:
        return {"symbol": symbol, "status": "ok", "added": []}

    unseen = fetched[~pd.MultiIndex.from_frame(fetched[_KEY]).isin(pd.MultiIndex.from_frame(existing[_KEY]))]
    ex = pd.to_datetime(unseen["ex_date"])
    too_early = unseen[ex.isna() | (ex < cutoff)]
    in_range = unseen[ex >= cutoff]
    skipped = []   # (ex_date or "NaT", action_type, factor or None): new actions before refresh_from, deliberately NOT added
    for r in too_early.itertuples():
        factor = None if pd.isna(r.adjustment_factor) else float(r.adjustment_factor)
        skipped.append((str(r.ex_date)[:10], r.action_type, factor))
    if skipped:
        shown = [f"{d} {t}" + (f" factor={f:g}" if f is not None else "") for d, t, f in skipped]
        log.warning("{}: {} new action(s) dated before {} (or with no ex_date) were NOT added: {}", symbol, len(skipped),
                    refresh_from, shown)

    existing_by_sem = {}
    for r in existing.itertuples():
        existing_by_sem.setdefault(_semantic_key(r.ex_date, r.action_type, r.adjustment_factor), r.raw_subject)
    keep = []
    for r in in_range.itertuples():
        sem = _semantic_key(r.ex_date, r.action_type, r.adjustment_factor)
        if sem[2] is not None and sem in existing_by_sem:
            log.warning("{}: possible reworded duplicate NOT added (same ex_date/type/factor {}): existing {!r} vs fetched {!r}",
                        symbol, sem, existing_by_sem[sem], r.raw_subject)
        else:
            keep.append(r.Index)
            if sem[2] is not None:   # a kept factor-bearing row also shadows a later reworded copy inside the same fetch
                existing_by_sem[sem] = r.raw_subject
    added = in_range.loc[keep]
    if added.empty:
        return {"symbol": symbol, "status": "ok", "added": [], "skipped": skipped}

    try:
        merged = pd.concat([existing, added[list(existing.columns)]], ignore_index=True)
        merged = merged.sort_values("ex_date", kind="stable").reset_index(drop=True)
        # keep each column's stored Arrow type (concat/inference would drift it)
        write_parquet_atomic(_ArrowTableWriter(_table_with_stored_schema(merged, pq.read_schema(path), added)), path)
    except Exception as e:                                       # noqa: BLE001
        return {"symbol": symbol, "status": "failed", "error": f"write failed: {e}"[:300]}
    return {"symbol": symbol, "status": "ok", "skipped": skipped,
            "added": [(str(row.ex_date)[:10], row.action_type) for row in added.itertuples()]}


def run_refresh(refresh_from: date, workers: int = MAX_WORKERS, symbols: list[str] | None = None) -> dict:
    """Refresh every symbol that already has a file (or only the named `symbols`, each of which must have a file). Returns {"requests", "gained": {symbol: [(ex_date, type)]}, "failed": [...],
    "skipped_by_type": {type: n}, "skipped_with_factor": [(symbol, ex_date, type, factor)]} (the last two: new actions dated
    before refresh_from, which are reported and never added)."""
    today = _today()
    if refresh_from > today:
        raise ValueError(f"--refresh-from {refresh_from} is in the future (today {today})")
    symbols = _select_symbols(symbols)
    requests_planned = len(symbols) * (today.year - refresh_from.year + 1)
    log.info("refresh: {:,} symbols with a file, {} year chunk(s) each = {:,} requests, {} workers, est. {:.0f} min (delay only)",
             len(symbols), today.year - refresh_from.year + 1, requests_planned, workers,
             requests_planned * REQUEST_DELAY / 60)
    manifest = Manifest(MANIFEST_PATH)
    lock = threading.Lock()
    gained: dict[str, list] = {}
    skipped_by_type: Counter = Counter()
    skipped_with_factor: list[tuple] = []
    retried = {"ok": [], "vanished": []}   # R21-6: outcome of the symbols retried; only `ok` counts as recovered

    def handle(result: dict, last: bool, round_failed: list[str], retry: bool = False) -> None:
        """One symbol's result, the same in every round. A failure is recorded `failed` in the manifest only in the last round."""
        if retry and result["status"] in ("ok", "skipped"):
            retried["ok" if result["status"] == "ok" else "vanished"].append(result["symbol"])
            if result["status"] == "skipped":
                log.warning("{}: its file is gone; skipped in the retry round (not recovered)", result["symbol"])
        if result["status"] == "failed":
            round_failed.append(result["symbol"])
            if last:
                manifest.add(DayRecord(result["symbol"], "failed", format_era="refresh", error=result["error"]))
                log.warning("{}: refresh FAILED, file untouched: {}", result["symbol"], result["error"])
            else:
                log.warning("{}: refresh failed, file untouched, will retry: {}", result["symbol"], result["error"])
        elif result["status"] == "ok":
            manifest.add(DayRecord(result["symbol"], "ok", rows=len(result["added"]), format_era="refresh"))
            for ex_date, action_type, factor in result.get("skipped", []):
                skipped_by_type[action_type] += 1
                if factor is not None:
                    skipped_with_factor.append((result["symbol"], ex_date, action_type, factor))
            if result["added"]:
                gained[result["symbol"]] = result["added"]
                for ex_date, action_type in result["added"]:
                    log.info("{}: NEW action ex_date {} type {}", result["symbol"], ex_date, action_type)

    def one_pass(batch: list[str], last: bool, retry: bool = False) -> list[str]:
        """Refresh `batch` (same pool, rate limiter and merge rules every round); returns the symbols that failed."""
        round_failed: list[str] = []
        counts = Counter()
        inflight: dict[str, float] = {}
        progress = {"last": time.monotonic()}
        started = time.monotonic()
        stop = threading.Event()

        def tracked(sym: str) -> dict:
            with lock:
                inflight[sym] = time.monotonic()
            try:
                return refresh_symbol(sym, refresh_from, today.year)
            finally:
                with lock:
                    inflight.pop(sym, None)

        def watchdog() -> None:
            """Only logs: no symbol finished for STALL_SECONDS -> name every in-flight symbol and how long it has run."""
            warned_at = 0.0
            while not stop.wait(WATCHDOG_POLL_S):
                now = time.monotonic()
                with lock:
                    quiet = now - progress["last"]
                    running = {s: now - t0 for s, t0 in inflight.items()}
                if quiet >= STALL_SECONDS and now - warned_at >= STALL_SECONDS:
                    warned_at = now
                    log.warning("stall: no symbol finished for {:.0f} s; in flight: {}", quiet,
                                ", ".join(f"{s} ({d:.0f} s)" for s, d in sorted(running.items())) or "none")

        dog = threading.Thread(target=watchdog, name="ca-stall-watchdog", daemon=True)
        dog.start()
        try:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = {pool.submit(tracked, sym): sym for sym in batch}
                for done, future in enumerate(as_completed(futures), 1):
                    result = future.result()
                    with lock:
                        progress["last"] = time.monotonic()
                        handle(result, last, round_failed, retry)
                        counts[result["status"]] += 1
                        counts["new"] += len(result.get("added", []))
                        if done % PROGRESS_EVERY == 0:
                            manifest.flush()
                            elapsed = time.monotonic() - started
                            rate = done / elapsed * 60 if elapsed > 0 else 0.0
                            eta = (len(batch) - done) / rate if rate > 0 else 0.0
                            log.info("refresh progress {}/{}: ok {} skipped {} failed {} new actions {} | elapsed {:.1f} min | "
                                     "{:.0f}/min | ETA {:.0f} min", done, len(batch), counts["ok"], counts["skipped"],
                                     counts["failed"], counts["new"], elapsed / 60, rate, eta)
        finally:
            stop.set()
            dog.join(timeout=5)
        manifest.flush()
        return sorted(round_failed)

    failed = one_pass(symbols, last=RETRY_ROUNDS == 0)
    first_pass_failed = list(failed)
    for n in range(1, RETRY_ROUNDS + 1):
        if not failed:
            break
        log.info("retry round {}/{}: {} failed symbol(s) after {} s: {}", n, RETRY_ROUNDS, len(failed), RETRY_WAIT_SECONDS, failed)
        _retry_wait(RETRY_WAIT_SECONDS)
        failed = one_pass(failed, last=n == RETRY_ROUNDS, retry=True)
    recovered = sorted(set(retried["ok"]))
    vanished = sorted(set(retried["vanished"]))
    log.info("refresh complete: {} symbol(s) gained rows ({} new action(s)); first pass failed {}, recovered {}, vanished {} (file gone "
             "before its retry){}, still failing {} (files untouched): {}", len(gained), sum(len(v) for v in gained.values()),
             len(first_pass_failed), len(recovered), len(vanished), f" {vanished}" if vanished else "", len(failed), failed)
    skipped_with_factor.sort()
    log.info("pre-refresh_from actions NOT added: {} total, by action_type {}; with an adjustment factor: {}",
             sum(skipped_by_type.values()), dict(sorted(skipped_by_type.items())), skipped_with_factor)
    return {"requests": requests_planned, "gained": dict(sorted(gained.items())), "failed": sorted(failed),
            "first_pass_failed": first_pass_failed, "recovered": recovered, "vanished": vanished,
            "skipped_by_type": dict(sorted(skipped_by_type.items())), "skipped_with_factor": skipped_with_factor}


def _iso_date(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a valid YYYY-MM-DD date: {text!r}")


def cli(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Ingest NSE corporate actions (default: new symbols only).")
    parser.add_argument("--refresh-from", type=_iso_date, metavar="YYYY-MM-DD",
                        help="refresh mode: append new actions dated on/after this date to every symbol that already has a file")
    parser.add_argument("--symbols", nargs="+", metavar="SYM",
                        help="with --refresh-from: only these symbols (each must already have a file, else exit 2)")
    args = parser.parse_args(argv)
    if args.symbols and args.refresh_from is None:
        parser.error("--symbols is only valid together with --refresh-from")
    if args.refresh_from is None:
        main()
        return 0
    try:
        _select_symbols(args.symbols)
    except ValueError as exc:
        parser.error(str(exc))
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    sink = log.add(LOG_DIR / f"corporate_actions_refresh_{stamp}.log", level="INFO", encoding="utf-8")      # the scan's own log
    try:
        summary = run_refresh(args.refresh_from, symbols=args.symbols)
    finally:
        log.remove(sink)
    return 1 if summary["failed"] else 0


if __name__ == "__main__":
    sys.exit(cli())