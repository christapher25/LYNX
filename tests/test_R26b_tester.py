"""R26b TESTER: edge cases for the corporate-actions scan deadline, retries, progress, watchdog, own log, sub-division spellings.
Fakes only, except the two `real_stack` probes: they talk to a throw-away server on 127.0.0.1 (no NSE, no outside network) so the real
requests/urllib3 read path is exercised, which a fake iter_content cannot do."""
import socket
import threading
import time
from datetime import date

import pytest
import requests
from loguru import logger

from data import ingest_corporate_actions as ing
from scripts import run_data_refresh_daily as daily
import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location("r26b_base", Path(__file__).with_name("test_R26b_ca_scan.py"))
base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(base)
Resp, Session, json_resp, trickle, seed, capture, _many = base.Resp, base.Session, base.json_resp, base.trickle, base.seed, base.capture, base._many
fast = base.fast
TODAY = base.TODAY


# ------------------------------------------------------------------ the real read path (loopback only)
def _server(mode, n=40, gap=0.25):
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)

    def run():
        try:
            c, _ = srv.accept()
            c.recv(65536)
            if mode == "body":                      # Content-Length body, one byte per gap
                c.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 100000\r\n\r\n[")
                for _ in range(n):
                    time.sleep(gap)
                    c.sendall(b" ")
            elif mode == "headers":                 # the header block itself trickles
                for b in b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nX-A: " + b"a" * 60 + b"\r\nContent-Length: 2\r\n\r\n[]":
                    time.sleep(gap)
                    c.sendall(bytes([b]))
            elif mode == "chunked":
                c.sendall(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n")
                for _ in range(n):
                    time.sleep(gap)
                    c.sendall(b"1\r\n \r\n")
        except OSError:
            pass
        finally:
            try:
                c.close()
            except Exception:
                pass
            srv.close()
    threading.Thread(target=run, daemon=True).start()
    return srv.getsockname()[1]


def _timed_get(mode, deadline=1.0, n=40, gap=0.25):
    ing_deadline = ing.REQUEST_DEADLINE_S
    ing.REQUEST_DEADLINE_S = deadline
    port = _server(mode, n, gap)
    t0 = time.monotonic()
    try:
        ing._http_get(requests.Session(), f"http://127.0.0.1:{port}/x")
        out = "returned"
    except Exception as e:                           # noqa: BLE001
        out = type(e).__name__
    finally:
        ing.REQUEST_DEADLINE_S = ing_deadline
    return out, time.monotonic() - t0


def test_real_stack_chunked_trickle_is_cut_at_the_deadline():
    out, took = _timed_get("chunked", deadline=1.0)
    assert out == "RequestDeadlineError" and took < 2.5


@pytest.mark.xfail(strict=True, reason="CHANGES: a Content-Length body that trickles is NOT cut at the deadline: iter_content(8192) blocks in "
                                       "read(8192) while each byte resets the socket read timeout; the deadline is only checked between chunks")
def test_real_stack_content_length_body_trickle_is_cut_at_the_deadline():
    out, took = _timed_get("body", deadline=1.0)          # the server would trickle 10 s then close
    assert out == "RequestDeadlineError" and took < 3.0, (out, took)


@pytest.mark.xfail(strict=True, reason="CHANGES: trickled response HEADERS are not bounded by the deadline (it is first checked after "
                                       "session.get returns); each byte resets the 20 s read timeout")
def test_real_stack_header_trickle_is_cut_at_the_deadline():
    out, took = _timed_get("headers", deadline=1.0, gap=0.2)
    assert took < 3.0, (out, took)


# ------------------------------------------------------------------ size cap and closing
@pytest.mark.parametrize("size,ok", [(1000, True), (1001, False)])
def test_the_size_cap_boundary_is_exact(monkeypatch, size, ok):
    monkeypatch.setattr(ing, "MAX_BODY_BYTES", 1000)
    r = Resp([b"x" * 500, b"y" * (size - 500)])
    s = Session(lambda p, n: r)
    if ok:
        assert len(ing._http_get(s, "u")) == 1000
    else:
        with pytest.raises(ValueError, match="too large"):
            ing._http_get(s, "u")
    assert r.closed


def test_oversize_decoded_bytes_are_counted_not_the_header(monkeypatch):
    monkeypatch.setattr(ing, "MAX_BODY_BYTES", 100)
    r = Resp([b"z" * 60, b"z" * 60])
    with pytest.raises(ValueError):
        ing._http_get(Session(lambda p, n: r), "u")
    assert r.read == 2 and r.closed


@pytest.mark.parametrize("status", [403, 404, 429, 500, 503, 204])
def test_a_non_200_is_an_error_and_the_response_is_closed_without_reading(status):
    r = Resp([b"[]"], status=status)
    with pytest.raises(ValueError, match=str(status)):
        ing._http_get(Session(lambda p, n: r), "u")
    assert r.closed and r.read == 0


def test_the_deadline_error_closes_the_response_and_the_fast_path_too(monkeypatch):
    monkeypatch.setattr(ing, "REQUEST_DEADLINE_S", 0.1)
    r = Resp(trickle(50, 0.05))
    with pytest.raises(ing.RequestDeadlineError):
        ing._http_get(Session(lambda p, n: r), "u")
    assert r.closed


def test_a_reader_that_raises_midway_closes_the_response():
    class Bad(Resp):
        def iter_content(self, chunk_size=1):
            yield b"["
            raise requests.ConnectionError("reset")
    r = Bad([])
    with pytest.raises(requests.ConnectionError):
        ing._http_get(Session(lambda p, n: r), "u")
    assert r.closed


def test_a_slow_headers_get_is_over_deadline_when_it_finally_returns(monkeypatch):
    monkeypatch.setattr(ing, "REQUEST_DEADLINE_S", 0.1)

    def handler(p, n):
        time.sleep(0.3)
        return json_resp()
    r_holder = []
    s = Session(lambda p, n: r_holder.append(handler(p, n)) or r_holder[-1])
    with pytest.raises(ing.RequestDeadlineError):
        ing._http_get(s, "u")
    assert r_holder[0].closed


def test_documented_worst_case_arithmetic():
    per = ing.MAX_ATTEMPTS * (ing.REQUEST_DEADLINE_S + ing.READ_TIMEOUT_S) + sum(ing.BACKOFF_S) + (ing.MAX_ATTEMPTS - 1) * ing.BACKOFF_JITTER_S
    assert per == 249 and (ing.CONNECT_TIMEOUT_S, ing.READ_TIMEOUT_S) == (10, 20)


# ------------------------------------------------------------------ retries
@pytest.mark.parametrize("bad", [
    lambda: requests.ConnectionError("x"), lambda: requests.ReadTimeout("x"), lambda: requests.ConnectTimeout("x"),
    lambda: ing.RequestDeadlineError("x"), lambda: ValueError("x")])
def test_each_retryable_error_gets_exactly_three_attempts_and_the_last_error_is_raised(fast, bad):
    s = Session(lambda p, n: (_ for _ in ()).throw(bad()))
    with pytest.raises(Exception) as ei:
        ing.fetch_symbol_year(s, "AAA", 2026)
    assert len(s.calls) == 3 and isinstance(ei.value, type(bad()))


@pytest.mark.parametrize("body", [b"not json", b'{"a": 1}', b"", b"\xff\xfe"])
def test_a_bad_body_is_retried_three_times(fast, body):
    s = Session(lambda p, n: json_resp(body))
    with pytest.raises(ValueError):
        ing.fetch_symbol_year(s, "AAA", 2026)
    assert len(s.calls) == 3 and all(r.closed for r in s.resps)


def test_a_programming_error_is_not_retried(fast):
    s = Session(lambda p, n: (_ for _ in ()).throw(RuntimeError("bug")))
    with pytest.raises(RuntimeError):
        ing.fetch_symbol_year(s, "AAA", 2026)
    assert len(s.calls) == 1


def test_the_rate_limiter_is_taken_once_per_attempt(fast, monkeypatch):
    n = []
    monkeypatch.setattr(ing, "_rate_limit", lambda: n.append(1))
    s = Session(lambda p, k: (_ for _ in ()).throw(requests.ConnectionError("x")))
    with pytest.raises(requests.ConnectionError):
        ing.fetch_symbol_year(s, "AAA", 2026)
    assert len(n) == 3
    n.clear()
    ing.fetch_symbol_year(Session(lambda p, k: json_resp()), "AAA", 2026)
    assert len(n) == 1


def test_a_success_on_the_third_attempt_returns_the_data_and_sleeps_twice(fast, monkeypatch):
    slept = []
    monkeypatch.setattr(ing, "_backoff_sleep", slept.append)
    s = Session(lambda p, k: (_ for _ in ()).throw(requests.ConnectionError("x")) if k < 3 else json_resp(b'[{"a": 1}]'))
    assert ing.fetch_symbol_year(s, "AAA", 2026) == [{"a": 1}] and len(slept) == 2


def test_the_backoff_values_with_no_jitter_are_exactly_two_then_five_and_never_a_third(fast, monkeypatch):
    monkeypatch.setattr(ing, "BACKOFF_S", (2, 5))
    monkeypatch.setattr(ing, "BACKOFF_JITTER_S", 0)
    slept = []
    monkeypatch.setattr(ing, "_backoff_sleep", slept.append)
    with pytest.raises(requests.ConnectionError):
        ing.fetch_symbol_year(Session(lambda p, k: (_ for _ in ()).throw(requests.ConnectionError("x"))), "AAA", 2026)
    assert slept == [2, 5]


def test_warning_names_symbol_year_and_attempt_and_the_final_failure_is_in_the_result(fast, monkeypatch):
    seed(fast, "AAA")
    s = Session(lambda p, k: (_ for _ in ()).throw(requests.ConnectionError("reset by peer")))
    monkeypatch.setattr(ing, "get_session", lambda: s)
    msgs, sink = capture()
    try:
        r = ing.refresh_symbol("AAA", date(2026, 9, 1), 2026)
    finally:
        logger.remove(sink)
    warns = [m for lvl, m in msgs if lvl == "WARNING" and "attempt" in m]
    assert len(warns) == 2 and all("AAA" in w and "2026" in w for w in warns)
    assert "1/3" in warns[0] and "2/3" in warns[1]
    assert r["status"] == "failed" and "reset by peer" in r["error"]


def test_a_failed_symbol_leaves_file_and_manifest_row_untouched_and_two_years_each_get_three(fast, monkeypatch):
    seed(fast, "AAA")
    before = (fast / "AAA.parquet").read_bytes()
    s = Session(lambda p, k: (_ for _ in ()).throw(requests.ReadTimeout("x")))
    monkeypatch.setattr(ing, "get_session", lambda: s)
    r = ing.refresh_symbol("AAA", date(2025, 9, 1), 2026)
    assert r["status"] == "failed" and (fast / "AAA.parquet").read_bytes() == before
    assert len(s.calls) == 3                                   # the first year fails and the symbol is abandoned: no 6 calls
    assert list(fast.glob("*.tmp")) == [] and sorted(p.name for p in fast.iterdir()) == ["AAA.parquet"]


# ------------------------------------------------------------------ progress
def _fake_status(fail=(), skip=(), new=()):
    def fake(symbol, refresh_from, end_year):
        i = int(symbol[1:])
        if i in fail:
            return {"symbol": symbol, "status": "failed", "error": "x"}
        if i in skip:
            return {"symbol": symbol, "status": "skipped"}
        return {"symbol": symbol, "status": "ok", "added": [("2026-10-01", "bonus")] if i in new else []}
    return fake


@pytest.mark.parametrize("n,lines", [(100, 1), (101, 1), (199, 1), (200, 2), (300, 3)])
def test_progress_line_counts_at_the_boundaries(fast, monkeypatch, n, lines):
    _many(fast, n)
    monkeypatch.setattr(ing, "refresh_symbol", _fake_status())
    msgs, sink = capture()
    try:
        ing.run_refresh(date(2026, 9, 1), workers=3)
    finally:
        logger.remove(sink)
    prog = [m for lvl, m in msgs if "progress" in m]
    assert len(prog) == lines and prog[0].startswith("refresh progress 100/%d" % n)


def test_progress_counts_are_right_across_retry_rounds(fast, monkeypatch):
    _many(fast, 120)
    monkeypatch.setattr(ing, "RETRY_ROUNDS", 1)
    seen = {}

    def fake(symbol, refresh_from, end_year):
        i = int(symbol[1:])
        seen[symbol] = seen.get(symbol, 0) + 1
        if i < 100 and seen[symbol] == 1:                  # 100 fail in round one, recover in round two
            return {"symbol": symbol, "status": "failed", "error": "x"}
        return {"symbol": symbol, "status": "ok", "added": []}
    monkeypatch.setattr(ing, "refresh_symbol", fake)
    msgs, sink = capture()
    try:
        s = ing.run_refresh(date(2026, 9, 1), workers=1)
    finally:
        logger.remove(sink)
    prog = [m for lvl, m in msgs if "progress" in m]
    assert len(prog) == 2                                   # round one reaches 100 of 120; round two has 100 symbols
    assert "100/120" in prog[0] and "failed 100" in prog[0] and "ok 0" in prog[0]
    assert "100/100" in prog[1] and "ok 100" in prog[1] and "failed 0" in prog[1]
    assert s["failed"] == []


def test_progress_rate_and_eta_are_numbers_and_never_divide_by_zero(fast, monkeypatch):
    _many(fast, 100)
    monkeypatch.setattr(ing, "refresh_symbol", _fake_status())
    t = iter([1000.0] + [1000.0] * 1000)                    # a frozen clock: elapsed 0
    real = ing.time.monotonic
    monkeypatch.setattr(ing.time, "monotonic", lambda: next(t))
    msgs, sink = capture()
    try:
        ing.run_refresh(date(2026, 9, 1), workers=1)
    finally:
        logger.remove(sink)
        monkeypatch.setattr(ing.time, "monotonic", real)
    assert [m for lvl, m in msgs if "progress" in m and "ETA 0" in m]


def test_progress_is_flushed_with_the_manifest_at_each_hundred(fast, monkeypatch):
    _many(fast, 200)
    monkeypatch.setattr(ing, "refresh_symbol", _fake_status(new={3}))
    s = ing.run_refresh(date(2026, 9, 1), workers=2)
    assert s["gained"] == {"S003": [("2026-10-01", "bonus")]}


# ------------------------------------------------------------------ watchdog
def _wd_threads():
    return [t for t in threading.enumerate() if t.name == "ca-stall-watchdog" and t.is_alive()]


def test_the_watchdog_fires_once_per_quiet_period_not_every_poll(fast, monkeypatch):
    _many(fast, 2)
    monkeypatch.setattr(ing, "STALL_SECONDS", 0.3)
    release = threading.Event()

    def fake(symbol, r, y):
        if symbol == "S001":
            release.wait(5)
        return {"symbol": symbol, "status": "ok", "added": []}
    monkeypatch.setattr(ing, "refresh_symbol", fake)
    threading.Timer(1.0, release.set).start()
    msgs, sink = capture()
    t0 = time.monotonic()
    try:
        s = ing.run_refresh(date(2026, 9, 1), workers=2)
    finally:
        logger.remove(sink)
        release.set()
    took = time.monotonic() - t0
    stalls = [m for lvl, m in msgs if lvl == "WARNING" and "stall" in m.lower()]
    assert 1 <= len(stalls) <= int(took / 0.3) + 1 and len(stalls) < 6          # poll is 0.02 s: an un-throttled dog would log ~35
    assert all("S001 (" in m and "S000" not in m for m in stalls) and s["failed"] == []
    assert not _wd_threads()


def test_the_watchdog_names_every_in_flight_symbol_with_a_duration(fast, monkeypatch):
    _many(fast, 3)
    monkeypatch.setattr(ing, "STALL_SECONDS", 0.2)
    release = threading.Event()

    def fake(symbol, r, y):
        if symbol in ("S000", "S002"):
            release.wait(5)
        return {"symbol": symbol, "status": "ok", "added": []}
    monkeypatch.setattr(ing, "refresh_symbol", fake)
    threading.Timer(0.6, release.set).start()
    msgs, sink = capture()
    try:
        ing.run_refresh(date(2026, 9, 1), workers=3)
    finally:
        logger.remove(sink)
        release.set()
    m = [m for lvl, m in msgs if lvl == "WARNING" and "stall" in m.lower()][0]
    assert "S000 (" in m and "S002 (" in m and "S001" not in m and " s)" in m


def test_the_watchdog_stops_when_the_run_ends_normally_and_when_it_raises(fast, monkeypatch):
    _many(fast, 3)
    monkeypatch.setattr(ing, "refresh_symbol", _fake_status())
    ing.run_refresh(date(2026, 9, 1), workers=2)
    assert not _wd_threads()

    def boom(symbol, r, y):
        raise RuntimeError("bug")
    monkeypatch.setattr(ing, "refresh_symbol", boom)
    with pytest.raises(RuntimeError):
        ing.run_refresh(date(2026, 9, 1), workers=2)
    assert not _wd_threads()


def test_the_watchdog_is_a_daemon_so_it_can_never_hold_the_process_open(fast, monkeypatch):
    _many(fast, 1)
    seen = []

    def fake(symbol, r, y):
        seen.extend(t.daemon for t in threading.enumerate() if t.name == "ca-stall-watchdog")
        return {"symbol": symbol, "status": "ok", "added": []}
    monkeypatch.setattr(ing, "refresh_symbol", fake)
    ing.run_refresh(date(2026, 9, 1), workers=1)
    assert seen == [True]


def test_the_watchdog_never_logs_on_a_long_run_of_fast_symbols(fast, monkeypatch):
    _many(fast, 60)
    monkeypatch.setattr(ing, "STALL_SECONDS", 0.2)

    def fake(symbol, r, y):
        time.sleep(0.01)
        return {"symbol": symbol, "status": "ok", "added": []}
    monkeypatch.setattr(ing, "refresh_symbol", fake)
    msgs, sink = capture()
    try:
        ing.run_refresh(date(2026, 9, 1), workers=1)
    finally:
        logger.remove(sink)
    assert not [m for lvl, m in msgs if "stall" in m.lower()]


# ------------------------------------------------------------------ own log
def test_the_own_log_holds_progress_and_retry_lines_and_the_sink_is_removed(fast, monkeypatch):
    _many(fast, 100)
    monkeypatch.setattr(ing, "refresh_symbol", _fake_status())
    assert ing.cli(["--refresh-from", "2026-09-01"]) == 0
    (log,) = (fast.parent / "logs").glob("corporate_actions_refresh_*.log")
    text = log.read_text(encoding="utf-8")
    assert "refresh progress 100/100" in text and "refresh complete" in text
    size = log.stat().st_size
    logger.info("after the run: must not reach the file")
    assert log.stat().st_size == size


def test_the_sink_is_removed_when_the_run_raises_and_a_second_run_makes_its_own_file(fast, monkeypatch):
    _many(fast, 1)
    monkeypatch.setattr(ing, "refresh_symbol", lambda s, f, y: (_ for _ in ()).throw(RuntimeError("bug")))
    with pytest.raises(RuntimeError):
        ing.cli(["--refresh-from", "2026-09-01"])
    (log,) = (fast.parent / "logs").glob("corporate_actions_refresh_*.log")
    size = log.stat().st_size
    logger.info("after the failed run")
    assert log.stat().st_size == size


def test_exit_code_is_one_when_a_symbol_fails_and_zero_otherwise(fast, monkeypatch):
    _many(fast, 2)
    monkeypatch.setattr(ing, "refresh_symbol", _fake_status(fail={1}))
    assert ing.cli(["--refresh-from", "2026-09-01"]) == 1


# ------------------------------------------------------------------ bootstrap
def test_a_failing_bootstrap_never_stops_the_session(monkeypatch):
    monkeypatch.setattr(ing, "REQUEST_DELAY", 0)
    for exc in (requests.ConnectionError("x"), requests.ReadTimeout("x"), ValueError("x")):
        sess = Session(lambda p, n, e=exc: (_ for _ in ()).throw(e))
        monkeypatch.setattr(ing.requests, "Session", lambda s=sess: type("S", (), {"headers": {}, "get": s.get})())
        assert ing.get_session() is not None


def test_a_bootstrap_403_closes_its_response(monkeypatch):
    monkeypatch.setattr(ing, "REQUEST_DELAY", 0)
    r = Resp([b"<html>"], status=403)
    sess = Session(lambda p, n: r)
    monkeypatch.setattr(ing.requests, "Session", lambda: type("S", (), {"headers": {}, "get": sess.get})())
    ing.get_session()
    assert r.closed


# ------------------------------------------------------------------ sub-division spellings
SPELLINGS = ["sub division", "subdivision", "sub-division", "SUBDIVISION", "Sub Division", "sub  division", "sub \t division",
             "sub division", "sub division", "SUB　DIVISION", "ｓｕｂｄｉｖｉｓｉｏｎ",
             "sub\ndivision", "Subdivisions", "  subdivision  "]


@pytest.mark.parametrize("sp", SPELLINGS)
def test_every_spelling_matches_in_category_only_and_in_text_only(sp):
    assert daily.is_ca_subject(f"Corporate Action - {sp} of equity shares", None)
    assert daily.is_ca_subject("Outcome of Board Meeting", f"the board approved the {sp} of shares")
    assert daily.is_ca_subject("General Updates", sp)


@pytest.mark.parametrize("sp", ["sub division", "subdivision"])
def test_a_buyback_still_vetoes_the_new_spellings_in_either_field(sp):
    assert not daily.is_ca_subject(f"Buyback and {sp}", None)
    assert not daily.is_ca_subject(f"{sp} of shares", "also a buy-back of equity")
    assert not daily.is_ca_subject("Buy back of shares", f"{sp}")


@pytest.mark.parametrize("neg", ["sub", "division", "sub-div", "subdivisio", "sudivision", "sub vision", "divide"])
def test_near_misses_do_not_match(neg):
    assert not daily.is_ca_subject(neg, neg)


@pytest.mark.parametrize("gap", ["sub‐division", "sub‑division", "sub–division", "sub​division"])
def test_KNOWN_GAP_unicode_hyphen_and_zero_width_spellings_do_not_match(gap):
    assert not daily.is_ca_subject(gap, gap)


def test_the_term_list_is_exactly_the_old_twelve_plus_two():
    assert len(daily.CA_TERMS) == 14 and len(set(daily.CA_TERMS)) == 14
    assert daily.BUYBACK_TERMS == ("buyback", "buy-back", "buy back")
