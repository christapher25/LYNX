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
import math
import random
import socket
import ssl
from collections import Counter
import sys
import time
from dataclasses import asdict
from datetime import date
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
import threading
from urllib.parse import urljoin, urlparse

MAX_WORKERS = 4   # each with its own session; total request rate stays similar

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import requests
from requests.adapters import HTTPAdapter
from tenacity import Retrying, retry_if_exception_type, stop_after_attempt

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config
from config import BHAVCOPY_DIR, PROJECT_ROOT
try:
    from corporate_action_parser import parse_subject, adjustment_factor   # run as a script: data/ is on sys.path
except ModuleNotFoundError:
    from data.corporate_action_parser import parse_subject, adjustment_factor   # run as a module / imported by tests
from loguru import logger as log
from urllib3.connection import HTTPConnection, HTTPSConnection
from urllib3.util import parse_url
from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool
from data.corporate_action_parser import _BON, _CHANGE_NAMED
from data.corporate_action_section_c import SECTION_C
from data.ingest_common import get_logger, write_parquet_atomic, Manifest, DayRecord
from data.ist_clock import now_ist, today_ist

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
NSE_HOST = "www.nseindia.in"             # the host every request goes to (warm-up, API, probe DNS); www.nseindia.com 301s here (OWNER AE, 2026-12-15)
NSE_BASE = f"https://{NSE_HOST}"
ALLOWED_HOSTS = frozenset({"www.nseindia.com", "www.nseindia.in"})   # hosts a redirect may lead to: exact match only (OWNER AE)
CERT_CHECKED_HOSTS = frozenset({"www.nseindia.in"})                  # a new TLS connection to these must carry the organisation below
EXPECTED_CERT_ORG = "National Stock Exchange of India Ltd."
MAX_REDIRECT_HOPS = 3                    # same-host redirects followed by hand, all inside the one request deadline
BREAKER_THRESHOLD = 20                   # consecutive connection-class failures (all workers) that trip the breaker
BREAKER_COOLDOWN_S = 300                 # wait before the first probe; later probes wait BREAKER_COOLDOWN_S, then 2 x BREAKER_COOLDOWN_S
BREAKER_JITTER_S = 30                    # up to this much extra on every cooldown
BREAKER_MAX_PROBES = 3                   # failed probes in one trip -> the run stops
BREAKER_MAX_TRIPS = 3                    # the 4th trip stops the run at once, without a probe
PROBE_SYMBOL = "RELIANCE"
EXIT_NSE_UNREACHABLE = 3


class RequestDeadlineError(requests.Timeout):
    """One request took longer than REQUEST_DEADLINE_S of wall clock."""


class HTTPStatusError(ValueError):
    """A non-200 answer. Still a ValueError (callers catch that), with the status kept for the breaker."""

    def __init__(self, status: int):
        super().__init__(f"HTTP {status}")
        self.status = status


class RedirectError(ValueError):
    """A redirect that was not followed: to another host, to a non-https URL, or one chain too long. Counts toward the breaker."""


class BreakerOpen(RuntimeError):
    """The circuit breaker stopped the run: no further request may start."""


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


def check_peer_certificate(cert, host: str) -> None:
    """For a host in CERT_CHECKED_HOSTS: the verified server certificate (getpeercert(): the TLS layer has already validated the chain and the
    name) must carry exactly one subject organizationName and it must be EXPECTED_CERT_ORG. An empty or missing certificate, no organisation
    or another one raises ssl.SSLError (a requests.SSLError, so it counts toward the breaker). Verification is never switched off."""
    if host not in CERT_CHECKED_HOSTS:
        return
    orgs = [value for rdn in (cert or {}).get("subject", ()) for key, value in rdn if key == "organizationName"]
    if orgs != [EXPECTED_CERT_ORG]:
        raise ssl.SSLError(f"certificate of {host} does not carry organizationName {EXPECTED_CERT_ORG!r} (found {orgs or 'none'})")


class _GuardedHTTPSConnection(_GuardMixin, HTTPSConnection):
    def connect(self):
        super().connect()
        try:
            check_peer_certificate(self.sock.getpeercert() if hasattr(self.sock, "getpeercert") else None, self.host)
        except ssl.SSLError:
            _kill_socket(self.sock)
            raise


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


def _reject_odd_characters(text: str) -> None:
    if any(ch == "\\" or ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in text):
        raise RedirectError("redirect target with a backslash, whitespace or control character")


def _check_redirect_target(target: str) -> None:
    """Raise RedirectError unless `target` is https://<an ALLOWED_HOSTS host>[:443]/... as BOTH urllib.parse and urllib3 (the parser requests connects
    with) read it. Anything the two parsers could read differently is refused: a backslash, whitespace or control character, userinfo."""
    _reject_odd_characters(target)
    try:
        stdlib, wire = urlparse(target), parse_url(target)
    except Exception as exc:                                  # noqa: BLE001 - an unparsable target is refused
        raise RedirectError(f"unparsable redirect target ({type(exc).__name__})") from exc
    hosts = {(stdlib.hostname or "").lower(), (wire.host or "").lower()}
    if len(hosts) != 1 or not hosts <= ALLOWED_HOSTS:
        raise RedirectError(f"redirect to another host: {wire.host or stdlib.hostname}")
    if wire.auth is not None or stdlib.username is not None or stdlib.password is not None or "@" in (wire.netloc or ""):
        raise RedirectError(f"redirect target with userinfo")
    if stdlib.scheme != "https" or wire.scheme != "https":
        raise RedirectError(f"redirect to a non-https URL")
    if wire.port not in (None, 443):
        raise RedirectError(f"redirect to port {wire.port}")


def _redirect_location(resp) -> str | None:
    """The Location of a 3xx answer that has one, else None."""
    if getattr(resp, "status_code", 200) not in (301, 302, 303, 307, 308):
        return None
    headers = getattr(resp, "headers", None) or {}
    return headers.get("Location") or headers.get("location")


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
            cur_url, cur_params = url, params
            for hop in range(MAX_REDIRECT_HOPS + 1):
                resp = session.get(cur_url, params=cur_params, headers=headers, timeout=(CONNECT_TIMEOUT_S, READ_TIMEOUT_S),
                                   stream=True, allow_redirects=False)
                location = _redirect_location(resp)
                if location is None:
                    break
                _reject_odd_characters(location)                # before urljoin, which silently drops tabs and newlines
                target = urljoin(cur_url, location)
                getattr(resp, "close", lambda: None)()
                resp = None
                _check_redirect_target(target)
                if hop == MAX_REDIRECT_HOPS:
                    raise RedirectError(f"more than {MAX_REDIRECT_HOPS} redirects")
                cur_url, cur_params = target, None
            if resp.status_code != 200:
                raise HTTPStatusError(resp.status_code)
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
            try:
                session._ca_dead = True                # the per-worker session cache replaces it before that worker's next symbol
            except AttributeError:
                pass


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
        sym: (max(2000, first_seen[sym] - 1), min(_today().year, last_seen[sym] + 1))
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
        _http_get(session, NSE_BASE + "/")
    except (requests.RequestException, ValueError):
        pass   # confirmed in probing: the API responds even when this 403s; a stalled or oversized bootstrap is treated the same
    return session


# --------------------------------------------------------------------------------------------- circuit breaker (R26d)
_getaddrinfo = socket.getaddrinfo        # tests replace these two; the breaker reads them at call time
_BREAKER: "_Breaker | None" = None       # the breaker of the run in progress; None outside a run (then nothing below does anything)
_wtls = threading.local()                # (breaker, generation, session) of this worker thread


def _breaker_sleep(seconds: float) -> None:
    time.sleep(seconds)


def is_connection_class(exc: BaseException) -> bool:
    """A failure that says the network or NSE is unreachable, as opposed to a bad answer: any ConnectionError (SSL, DNS, reset), any
    Timeout (also the request deadline), HTTP 403, 429 or 5xx, and a redirect that was refused. A 200 with a bad body is not."""
    if isinstance(exc, (requests.ConnectionError, requests.Timeout, RedirectError, requests.exceptions.ChunkedEncodingError,
                        requests.exceptions.ContentDecodingError)):
        return True
    return isinstance(exc, HTTPStatusError) and (exc.status in (403, 429) or exc.status >= 500)


class _Breaker:
    """One counter of consecutive connection-class failures for the whole run (every worker, under one lock). At BREAKER_THRESHOLD it
    trips: workers block at the gate before their next request, every worker session is discarded, and after a cooldown a probe (DNS,
    a fresh bootstrap, one API request for PROBE_SYMBOL) decides: pass -> resume with new sessions; BREAKER_MAX_PROBES failed probes, or a
    4th trip, -> the run stops (`stopped`) and every waiting or later request raises BreakerOpen."""

    def __init__(self):
        self.lock = threading.Lock()
        self.gate = threading.Event()
        self.gate.set()
        self.count = 0
        self.tripping = False
        self.stopped = False
        self.generation = 0
        self.trips = 0
        self.probes = 0
        self.reason: str | None = None
        self.last_error: str | None = None
        self.last_probe_dns_failed = False
        self.sessions: list = []
        self.on_stop: list = []
        self.started = time.monotonic()

    def register(self, session) -> None:
        with self.lock:
            self.sessions.append(session)

    def before_request(self) -> None:
        """Block while the breaker is open for a probe; raise BreakerOpen once the run is stopped."""
        while True:
            if self.stopped:
                raise BreakerOpen("circuit breaker open: NSE unreachable")
            if self.gate.wait(1.0):
                if self.stopped:
                    raise BreakerOpen("circuit breaker open: NSE unreachable")
                return

    def record_success(self) -> None:
        with self.lock:
            if not self.tripping and not self.stopped:
                self.count = 0

    def record_failure(self, exc: BaseException) -> None:
        with self.lock:
            if self.stopped or self.tripping:      # in-flight requests that fail while the breaker is open change nothing
                return
            self.count += 1
            self.last_error = type(exc).__name__
            if self.count < BREAKER_THRESHOLD:
                return
            self.tripping = True
            self.gate.clear()
            self.trips += 1
            over = self.trips > BREAKER_MAX_TRIPS
            old, self.sessions = self.sessions, []
            self.generation += 1
        log.warning("circuit breaker TRIPPED (trip {}): {} consecutive connection failures, last {}", self.trips, BREAKER_THRESHOLD,
                    self.last_error)
        for session in old:
            try:
                session.close()
            except Exception:                      # noqa: BLE001 - discarding; a close error changes nothing
                pass
        try:
            if over:
                log.error("circuit breaker: trip {} exceeds the {} allowed; stopping without a probe", self.trips, BREAKER_MAX_TRIPS)
                self.stop()
                return
            for i in range(BREAKER_MAX_PROBES):
                wait = BREAKER_COOLDOWN_S * (2 if i >= 2 else 1) + random.uniform(0, BREAKER_JITTER_S)
                log.warning("circuit breaker open: probe {}/{} after {:.0f} s", i + 1, BREAKER_MAX_PROBES, wait)
                _breaker_sleep(wait)
                self.probes += 1
                if self._probe():
                    with self.lock:
                        self.count = 0
                        self.tripping = False
                        self.generation += 1
                        self.gate.set()
                    log.info("circuit breaker closed after probe")
                    return
            self.stop()
        except BaseException:                      # a surprise in the trip path must never leave the other workers blocked at the gate
            self.stop()
            raise

    def _probe(self) -> bool:
        self.last_probe_dns_failed = False
        try:
            _getaddrinfo(NSE_HOST, 443)
        except Exception as exc:                   # noqa: BLE001 - any resolver failure is a DNS failure
            self.last_probe_dns_failed = True
            self.last_error = type(exc).__name__
            log.warning("breaker probe: DNS for {} failed ({})", NSE_HOST, type(exc).__name__)
            return False
        try:
            session = get_session()                # a fresh session: new cookies from the homepage
            body = _http_get(session, NSE_BASE + "/api/corporates-corporateActions",
                             params={"index": "equities", "symbol": PROBE_SYMBOL, "from_date": f"01-01-{_today().year}",
                                     "to_date": f"31-12-{_today().year}"},
                             headers={"Referer": NSE_BASE + "/companies-listing/corporate-filings-actions"})
            ok = isinstance(json.loads(body), list)
        except Exception as exc:                   # noqa: BLE001 - any failure of the probe is a failed probe
            self.last_error = type(exc).__name__
            log.warning("breaker probe failed: {}: {}", type(exc).__name__, str(exc)[:200])
            return False
        if not ok:
            log.warning("breaker probe failed: unexpected answer shape")
        return ok

    def stop(self) -> None:
        with self.lock:
            self.stopped = True
            self.tripping = False
            self.reason = "dns" if self.last_probe_dns_failed else "refused"
            self.gate.set()
            hooks = list(self.on_stop)
        for hook in hooks:
            hook()


def _start_breaker() -> "_Breaker":
    global _BREAKER
    _BREAKER = _Breaker()
    return _BREAKER


def _end_breaker() -> None:
    global _BREAKER
    _BREAKER = None
    _wtls.entry = None


def _gate() -> None:
    if _BREAKER is not None:
        _BREAKER.before_request()


def _worker_session():
    """The session of this worker thread: created once (one homepage bootstrap), reused for every symbol, rebuilt after a breaker trip
    or after a deadline kill closed it. Outside a run there is no breaker and no cache: a fresh get_session() each call."""
    breaker = _BREAKER
    if breaker is None:
        return get_session()
    breaker.before_request()
    entry = getattr(_wtls, "entry", None)
    if entry and entry[0] is breaker and entry[1] == breaker.generation and not getattr(entry[2], "_ca_dead", False):
        return entry[2]
    generation = breaker.generation
    session = get_session()
    breaker.register(session)
    _wtls.entry = (breaker, generation, session)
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
    url = NSE_BASE + "/api/corporates-corporateActions"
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
            _gate()
            _rate_limit()
            try:
                body = _http_get(session, url, params=params,
                                 headers={"Referer": NSE_BASE + "/companies-listing/corporate-filings-actions"})
            except Exception as exc:                   # noqa: BLE001 - classified, then re-raised unchanged
                if _BREAKER is not None and is_connection_class(exc):
                    _BREAKER.record_failure(exc)
                raise
            if _BREAKER is not None:
                _BREAKER.record_success()              # an HTTP 200 resets the count, whatever its body holds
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
    return today_ist()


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

    try:
        session = _worker_session()
        df = ingest_symbol(session, symbol, sym_start, sym_end)
    except BreakerOpen:
        return {"symbol": symbol, "status": "not_attempted"}
    except Exception as e:                               # noqa: BLE001
        return {"symbol": symbol, "status": "failed", "error": str(e)[:300]}

    if df.empty:
        return {"symbol": symbol, "status": "empty"}

    write_parquet_atomic(df, out_path)
    unparseable = int((df["parse_confidence"] == "failed").sum())
    return {"symbol": symbol, "status": "ok", "rows": len(df), "unparseable": unparseable}


def main(start_year: int = 2000, end_year: int | None = None) -> int:
    """Full (bootstrap) scan. Returns 0, or EXIT_NSE_UNREACHABLE when the circuit breaker stopped the run.

    A full ingest REWRITES each file from what NSE says today, so the refresh's refusal of a second factor does not apply
    here (CA-FOLLOW-UP, question 2); the history guard would show a change."""
    if end_year is None:
        end_year = _today().year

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

    breaker = _start_breaker()
    failed_n = not_attempted = 0
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = {}
        breaker.on_stop.append(lambda: [f.cancel() for f in list(futures)])
        for sym, (lo, hi) in universe.items():
            futures[pool.submit(process_symbol, sym, lo, hi)] = sym
        if breaker.stopped:
            for f in futures:
                f.cancel()

        for future in as_completed(futures):
            if future.cancelled():
                not_attempted += 1
                continue
            result = future.result()
            if result["status"] == "not_attempted":
                not_attempted += 1
                continue
            completed += 1
            failed_n += result["status"] == "failed"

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
    try:
        if breaker.stopped:
            _log_breaker_stop(breaker, ok=completed - failed_n, failed=failed_n, not_attempted=not_attempted, started=started)
            return EXIT_NSE_UNREACHABLE
    finally:
        _end_breaker()
    logger.info(
        f"Complete. {total_actions:,} actions across {len(universe)} symbols. "
        f"{flagged_unparseable} flagged for manual review."
    )
    return 0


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


def _names_both(subject) -> bool:
    """The notice names a bonus AND a face-value change, readable or not."""
    text = str(subject)
    return bool(("bonus" in text.lower() or _BON.search(text)) and (_CHANGE_NAMED.search(text) or "consolidat" in text.lower()))


def _second_factor(symbol: str, row, stored: list) -> str | None:
    """Why this new factor-bearing row must not be appended beside `stored`, the factor rows [(type, factor, subject)] of its ex_date."""
    day = str(row.ex_date)[:10]
    if (symbol, day) in SECTION_C:
        return "the line is on CA-COMBINED section C"
    if any(t == row.action_type for t, _, _ in stored):
        return "a stored row of this ex date and type carries another factor"
    if any(_names_both(subject) for _, _, subject in stored):
        return "a stored row of this ex date already holds a bonus and a face-value change"
    if stored and _names_both(row.raw_subject):
        return "the notice holds a bonus and a face-value change, and a factor of this ex date is stored"
    return None


def _refusal(symbol: str, row, stored: list, reason: str) -> dict:
    return {"symbol": symbol, "ex_date": str(row.ex_date)[:10], "action_type": row.action_type, "factor": float(row.adjustment_factor),
            "subject": str(row.raw_subject), "stored": [[t, f, str(subject)] for t, f, subject in stored], "reason": reason}


def outstanding_refusals() -> list[dict]:
    """Every entry not cleared, acknowledged ones included. A refused notice may be a REAL action: its price then stays unadjusted."""
    path = Path(config.CORP_ACTIONS_REFUSED_PATH)
    entries = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    keys = {"symbol", "ex_date", "action_type", "factor", "subject", "stored", "reason"}
    if not isinstance(entries, list) or not all(isinstance(r, dict) and keys <= r.keys() for r in entries):
        raise ValueError(f"{path} is not a list of refusals")
    return entries


def _save_refusals(entries: list[dict]) -> None:
    path = Path(config.CORP_ACTIONS_REFUSED_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(entries, indent=1), encoding="utf-8")
    tmp.replace(path)


def _factor_rows(symbol: str, day: str) -> list | None:
    """[type, factor, subject] of the stored rows of that date that carry a factor; None when the file cannot be read."""
    try:
        t = pd.read_parquet(OUTPUT_DIR / f"{symbol}.parquet", columns=["ex_date", "action_type", "adjustment_factor", "raw_subject"])
    except (OSError, ValueError, KeyError):
        return None
    t = t[(t["ex_date"].astype(str).str[:10] == day) & t["adjustment_factor"].notna()]
    return [[r.action_type, float(r.adjustment_factor), str(r.raw_subject)] for r in t.itertuples()]


def _stored_gives(entry: dict) -> bool:
    """The stored rows of that date CHANGED since the refusal and now give the notice's factor: one row of its type, or all of them together.
    An unchanged row that already carried an equal factor (the bonus half of a legacy combined row) says nothing about the refused notice."""
    rows = _factor_rows(entry["symbol"], entry["ex_date"])
    pairs = lambda stored: sorted((t, f) for t, f, _ in stored)          # noqa: E731  (a reworded subject is not a change)
    if not rows or pairs(rows) == pairs(entry["stored"]):
        return False
    given = [f for t, f, _ in rows if t == entry["action_type"]] + [math.prod(f for _, f, _ in rows)]
    return any(math.isclose(f, entry["factor"], rel_tol=1e-9) for f in given)


def _update_refusals(seen: dict, refresh_from: date, found: list[dict]) -> list[dict]:
    """An entry is cleared only when a fetch that covers its date no longer holds the notice, or the stored rows now give its factor. A window
    that has moved past the date, and a fetch that failed or came back empty (for the symbol, or for the entry's year), clear nothing.
    `seen`: {symbol: {(ex_date, subject)}} of this run's fetches. An acknowledged entry is kept, with its reason."""
    ident = lambda r: (r["symbol"], r["ex_date"], r["subject"])          # noqa: E731
    try:
        entries = {ident(r): r for r in outstanding_refusals()}
    except (OSError, ValueError) as exc:             # never fails the refresh; never overwritten: the file may hold history
        log.warning("refused corporate actions: {} cannot be read ({}) and is left as it is; only this run's refusals are stated",
                    config.CORP_ACTIONS_REFUSED_PATH, type(exc).__name__)
        return found
    for key, entry in list(entries.items()):
        symbol, day, subject = key
        if entry.get("acknowledged"):
            continue
        notices = seen.get(symbol, set())
        covered = day >= refresh_from.isoformat() and any(d[:4] == day[:4] for d, _ in notices)
        if _stored_gives(entry) or (covered and (day, subject) not in notices):
            del entries[key]
    for r in found:
        old = entries.get(ident(r))
        if old is None or old["factor"] != r["factor"]:              # another factor is a new question: an acknowledgement does not carry over
            held = _factor_rows(r["symbol"], r["ex_date"])     # as written by this run: what a later change is measured from
            entries[ident(r)] = r if held is None else r | {"stored": held}
    out = sorted(entries.values(), key=lambda r: (r["symbol"], r["ex_date"], r["subject"]))
    if out or Path(config.CORP_ACTIONS_REFUSED_PATH).exists():
        try:
            _save_refusals(out)
        except OSError as exc:                                    # never fails the refresh: its files are already written
            log.warning("refused corporate actions: {} cannot be written ({}); the {} entr(ies) are stated but not saved",
                        config.CORP_ACTIONS_REFUSED_PATH, type(exc).__name__, len(out))
    return out


def acknowledge(symbol: str, ex_date: str, reason: str) -> int:
    """LEAD's acknowledgement: the open entries of (symbol, ex_date) stop being counted; they stay in the file with the reason."""
    if not reason.strip():
        raise ValueError("an acknowledgement needs a reason")
    entries = outstanding_refusals()
    hit = [r for r in entries if r["symbol"] == symbol and r["ex_date"] == ex_date and not r.get("acknowledged")]
    if not hit:
        raise ValueError(f"no open refusal for {symbol} {ex_date}")
    for r in hit:
        r["acknowledged"] = {"reason": reason.strip(), "at": now_ist().isoformat()}
    _save_refusals(entries)
    return len(hit)


def refusal_lines(refused: list[dict]) -> list[str]:
    refused = [r for r in refused if not r.get("acknowledged")]
    lines = [f"REFUSED corporate actions: {len(refused)}"]
    for r in refused:
        held = ", ".join(f"{t} {f:g}" for t, f, _ in r["stored"]) or "none"
        lines.append(f"  {r['symbol']} {r['ex_date']}: stored {held} | notice {r['action_type']} {r['factor']:g} ({r['reason']})")
    return lines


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
    (NSE reworded the subject; appending would double-adjust prices). With ANOTHER factor it is refused and reported ("refused" in the
    result) when it would add a second factor: see _second_factor; two new factors of one date and type are both refused. (2) an existing row dated >= refresh_from that does not
    reappear in the fetch only logs a WARNING (an empty 200 or rate limit), it does not fail the symbol."""
    path = OUTPUT_DIR / f"{symbol}.parquet"
    if not path.exists():
        return {"symbol": symbol, "status": "skipped"}
    try:
        existing = pd.read_parquet(path)
        fetched = ingest_symbol(_worker_session(), symbol, refresh_from.year, end_year, raise_on_fetch_error=True)
    except BreakerOpen:
        return {"symbol": symbol, "status": "not_attempted"}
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
        return {"symbol": symbol, "status": "ok", "added": []}                  # no "seen": an empty answer clears nothing

    seen = {(str(r.ex_date)[:10], str(r.raw_subject)) for r in fetched.itertuples()}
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

    existing_by_sem, stored_factors = {}, {}
    for r in existing.itertuples():
        existing_by_sem.setdefault(_semantic_key(r.ex_date, r.action_type, r.adjustment_factor), r.raw_subject)
        if not pd.isna(r.adjustment_factor):
            stored_factors.setdefault(str(r.ex_date)[:10], []).append((r.action_type, float(r.adjustment_factor), r.raw_subject))
    keep, candidates, refused = [], {}, []
    for r in in_range.itertuples():
        sem = _semantic_key(r.ex_date, r.action_type, r.adjustment_factor)
        if sem[2] is None:
            keep.append(r.Index)
        elif sem in existing_by_sem:
            log.warning("{}: possible reworded duplicate NOT added (same ex_date/type/factor {}): existing {!r} vs fetched {!r}",
                        symbol, sem, existing_by_sem[sem], r.raw_subject)
        else:
            stored = stored_factors.get(sem[0], [])
            reason = _second_factor(symbol, r, stored)
            if reason:
                refused.append(_refusal(symbol, r, stored, reason))
            else:
                existing_by_sem[sem] = r.raw_subject           # a later reworded copy inside the same fetch is shadowed
                candidates.setdefault(sem[0], []).append(r)
    for rows in candidates.values():                          # the new rows of one date among themselves: never guess which
        types = [r.action_type for r in rows]
        clash = len(rows) > 1 and any(_names_both(r.raw_subject) for r in rows)
        for r in rows:
            if clash or types.count(r.action_type) > 1:
                refused.append(_refusal(symbol, r, [], "two new notices of this ex date would give two factors"))
            else:
                keep.append(r.Index)
    added = in_range.loc[sorted(keep, key=list(in_range.index).index)]          # fetch order, as before
    if added.empty:
        return {"symbol": symbol, "status": "ok", "added": [], "skipped": skipped, "refused": refused, "seen": seen}

    try:
        merged = pd.concat([existing, added[list(existing.columns)]], ignore_index=True)
        merged = merged.sort_values("ex_date", kind="stable").reset_index(drop=True)
        # keep each column's stored Arrow type (concat/inference would drift it)
        write_parquet_atomic(_ArrowTableWriter(_table_with_stored_schema(merged, pq.read_schema(path), added)), path)
    except Exception as e:                                       # noqa: BLE001
        return {"symbol": symbol, "status": "failed", "error": f"write failed: {e}"[:300]}
    return {"symbol": symbol, "status": "ok", "skipped": skipped, "refused": refused, "seen": seen,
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
    breaker = _start_breaker()
    run_started = time.monotonic()
    last_errors: dict[str, str] = {}
    pass_counts: Counter = Counter()
    gained: dict[str, list] = {}
    skipped_by_type: Counter = Counter()
    skipped_with_factor: list[tuple] = []
    refused: list[dict] = []
    seen: dict = {}                        # symbol -> the notices its fetch held
    retried = {"ok": [], "vanished": []}   # R21-6: outcome of the symbols retried; only `ok` counts as recovered

    def handle(result: dict, last: bool, round_failed: list[str], retry: bool = False) -> None:
        """One symbol's result, the same in every round. A failure is recorded `failed` in the manifest only in the last round."""
        if retry and result["status"] in ("ok", "skipped"):
            retried["ok" if result["status"] == "ok" else "vanished"].append(result["symbol"])
            if result["status"] == "skipped":
                log.warning("{}: its file is gone; skipped in the retry round (not recovered)", result["symbol"])
        if result["status"] == "failed":
            round_failed.append(result["symbol"])
            last_errors[result["symbol"]] = result["error"]
            if last:
                manifest.add(DayRecord(result["symbol"], "failed", format_era="refresh", error=result["error"]))
                log.warning("{}: refresh FAILED, file untouched: {}", result["symbol"], result["error"])
            else:
                log.warning("{}: refresh failed, file untouched, will retry: {}", result["symbol"], result["error"])
        elif result["status"] == "ok":
            manifest.add(DayRecord(result["symbol"], "ok", rows=len(result["added"]), format_era="refresh"))
            if "seen" in result:
                seen[result["symbol"]] = result["seen"]
                refused.extend(result["refused"])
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
            if breaker.stopped:
                return {"symbol": sym, "status": "not_attempted"}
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
                futures = {}
                breaker.on_stop.append(lambda: [f.cancel() for f in list(futures)])     # a stopped run starts nothing more
                for sym in batch:
                    futures[pool.submit(tracked, sym)] = sym
                if breaker.stopped:
                    for f in futures:
                        f.cancel()
                for done, future in enumerate(as_completed(futures), 1):
                    if future.cancelled():
                        counts["not_attempted"] += 1
                        continue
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
            breaker.on_stop.clear()
        pass_counts.clear()
        pass_counts.update(counts)
        manifest.flush()
        return sorted(round_failed)

    def stop_pending(failed_syms: list[str], was_last: bool) -> None:
        """The breaker stopped the run: the retry rounds are skipped, so the symbols that failed are final; record them as failed now."""
        if not was_last:
            for sym in failed_syms:
                manifest.add(DayRecord(sym, "failed", format_era="refresh", error=last_errors.get(sym, "")))
        manifest.flush()

    try:
        failed = one_pass(symbols, last=RETRY_ROUNDS == 0)
        first_counts = Counter(pass_counts)
        first_pass_failed = list(failed)
        if breaker.stopped:
            stop_pending(failed, RETRY_ROUNDS == 0)
        for n in range(1, RETRY_ROUNDS + 1):
            if not failed or breaker.stopped:
                break
            log.info("retry round {}/{}: {} failed symbol(s) after {} s: {}", n, RETRY_ROUNDS, len(failed), RETRY_WAIT_SECONDS, failed)
            _retry_wait(RETRY_WAIT_SECONDS)
            failed = one_pass(failed, last=n == RETRY_ROUNDS, retry=True)
            if breaker.stopped:
                stop_pending(failed, n == RETRY_ROUNDS)
        recovered = sorted(set(retried["ok"]))
        vanished = sorted(set(retried["vanished"]))
        log.info("refresh complete: {} symbol(s) gained rows ({} new action(s)); first pass failed {}, recovered {}, vanished {} (file gone "
                 "before its retry){}, still failing {} (files untouched): {}", len(gained), sum(len(v) for v in gained.values()),
                 len(first_pass_failed), len(recovered), len(vanished), f" {vanished}" if vanished else "", len(failed), failed)
        skipped_with_factor.sort()
        log.info("pre-refresh_from actions NOT added: {} total, by action_type {}; with an adjustment factor: {}",
                 sum(skipped_by_type.values()), dict(sorted(skipped_by_type.items())), skipped_with_factor)
        summary = {"requests": requests_planned, "gained": dict(sorted(gained.items())), "failed": sorted(failed),
                   "first_pass_failed": first_pass_failed, "recovered": recovered, "vanished": vanished,
                   "skipped_by_type": dict(sorted(skipped_by_type.items())), "skipped_with_factor": skipped_with_factor,
                   "breaker_open": breaker.stopped}
        summary["refused"] = [r for r in _update_refusals(seen, refresh_from, refused) if not r.get("acknowledged")]
        for line in refusal_lines(summary["refused"]):
            (log.warning if summary["refused"] else log.info)(line)
        if breaker.stopped:
            summary["breaker"] = _log_breaker_stop(breaker, ok=first_counts["ok"] + first_counts["skipped"],
                                                   failed=len(first_pass_failed), not_attempted=first_counts["not_attempted"],
                                                   started=run_started)
        return summary
    finally:
        _end_breaker()


def _log_breaker_stop(breaker: "_Breaker", *, ok: int, failed: int, not_attempted: int, started: float) -> dict:
    info = {"reason": breaker.reason, "last_error": breaker.last_error, "trips": breaker.trips, "probes": breaker.probes, "ok": ok,
            "failed": failed, "not_attempted": not_attempted, "elapsed_min": round((time.monotonic() - started) / 60, 1)}
    log.error("BREAKER OPEN, NSE unreachable: reason {reason}, last error {last_error}, trips {trips}, probes {probes}, symbols ok {ok}, "
              "failed {failed}, not attempted {not_attempted}, elapsed {elapsed_min} min; retry rounds skipped, files of symbols not "
              "attempted untouched", **info)
    return info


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
    parser.add_argument("--acknowledge", nargs=2, metavar=("SYMBOL", "EX_DATE"), help="LEAD: stop counting a refused notice (needs --reason)")
    parser.add_argument("--reason", help="with --acknowledge: why")
    args = parser.parse_args(argv)
    if args.acknowledge or args.reason:
        if not args.acknowledge or args.refresh_from is not None:
            parser.error("--acknowledge SYMBOL EX_DATE --reason TEXT stands alone")
        try:
            n = acknowledge(*args.acknowledge, args.reason or "")
        except ValueError as exc:
            parser.error(str(exc))
        print(f"acknowledged {n} refused notice(s)")
        return 0
    if args.symbols and args.refresh_from is None:
        parser.error("--symbols is only valid together with --refresh-from")
    if args.refresh_from is None:
        return main() or 0
    try:
        _select_symbols(args.symbols)
    except ValueError as exc:
        parser.error(str(exc))
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    stamp = now_ist().strftime("%Y%m%d_%H%M%S")
    sink = log.add(LOG_DIR / f"corporate_actions_refresh_{stamp}.log", level="INFO", encoding="utf-8")      # the scan's own log
    try:
        summary = run_refresh(args.refresh_from, symbols=args.symbols)
    finally:
        log.remove(sink)
    print("\n".join(refusal_lines(summary["refused"])), flush=True)             # the last lines of the step
    if summary.get("breaker_open"):
        return EXIT_NSE_UNREACHABLE
    return 1 if summary["failed"] else 0


if __name__ == "__main__":
    sys.exit(cli())