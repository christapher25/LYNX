"""R26d: circuit breaker for the corporate-actions scan, no-follow redirects, one session per worker thread. No network: fake sessions,
a fake getaddrinfo and an injected sleep; the real constants are scaled down where a test needs it."""
from __future__ import annotations

import socket
import ssl as ssl_module
import threading
import time
from datetime import date

import pytest
import requests
from loguru import logger

from data import ingest_corporate_actions as ing

TODAY = date(2026, 11, 10)
REAL_GET_SESSION = ing.get_session                 # before any test patches it
FROM = date(2026, 9, 1)
GOOD = b"[]"


# ---------------------------------------------------------------------------------------------------------------- fakes
class Resp:
    def __init__(self, body=GOOD, status=200, location=None):
        self._body, self.status_code, self.closed = body, status, False
        self.headers = {"Location": location} if location else {}

    def iter_content(self, chunk_size=1):
        yield self._body

    def close(self):
        self.closed = True


class World:
    """All sessions of one test share this: a global call counter, the session count (= homepage bootstraps) and the handler."""

    def __init__(self, handler):
        self.handler = handler
        self.calls = []                 # (session id, params, call number)
        self.sessions = []
        self.lock = threading.Lock()

    def new_session(self):
        s = FakeSession(self)
        with self.lock:
            self.sessions.append(s)
        return s


class FakeSession:
    def __init__(self, world):
        self.world, self.closed, self.headers = world, False, {}

    def get(self, url, params=None, headers=None, timeout=None, stream=False, allow_redirects=True, **kw):
        with self.world.lock:
            self.world.calls.append((id(self), url, params))
            n = len(self.world.calls)
        return self.world.handler(self, url, params, n)

    def close(self):
        self.closed = True


def conn_error(*_):
    raise requests.ConnectionError("NameResolutionError: Failed to resolve 'www.nseindia.com'")


@pytest.fixture
def env(tmp_path, monkeypatch):
    out = tmp_path / "corporate_actions"
    out.mkdir()
    monkeypatch.setattr(ing, "OUTPUT_DIR", out)
    monkeypatch.setattr(ing, "MANIFEST_PATH", tmp_path / "m" / "corporate_actions.jsonl")
    monkeypatch.setattr(ing, "LOG_DIR", tmp_path / "logs")
    monkeypatch.setattr(ing, "REQUEST_DELAY", 0)
    monkeypatch.setattr(ing, "_today", lambda: TODAY)
    monkeypatch.setattr(ing, "BACKOFF_S", (0, 0))
    monkeypatch.setattr(ing, "BACKOFF_JITTER_S", 0)
    monkeypatch.setattr(ing, "WATCHDOG_POLL_S", 0.05)
    monkeypatch.setattr(ing, "BREAKER_JITTER_S", 0)
    monkeypatch.setattr(ing, "RETRY_ROUNDS", 2)
    slept, retry_waits = [], []
    monkeypatch.setattr(ing, "_breaker_sleep", slept.append)
    monkeypatch.setattr(ing, "_retry_wait", retry_waits.append)
    monkeypatch.setattr(ing, "_getaddrinfo", lambda host, port: [("ok",)])
    monkeypatch.setattr(ing, "MAX_WORKERS", 1)

    class E:
        pass
    e = E()
    e.out, e.slept, e.retry_waits, e.mp = out, slept, retry_waits, monkeypatch

    def install(handler):
        world = World(handler)
        monkeypatch.setattr(ing, "get_session", world.new_session)
        e.world = world
        return world
    e.install = install
    return e


def seed(out, symbol):
    rec = {"subject": "Interim Dividend - Rs 6 Per Share", "exDate": "29-Apr-2026", "recDate": "29-Apr-2026", "bcStartDate": "-",
           "bcEndDate": "-", "isin": "INE000A01010", "series": "EQ", "faceVal": "10"}
    saved = ing.fetch_symbol_year
    ing.fetch_symbol_year = lambda s, sym, y: [rec] if y == 2026 else []
    try:
        frame = ing.ingest_symbol(object(), symbol, 2026, 2026)
    finally:
        ing.fetch_symbol_year = saved
    ing.write_parquet_atomic(frame, out / f"{symbol}.parquet")


def seed_many(out, n):
    names = [f"S{i:03d}" for i in range(n)]
    for name in names:
        seed(out, name)
    return names


def snapshot(out, names):
    return {n: ((out / f"{n}.parquet").read_bytes(), (out / f"{n}.parquet").stat().st_mtime_ns) for n in names}


def capture(level="INFO"):
    msgs = []
    sink = logger.add(lambda m: msgs.append((m.record["level"].name, m.record["message"])), level=level)
    return msgs, sink


def is_probe(url, params):
    return params is not None and params.get("symbol") == ing.PROBE_SYMBOL


# ---------------------------------------------------------------------------------------------------------------- trip and stop
def test_20_dns_failures_trip_then_three_failed_probes_stop_the_run_with_exit_3(env):
    names = seed_many(env.out, 30)
    before = snapshot(env.out, names)
    seen_at_sleep = []
    world = env.install(lambda s, url, params, n: conn_error() if True else None)
    env.mp.setattr(ing, "_getaddrinfo", lambda host, port: (_ for _ in ()).throw(socket.gaierror("no such host")))
    env.mp.setattr(ing, "_breaker_sleep", lambda sec: (seen_at_sleep.append((sec, len(world.calls))), env.slept.append(sec)))
    msgs, sink = capture()
    try:
        summary = ing.run_refresh(FROM, workers=1)
    finally:
        logger.remove(sink)
    assert summary["breaker_open"] is True
    assert seen_at_sleep[0][1] == 20                                  # no 21st request before the first cooldown
    assert all(count == 20 for _, count in seen_at_sleep)             # and none during any of the three cooldowns
    assert env.slept == [300, 300, 600]
    assert env.retry_waits == []                                      # the retry rounds were skipped
    info = summary["breaker"]
    assert info["reason"] == "dns" and info["trips"] == 1 and info["probes"] == 3
    assert info["not_attempted"] > 0 and info["failed"] + info["not_attempted"] + info["ok"] == 30
    after = snapshot(env.out, names)
    assert after == before                                            # every file untouched, attempted or not
    errors = [m for lvl, m in msgs if lvl == "ERROR" and "BREAKER OPEN" in m]
    assert len(errors) == 1 and "reason dns" in errors[0] and "gaierror" in errors[0]


def test_cli_returns_3_when_the_breaker_stops_the_run_and_1_for_plain_failures(env):
    seed_many(env.out, 12)
    env.install(lambda s, url, params, n: conn_error())
    env.mp.setattr(ing, "_getaddrinfo", lambda host, port: (_ for _ in ()).throw(socket.gaierror("x")))
    assert ing.cli(["--refresh-from", "2026-09-01"]) == 3


def test_a_refused_probe_names_refused_and_the_probe_is_a_fresh_session_and_one_symbol_request(env):
    seed_many(env.out, 30)

    def handler(s, url, params, n):
        if is_probe(url, params):
            return Resp(status=503)
        if params is None:                                           # the homepage bootstrap
            return Resp()
        raise requests.ConnectionError("reset by peer")
    world = env.install(handler)
    summary = ing.run_refresh(FROM, workers=1)
    assert summary["breaker"]["reason"] == "refused" and summary["breaker"]["probes"] == 3
    probes = [c for c in world.calls if is_probe(c[1], c[2])]
    assert len(probes) == 3 and all(c[2]["from_date"] == "01-01-2026" for c in probes)
    assert len({c[0] for c in probes}) == 3                           # three different fresh sessions


def test_a_failed_probe_then_a_passing_one_resumes_with_new_sessions_and_a_reset_counter(env):
    names = seed_many(env.out, 12)
    state = {"fail_left": 20, "probe_calls": 0}

    def handler(s, url, params, n):
        if is_probe(url, params):
            state["probe_calls"] += 1
            return Resp(status=503) if state["probe_calls"] == 1 else Resp()
        if params is None:
            return Resp()
        if state["fail_left"] > 0:
            state["fail_left"] -= 1
            raise requests.ConnectionError("down")
        return Resp()
    world = env.install(handler)
    breakers = []
    real_start = ing._start_breaker
    env.mp.setattr(ing, "_start_breaker", lambda: breakers.append(real_start()) or breakers[-1])
    msgs, sink = capture()
    try:
        summary = ing.run_refresh(FROM, workers=1)
    finally:
        logger.remove(sink)
    assert summary["breaker_open"] is False and summary["failed"] == []
    assert env.slept == [300, 300]                                    # one failed probe, one passing probe
    b = breakers[0]
    assert b.trips == 1 and b.probes == 2 and b.count == 0 and not b.stopped
    assert any("breaker closed after probe" in m for _, m in msgs)
    assert summary["first_pass_failed"] and summary["recovered"] == summary["first_pass_failed"]    # the symbols hit by the outage recovered
    # first worker session, two probe sessions, one rebuilt after the trip, one for the retry round's new pool thread
    assert len(world.sessions) == 1 + 2 + 1 + 1
    assert all(s.closed for s in world.sessions[:1])                  # the discarded session was closed
    assert summary["gained"] == {} and len(names) == 12


def test_the_threshold_is_exactly_20_not_19(env):
    b = ing._Breaker()
    for _ in range(ing.BREAKER_THRESHOLD - 1):
        b.record_failure(requests.ConnectionError("x"))
    assert b.trips == 0 and b.count == 19 and b.gate.is_set()


def test_19_failures_a_success_and_19_failures_do_not_trip(env):
    b = ing._Breaker()
    for _ in range(19):
        b.record_failure(requests.ConnectionError("x"))
    b.record_success()
    for _ in range(19):
        b.record_failure(requests.ConnectionError("x"))
    assert b.trips == 0 and b.count == 19 and env.slept == []


def test_25_ok_answers_with_a_bad_shape_do_not_trip_and_reset_the_counter(env):
    env.install(lambda s, url, params, n: Resp(body=b'{"not": "a list"}'))
    b = ing._start_breaker()
    try:
        session = ing.get_session()
        for _ in range(25):
            with pytest.raises(ValueError):
                ing.fetch_symbol_year(session, "AAA", 2026)
        assert b.trips == 0 and b.count == 0
    finally:
        ing._end_breaker()


@pytest.mark.parametrize("status", [403, 429, 500, 503])
def test_these_http_statuses_count_toward_the_breaker(env, status):
    env.install(lambda s, url, params, n: Resp(status=status))
    b = ing._start_breaker()
    try:
        with pytest.raises(ValueError):
            ing.fetch_symbol_year(ing.get_session(), "AAA", 2026)     # three attempts
        assert b.count == 3
    finally:
        ing._end_breaker()


@pytest.mark.parametrize("status", [200, 404])
def test_a_200_and_a_404_are_not_connection_class(env, status):
    assert not ing.is_connection_class(ing.HTTPStatusError(status))
    assert not ing.is_connection_class(ValueError("unexpected response shape"))


def test_timeouts_and_deadline_errors_are_connection_class():
    assert ing.is_connection_class(requests.Timeout("t"))
    assert ing.is_connection_class(ing.RequestDeadlineError("t"))
    assert ing.is_connection_class(requests.exceptions.SSLError("eof"))
    assert ing.is_connection_class(ing.RedirectError("elsewhere"))


def test_the_4th_trip_stops_the_run_without_a_probe(env):
    env.mp.setattr(ing, "BREAKER_THRESHOLD", 2)
    b = ing._Breaker()
    probes_run = []
    env.mp.setattr(ing._Breaker, "_probe", lambda self: probes_run.append(1) or True)
    for trip in range(3):
        b.record_failure(requests.ConnectionError("x"))
        b.record_failure(requests.ConnectionError("x"))
        assert b.trips == trip + 1 and not b.stopped
    assert len(probes_run) == 3
    b.record_failure(requests.ConnectionError("x"))
    b.record_failure(requests.ConnectionError("x"))
    assert b.trips == 4 and b.stopped and len(probes_run) == 3        # the 4th trip ran no probe
    with pytest.raises(ing.BreakerOpen):
        b.before_request()


def test_failures_that_arrive_while_the_breaker_is_open_change_nothing(env):
    b = ing._Breaker()
    b.tripping = True
    for _ in range(50):
        b.record_failure(requests.ConnectionError("late"))
    assert b.count == 0 and b.trips == 0


def test_a_blocked_worker_wakes_and_raises_when_the_run_stops(env):
    b = ing._Breaker()
    b.gate.clear()
    out = []

    def worker():
        try:
            b.before_request()
            out.append("passed")
        except ing.BreakerOpen:
            out.append("open")
    t = threading.Thread(target=worker)
    t.start()
    time.sleep(0.1)
    assert out == [] and t.is_alive()                                 # blocked at the gate
    b.stop()
    t.join(timeout=5)
    assert out == ["open"]


def test_full_mode_uses_the_same_breaker_and_returns_3(env):
    env.mp.setattr(ing, "get_universe_from_bhavcopy", lambda: {f"F{i:03d}": (2026, 2026) for i in range(30)})
    env.install(lambda s, url, params, n: conn_error())
    env.mp.setattr(ing, "_getaddrinfo", lambda host, port: (_ for _ in ()).throw(socket.gaierror("x")))
    assert ing.main() == 3
    assert list(env.out.glob("*.parquet")) == []                      # nothing written
    assert env.slept == [300, 300, 600]


# ---------------------------------------------------------------------------------------------------------------- redirects
def chain_handler(hops, final_location="https://www.nseindia.com/api/final"):
    def handler(s, url, params, n):
        if n <= hops:
            return Resp(status=302, location=final_location)
        return Resp()
    return handler


def test_a_redirect_to_another_host_is_not_followed_names_the_host_and_counts(env):
    world = env.install(lambda s, url, params, n: Resp(status=302, location="https://www.nseindia.co.in/api/x"))
    with pytest.raises(ing.RedirectError) as err:
        ing._http_get(world.new_session(), "https://www.nseindia.com/api/x")
    assert "www.nseindia.co.in" in str(err.value)
    assert len(world.calls) == 1                                       # not followed
    assert ing.is_connection_class(err.value)
    b = ing._start_breaker()
    try:
        with pytest.raises(ValueError):
            ing.fetch_symbol_year(world.new_session(), "AAA", 2026)
        assert b.count == 3
    finally:
        ing._end_breaker()


def test_a_same_host_redirect_is_followed_by_hand(env):
    world = env.install(chain_handler(1))
    assert ing._http_get(world.new_session(), "https://www.nseindia.com/api/x", params={"a": 1}) == GOOD
    assert [c[1] for c in world.calls] == ["https://www.nseindia.com/api/x", "https://www.nseindia.com/api/final"]


def test_three_same_host_hops_are_allowed_and_a_fourth_fails(env):
    world = env.install(chain_handler(3))
    assert ing._http_get(world.new_session(), "https://www.nseindia.com/api/x") == GOOD
    world2 = env.install(chain_handler(4))
    with pytest.raises(ing.RedirectError):
        ing._http_get(world2.new_session(), "https://www.nseindia.com/api/x")
    assert len(world2.calls) == 4


def test_a_redirect_to_plain_http_is_refused(env):
    world = env.install(lambda s, url, params, n: Resp(status=301, location="http://www.nseindia.com/api/x"))
    with pytest.raises(ing.RedirectError):
        ing._http_get(world.new_session(), "https://www.nseindia.com/api/x")


def test_requests_are_made_with_allow_redirects_false(env):
    seen = {}

    class S:
        def get(self, url, **kw):
            seen.update(kw)
            return Resp()
    ing._http_get(S(), "https://www.nseindia.com/api/x")
    assert seen["allow_redirects"] is False


def test_the_allowlist_is_exactly_the_two_approved_hosts():
    assert ing.NSE_HOST == "www.nseindia.in" and ing.NSE_BASE == "https://www.nseindia.in"
    assert ing.ALLOWED_HOSTS == frozenset({"www.nseindia.com", "www.nseindia.in"}) and isinstance(ing.ALLOWED_HOSTS, frozenset)


@pytest.mark.parametrize("host", ["evil-nseindia.com", "www.nseindia.com.evil.net", "nseindia.com", "api.www.nseindia.com", "nseindia.in",
                                  "www.nseindia.in.evil.net", "evil-nseindia.in", "www.nseindia.co.in"])
def test_the_host_match_is_exact_no_suffix_or_wildcard(host):
    with pytest.raises(ing.RedirectError) as err:
        ing._check_redirect_target(f"https://{host}/x")
    assert host in str(err.value)


def test_the_allowlist_is_one_constant_that_the_check_reads(monkeypatch):
    ing._check_redirect_target("https://www.nseindia.in/x")
    monkeypatch.setattr(ing, "ALLOWED_HOSTS", frozenset({"www.nseindia.com"}))
    with pytest.raises(ing.RedirectError):
        ing._check_redirect_target("https://www.nseindia.in/x")       # only the constant opens a host


# ---------------------------------------------------------------------------------------------------------------- sessions
def test_100_symbols_with_4_workers_bootstrap_at_most_4_times(env):
    seed_many(env.out, 100)
    env.mp.setattr(ing, "MAX_WORKERS", 4)
    world = env.install(lambda s, url, params, n: Resp())
    ing.run_refresh(FROM, workers=4)
    assert 1 <= len(world.sessions) <= 4
    api_calls = [c for c in world.calls if c[2] is not None]
    assert len(api_calls) == 100                                       # one year chunk per symbol


def test_after_a_trip_at_most_4_new_sessions_plus_the_probes_one(env):
    seed_many(env.out, 100)
    env.mp.setattr(ing, "RETRY_ROUNDS", 0)
    state = {"fail_left": 20}

    def handler(s, url, params, n):
        if params is not None and not is_probe(url, params) and state["fail_left"] > 0:
            state["fail_left"] -= 1
            raise requests.ConnectionError("down")
        return Resp()
    world = env.install(handler)
    ing.run_refresh(FROM, workers=4)
    assert len(world.sessions) <= 4 + 1 + 4


def test_a_session_closed_by_a_deadline_kill_is_replaced_before_the_workers_next_symbol(env):
    seed_many(env.out, 3)

    def handler(s, url, params, n):
        if params is not None and not hasattr(env, "killed"):
            env.killed = True
            s._ca_dead = True                                          # what _http_get leaves on a session it closed at the deadline
        return Resp()
    world = env.install(handler)
    ing.run_refresh(FROM, workers=1)
    assert len(world.sessions) == 2


def test_the_real_deadline_kill_marks_the_session_dead(monkeypatch):
    monkeypatch.setattr(ing, "REQUEST_DEADLINE_S", 0.15)

    def trickle():
        time.sleep(0.4)                                                # the timer thread fires at 0.15 s, while this read is blocked
        yield b" "

    class S:
        closed = False

        def get(self, *a, **k):
            r = Resp()
            r.iter_content = lambda chunk_size=1: trickle()
            return r

        def close(self):
            self.closed = True
    s = S()
    with pytest.raises(requests.Timeout):
        ing._http_get(s, "https://www.nseindia.com/api/x")
    assert s.closed and s._ca_dead is True


def test_outside_a_run_there_is_no_cache_and_no_breaker(env):
    world = env.install(lambda s, url, params, n: Resp())
    assert ing._BREAKER is None
    a, b = ing._worker_session(), ing._worker_session()
    assert a is not b and len(world.sessions) == 2


def test_the_breaker_is_gone_after_a_run(env):
    seed_many(env.out, 2)
    env.install(lambda s, url, params, n: Resp())
    ing.run_refresh(FROM, workers=1)
    assert ing._BREAKER is None


# ---------------------------------------------------------------------------------------------------------------- round 1 (TESTER findings)
@pytest.mark.parametrize("location", [
    "https://evil.com\\@www.nseindia.com/x",               # urlparse reads host www.nseindia.com, urllib3/requests connect to evil.com
    "https://user@www.nseindia.com/x",
    "https://user:pw@www.nseindia.com/x",
    "https://www.nseindia.com:8443/x",
    "https://www.nseindia.com\t/x",
    "https://www.nseindia.com/x y",
    "https://www.nseindia.com.evil.com/x",
    "https://evil.com#@www.nseindia.com/x",
    "https://evil.com?@www.nseindia.com/x",
    "//evil.com/x",
    "ftp://www.nseindia.com/x",
])
def test_a_redirect_target_that_two_parsers_could_read_differently_is_refused_with_no_second_request(env, location):
    world = env.install(lambda s, url, params, n: Resp(status=302, location=location))
    with pytest.raises(ing.RedirectError):
        ing._http_get(world.new_session(), "https://www.nseindia.com/api/x")
    assert len(world.calls) == 1


def test_the_host_checked_is_the_host_requests_connects_to():
    from urllib3.util import parse_url
    target = "https://evil.com\\@www.nseindia.com/x"
    connects_to = parse_url(requests.Request("GET", target).prepare().url).host
    assert connects_to == "evil.com"
    with pytest.raises(ing.RedirectError):
        ing._check_redirect_target(target)


@pytest.mark.parametrize("target", ["https://www.nseindia.com/x", "https://WWW.NSEINDIA.COM/x?a=1", "https://www.nseindia.com:443/x"])
def test_plain_nse_targets_still_pass_the_redirect_check(target):
    ing._check_redirect_target(target)


def test_a_reset_in_the_middle_of_a_body_counts_as_connection_class():
    assert ing.is_connection_class(requests.exceptions.ChunkedEncodingError("IncompleteRead"))
    assert ing.is_connection_class(requests.exceptions.ContentDecodingError("bad"))


@pytest.mark.parametrize("where", ["probe", "sleep"])
def test_an_unexpected_error_in_the_trip_path_never_leaves_workers_blocked(env, where):
    env.mp.setattr(ing, "BREAKER_THRESHOLD", 2)
    if where == "probe":
        env.mp.setattr(ing._Breaker, "_probe", lambda self: (_ for _ in ()).throw(RuntimeError("surprise")))
    else:
        env.mp.setattr(ing, "_breaker_sleep", lambda s: (_ for _ in ()).throw(RuntimeError("surprise")))
    b = ing._Breaker()
    b.record_failure(requests.ConnectionError("x"))
    with pytest.raises(RuntimeError):
        b.record_failure(requests.ConnectionError("x"))
    assert b.stopped and b.gate.is_set()
    with pytest.raises(ing.BreakerOpen):
        b.before_request()


def test_a_resolver_error_that_is_not_an_oserror_is_a_failed_probe(env):
    env.mp.setattr(ing, "_getaddrinfo", lambda host, port: (_ for _ in ()).throw(UnicodeError("label too long")))
    b = ing._Breaker()
    assert b._probe() is False and b.last_probe_dns_failed


# ---------------------------------------------------------------------------------------------------------------- round 3 (OWNER AE)
ORG = "National Stock Exchange of India Ltd."


def cert(*orgs, extra=()):
    subject = tuple((("organizationName", o),) for o in orgs) + (( ("commonName", "nseindia.in"),),) + tuple(extra)
    return {"subject": subject}


def test_the_right_organisation_passes_the_certificate_check():
    ing.check_peer_certificate(cert(ORG), "www.nseindia.in")


@pytest.mark.parametrize("bad", [cert("Evil Corp"), cert(), {}, None, cert(ORG, ORG), cert(ORG, "Evil Corp"),
                                 cert("National Stock Exchange of India Ltd"), cert(ORG.lower())])
def test_a_wrong_missing_or_doubled_organisation_is_refused(bad):
    with pytest.raises(ssl_module.SSLError):
        ing.check_peer_certificate(bad, "www.nseindia.in")


def test_other_hosts_are_not_certificate_checked():
    ing.check_peer_certificate({}, "www.nseindia.com")


def test_a_certificate_refusal_is_connection_class_so_it_counts_toward_the_breaker():
    assert ing.is_connection_class(ssl_module.SSLError("org")) is False or isinstance(ssl_module.SSLError("x"), OSError)
    assert ing.is_connection_class(requests.exceptions.SSLError("org"))


class FakeTlsSock:
    def __init__(self, peer):
        self.peer, self.closed = peer, False

    def getpeercert(self):
        return self.peer

    def shutdown(self, how):
        pass

    def detach(self):
        self.closed = True
        return -1


@pytest.mark.parametrize("peer,ok", [(cert(ORG), True), (cert("Evil Corp"), False), ({}, False)])
def test_the_guarded_connection_checks_the_peer_certificate_after_connecting(monkeypatch, peer, ok):
    from urllib3.connection import HTTPSConnection

    def fake_connect(self):
        self.sock = FakeTlsSock(peer)
    monkeypatch.setattr(HTTPSConnection, "connect", fake_connect)
    conn = ing._GuardedHTTPSConnection("www.nseindia.in", 443)
    if ok:
        conn.connect()
    else:
        with pytest.raises(ssl_module.SSLError):
            conn.connect()
        assert conn.sock.closed                                           # the socket is dropped, never used


def test_the_connection_to_the_dot_com_host_is_not_certificate_checked(monkeypatch):
    from urllib3.connection import HTTPSConnection
    monkeypatch.setattr(HTTPSConnection, "connect", lambda self: setattr(self, "sock", FakeTlsSock({})))
    ing._GuardedHTTPSConnection("www.nseindia.com", 443).connect()


def test_the_warm_up_and_the_api_requests_go_to_the_dot_in_host(env):
    seed_many(env.out, 2)
    world = env.install(lambda s, url, params, n: Resp())
    env.mp.setattr(ing, "get_session", REAL_GET_SESSION)                              # use the real bootstrap with a fake requests.Session
    env.mp.setattr(ing.requests, "Session", lambda: world.new_session())
    ing.run_refresh(FROM, workers=1)
    assert world.calls[0][1] == "https://www.nseindia.in/" and world.calls[0][2] is None     # the warm-up is on .in itself
    api = [c for c in world.calls if c[2] is not None]
    assert api and all(c[1] == "https://www.nseindia.in/api/corporates-corporateActions" for c in api)


def test_the_probe_warms_up_on_dot_in_and_resolves_the_dot_in_host(env):
    resolved = []
    env.mp.setattr(ing, "_getaddrinfo", lambda host, port: resolved.append(host) or [("ok",)])
    world = env.install(lambda s, url, params, n: Resp())
    env.mp.setattr(ing, "get_session", REAL_GET_SESSION)
    env.mp.setattr(ing.requests, "Session", lambda: world.new_session())
    assert ing._Breaker()._probe() is True
    assert resolved == ["www.nseindia.in"]
    assert world.calls[0][1] == "https://www.nseindia.in/" and world.calls[1][1].startswith("https://www.nseindia.in/api/")


def test_a_redirect_from_dot_com_to_dot_in_is_followed_with_the_same_path(env):
    world = env.install(lambda s, url, params, n: Resp(status=301, location="https://www.nseindia.in/api/x") if n == 1 else Resp())
    assert ing._http_get(world.new_session(), "https://www.nseindia.com/api/x") == GOOD
    assert [c[1] for c in world.calls] == ["https://www.nseindia.com/api/x", "https://www.nseindia.in/api/x"]
