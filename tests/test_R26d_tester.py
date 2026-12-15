"""R26d TESTER: edge cases and security checks for the CA breaker, the redirect allowlist and the exit file. No network, tmp_path only."""
from __future__ import annotations

import json
import threading

import pytest
import requests
from urllib3.util import parse_url

from data import ingest_corporate_actions as ing
from scripts import run_job

DEFECT = lambda why: pytest.mark.xfail(strict=True, reason=why)   # becomes a failure when DEV fixes it: then remove the mark


class _Resp:
    def __init__(self, status=200, location=None, body=b"[]"):
        self.status_code, self.headers, self._b = status, ({"Location": location} if location else {}), body

    def iter_content(self, chunk_size=1):
        yield self._b

    def close(self):
        pass


class _Session:
    def __init__(self, locations):
        self.urls, self._loc = [], list(locations)
        self.headers = {}

    def get(self, url, params=None, **kw):
        self.urls.append(url)
        return _Resp(302, self._loc.pop(0)) if self._loc else _Resp(200)

    def close(self):
        pass


def _follow(location):
    s = _Session([location])
    try:
        ing._http_get(s, "https://www.nseindia.com/api/x")
    except Exception as exc:                    # noqa: BLE001
        return s, exc
    return s, None


def _real_host(url):
    """The host `requests` would really connect to for this URL."""
    return parse_url(requests.Request("GET", url).prepare().url).host


# ---- redirect allowlist ----------------------------------------------------------------------------------------
@pytest.mark.parametrize("loc", [
    "https://www.nseindia.in/x", "https://www.nseindia.com.evil.com/x", "https://evil.com#@www.nseindia.com/x",
    "https://evil.com?@www.nseindia.com/", "//evil.com/x", "https://www.nseindia.com%2f@evil.com/", "http://www.nseindia.com/x",
    "https://WWW.NSEINDIA.COM./x", "https://nseindia.com/x", "ftp://www.nseindia.com/x", "https://www.nseindia.com\t.evil.com/x"])
def test_foreign_or_odd_redirect_targets_are_refused_with_no_second_request(loc):
    s, exc = _follow(loc)
    assert isinstance(exc, ing.RedirectError) and len(s.urls) == 1


@pytest.mark.parametrize("loc", ["https://evil.com\\@www.nseindia.com/x"])
@DEFECT("TESTER F1: the allowlist reads the host with urllib.parse, but requests/urllib3 reads it differently: a backslash before "
        "the @ makes urlparse say www.nseindia.com while the connection goes to evil.com")
def test_the_host_checked_is_the_host_requests_connects_to(loc):
    s, exc = _follow(loc)
    for url in s.urls[1:]:                      # any second request must really go to NSE
        assert _real_host(url) == "www.nseindia.com", url


def test_same_host_redirect_with_userinfo_or_port_is_followed_pinned():
    # INFO F4: a port other than 443 on the NSE host is followed (host-only allowlist). Pinned, not endorsed.
    s, exc = _follow("https://www.nseindia.com:8443/x")
    assert exc is None and len(s.urls) == 2


# ---- breaker -------------------------------------------------------------------------------------------------------
@pytest.fixture
def breaker(monkeypatch):
    monkeypatch.setattr(ing, "_breaker_sleep", lambda s: None)
    monkeypatch.setattr(ing, "BREAKER_JITTER_S", 0)
    monkeypatch.setattr(ing, "_getaddrinfo", lambda h, p: (_ for _ in ()).throw(OSError("dns")))
    return ing._Breaker()


def _fail(b, n, exc=None):
    for _ in range(n):
        b.record_failure(exc or requests.ConnectionError("x"))


@DEFECT("TESTER F2: an unexpected exception in the trip/probe path (here a non-OSError from the DNS probe) leaves the gate closed and "
        "the breaker neither stopped nor closed, so every other worker waits at before_request until the step limit")
def test_an_unexpected_error_in_the_probe_path_never_leaves_workers_blocked(breaker, monkeypatch):
    def boom(h, p):
        raise RuntimeError("resolver bug")
    monkeypatch.setattr(ing, "_getaddrinfo", boom)
    with pytest.raises(Exception):
        _fail(breaker, 20)
    assert breaker.stopped or breaker.gate.is_set()


@DEFECT("TESTER F3: ChunkedEncodingError (a connection reset in the middle of a body) is a RequestException but not a ConnectionError, "
        "so it neither counts toward the breaker nor resets it")
def test_a_reset_in_the_middle_of_a_body_counts_as_connection_class():
    assert ing.is_connection_class(requests.exceptions.ChunkedEncodingError("IncompleteRead"))


def test_connection_class_matrix():
    for e in (requests.exceptions.SSLError(), requests.exceptions.ReadTimeout(), requests.exceptions.ProxyError(),
              requests.exceptions.ConnectTimeout(), ing.RequestDeadlineError("t"), ing.RedirectError("r"),
              ing.HTTPStatusError(403), ing.HTTPStatusError(429), ing.HTTPStatusError(500), ing.HTTPStatusError(599)):
        assert ing.is_connection_class(e), e
    for e in (ValueError("bad"), json.JSONDecodeError("m", "d", 0), ing.HTTPStatusError(200), ing.HTTPStatusError(404),
              ing.HTTPStatusError(401), ing.HTTPStatusError(499), ing.BreakerOpen("x"), KeyError("k")):
        assert not ing.is_connection_class(e), e


def test_a_404_between_failures_does_not_reset_the_count(breaker):
    _fail(breaker, 19)
    assert breaker.count == 19 and not breaker.tripping
    # a 404 never reaches record_success/record_failure, so the next failure is number 20
    breaker.record_failure(requests.ConnectionError("x"))
    assert breaker.stopped and breaker.trips == 1 and breaker.probes == 3


def test_after_the_stop_nothing_counts_and_every_request_is_refused(breaker):
    _fail(breaker, 20)
    assert breaker.stopped and breaker.reason == "dns"
    trips, probes, count = breaker.trips, breaker.probes, breaker.count
    _fail(breaker, 50)
    breaker.record_success()
    assert (breaker.trips, breaker.probes, breaker.count) == (trips, probes, count)
    with pytest.raises(ing.BreakerOpen):
        breaker.before_request()


def test_blocked_workers_all_raise_when_the_run_stops(monkeypatch):
    b = ing._Breaker(); b.gate.clear(); b.tripping = True
    errs = []

    def w():
        try:
            b.before_request()
        except ing.BreakerOpen as e:
            errs.append(e)
    ts = [threading.Thread(target=w) for _ in range(6)]
    [t.start() for t in ts]
    b.stop()
    [t.join(5) for t in ts]
    assert len(errs) == 6 and not any(t.is_alive() for t in ts)


def test_the_probe_is_not_counted_and_a_failed_probe_leaves_the_counter_alone(breaker, monkeypatch):
    monkeypatch.setattr(ing, "_getaddrinfo", lambda h, p: [("ok",)])
    monkeypatch.setattr(ing, "get_session", lambda: _Session([]))
    monkeypatch.setattr(ing, "_http_get", lambda *a, **k: (_ for _ in ()).throw(requests.ConnectionError("refused")))
    _fail(breaker, 20)
    assert breaker.stopped and breaker.reason == "refused" and breaker.probes == 3 and breaker.last_error == "ConnectionError"


def test_a_second_trip_after_a_good_probe_counts_and_the_fourth_stops_without_a_probe(monkeypatch):
    monkeypatch.setattr(ing, "_breaker_sleep", lambda s: None)
    monkeypatch.setattr(ing, "BREAKER_JITTER_S", 0)
    b = ing._Breaker()
    monkeypatch.setattr(b, "_probe", lambda: True)
    for _ in range(3):
        _fail(b, 20)
        assert not b.stopped and b.count == 0
    _fail(b, 20)
    assert b.stopped and b.trips == 4 and b.probes == 3     # no probe for the 4th trip


# ---- exit file / settle ----------------------------------------------------------------------------------------------
@pytest.fixture
def sdir(tmp_path, monkeypatch):
    monkeypatch.setattr(run_job, "STATE_DIR", tmp_path)
    return tmp_path


def _w(sdir, name, body):
    (sdir / f"{name}.exit.json").write_text(body if isinstance(body, str) else json.dumps(body), encoding="utf-8")


def test_read_exit_accepts_only_the_same_run_id_and_an_int_code(sdir):
    _w(sdir, "j", {"run_id": "r1", "exit_code": 124, "ended_at": "t"})
    assert run_job.read_exit("j", "r1")["exit_code"] == 124
    assert run_job.read_exit("j", "r2") is None
    assert run_job.read_exit("j", None) is None
    _w(sdir, "j", {"run_id": None, "exit_code": 0})
    assert run_job.read_exit("j", None) is None                 # a missing run_id never matches a missing run_id
    _w(sdir, "j", {"run_id": "r1", "exit_code": "0"})
    assert run_job.read_exit("j", "r1") is None                 # a string code is not a code
    _w(sdir, "j", {"run_id": "r1"})
    assert run_job.read_exit("j", "r1") is None
    _w(sdir, "j", "[1,2]")
    assert run_job.read_exit("j", "r1") is None
    _w(sdir, "j", "")
    assert run_job.read_exit("j", "r1") is None
    assert run_job.read_exit("absent", "r1") is None


def test_the_exit_file_name_follows_the_job_name_inside_the_state_dir(sdir):
    assert run_job.exit_path("data_refresh").parent == sdir
    assert run_job.exit_path("data_refresh").name == "data_refresh.exit.json"
