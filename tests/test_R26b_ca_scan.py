"""R26b: the corporate-actions scan cannot stall (total deadline per request, bounded retries, progress, stall watchdog, own log) and the
sub-division spellings. No network: a fake session stands in for requests."""
import threading
import time
from datetime import date

import pandas as pd
import pytest
import requests
from loguru import logger

from data import ingest_corporate_actions as ing
from scripts import run_data_refresh_daily as daily

TODAY = date(2026, 11, 10)


# ---------------------------------------------------------------------------------------------------------------- part 1
@pytest.mark.parametrize("spelling", ["sub division", "subdivision", "Sub  Division", "SUB\tDIVISION", "Sub-Division"])
def test_sub_division_spellings_match_in_category_and_in_text(spelling):
    assert daily.is_ca_subject(f"Corporate Action: {spelling} of shares", None)
    assert daily.is_ca_subject("Outcome of Board Meeting", f"approved the {spelling} of equity shares")


def test_ca_terms_hold_all_three_spellings_and_nothing_else_changed():
    assert {"sub-division", "sub division", "subdivision"} <= set(daily.CA_TERMS)
    assert set(daily.CA_TERMS) - {"sub division", "subdivision"} == {
        "split", "sub-division", "bonus", "consolidation", "face value", "rights issue", "demerger", "scheme of arrangement",
        "amalgamation", "merger", "capital reduction", "record date"}


# ---------------------------------------------------------------------------------------------------------------- fakes
class Resp:
    def __init__(self, chunks, status=200):
        self._chunks, self.status_code, self.closed, self.read = chunks, status, False, 0

    def iter_content(self, chunk_size=1):
        for c in self._chunks:
            self.read += 1
            yield c

    def close(self):
        self.closed = True


def json_resp(text=b"[]"):
    return Resp([text])


def trickle(n=400, gap=0.03):
    def gen():
        for _ in range(n):
            time.sleep(gap)
            yield b" "
    return gen()


class Session:
    """handler(params, call_number) -> Resp, or raises."""

    def __init__(self, handler):
        self.handler, self.calls, self.resps = handler, [], []

    def get(self, url, params=None, headers=None, timeout=None, stream=False, **kw):
        self.calls.append({"url": url, "params": params, "timeout": timeout, "stream": stream})
        out = self.handler(params, len(self.calls))
        self.resps.append(out)
        return out


@pytest.fixture
def fast(tmp_path, monkeypatch):
    out = tmp_path / "corporate_actions"
    out.mkdir()
    monkeypatch.setattr(ing, "OUTPUT_DIR", out)
    monkeypatch.setattr(ing, "MANIFEST_PATH", tmp_path / "m" / "corporate_actions.jsonl")
    monkeypatch.setattr(ing, "LOG_DIR", tmp_path / "logs")
    monkeypatch.setattr(ing, "REQUEST_DELAY", 0)
    monkeypatch.setattr(ing, "_today", lambda: TODAY)
    monkeypatch.setattr(ing, "_retry_wait", lambda s: None)
    monkeypatch.setattr(ing, "RETRY_ROUNDS", 0)
    monkeypatch.setattr(ing, "BACKOFF_S", (0, 0))
    monkeypatch.setattr(ing, "BACKOFF_JITTER_S", 0)
    monkeypatch.setattr(ing, "WATCHDOG_POLL_S", 0.02)
    return out


def capture():
    msgs = []
    sink = logger.add(lambda m: msgs.append((m.record["level"].name, m.record["message"])), level="INFO")
    return msgs, sink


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
    return rec


# ---------------------------------------------------------------------------------------------------------------- deadline
def test_a_trickling_server_is_cut_off_at_the_total_deadline(monkeypatch):
    monkeypatch.setattr(ing, "REQUEST_DEADLINE_S", 0.3)
    session = Session(lambda p, n: Resp(trickle()))
    t0 = time.monotonic()
    with pytest.raises(requests.Timeout):
        ing._http_get(session, "http://x", params={})
    assert time.monotonic() - t0 < 1.5                      # not 400 x 0.03 = 12 s
    assert session.resps[0].closed                           # the response is closed on the way out


def test_the_deadline_error_is_a_requests_timeout_and_the_request_is_streamed_with_connect_and_read_timeouts(monkeypatch):
    session = Session(lambda p, n: json_resp())
    ing._http_get(session, "http://x", params={})
    assert session.calls[0]["stream"] is True and session.calls[0]["timeout"] == (10, 20)
    assert ing.REQUEST_DEADLINE_S == 60 and issubclass(ing.RequestDeadlineError, requests.Timeout)


def test_a_fast_body_and_a_closed_response(monkeypatch):
    session = Session(lambda p, n: json_resp(b"[1]"))
    assert ing._http_get(session, "http://x", params={}) == b"[1]" and session.resps[0].closed


def test_a_hanging_connect_counts_as_a_failed_attempt_and_three_attempts_fail_the_symbol(fast):
    def handler(p, n):
        raise requests.ConnectTimeout("connect hang")
    session = Session(handler)
    with pytest.raises(requests.ConnectTimeout):
        ing.fetch_symbol_year(session, "AAA", 2026)
    assert len(session.calls) == 3 and all(c["timeout"] == (10, 20) for c in session.calls)


def test_an_oversized_body_is_refused_and_reading_stops(monkeypatch):
    monkeypatch.setattr(ing, "MAX_BODY_BYTES", 1000)
    session = Session(lambda p, n: Resp([b"x" * 100] * 1000))
    with pytest.raises(ValueError, match="too large"):
        ing._http_get(session, "http://x", params={})
    assert session.resps[0].closed and session.resps[0].read < 20


def test_a_trickling_server_costs_three_attempts_and_the_symbol_fails(fast, monkeypatch):
    monkeypatch.setattr(ing, "REQUEST_DEADLINE_S", 0.2)
    session = Session(lambda p, n: Resp(trickle()))
    t0 = time.monotonic()
    with pytest.raises(requests.Timeout):
        ing.fetch_symbol_year(session, "AAA", 2026)
    assert len(session.calls) == 3 and time.monotonic() - t0 < 3
    assert all(r.closed for r in session.resps)


def test_the_run_carries_on_past_a_trickling_symbol_and_ends(fast, monkeypatch):
    monkeypatch.setattr(ing, "REQUEST_DEADLINE_S", 0.15)
    for s in ("AAA", "BBB", "CCC"):
        seed(fast, s)
    before = (fast / "AAA.parquet").read_bytes()
    session = Session(lambda p, n: Resp(trickle()) if p["symbol"] == "AAA" else json_resp())
    monkeypatch.setattr(ing, "get_session", lambda: session)
    summary = ing.run_refresh(date(2026, 9, 1), workers=2)
    assert summary["failed"] == ["AAA"] and summary["gained"] == {}
    assert (fast / "AAA.parquet").read_bytes() == before
    assert sum(1 for c in session.calls if c["params"]["symbol"] == "BBB") == 1       # the others were fetched once


def test_the_bootstrap_request_gets_the_same_deadline(monkeypatch):
    monkeypatch.setattr(ing, "REQUEST_DEADLINE_S", 0.2)
    monkeypatch.setattr(ing, "REQUEST_DELAY", 0)
    session = Session(lambda p, n: Resp(trickle()))
    monkeypatch.setattr(ing.requests, "Session", lambda: type("S", (), {"headers": {}, "get": session.get, "__init__": lambda s: None})())
    t0 = time.monotonic()
    ing.get_session()                                          # a stalled bootstrap is swallowed, as a 403 was
    assert time.monotonic() - t0 < 1.5 and session.resps[0].closed and session.calls[0]["timeout"] == (10, 20)


# ---------------------------------------------------------------------------------------------------------------- retries
def test_two_transient_errors_then_success_is_ok_with_two_warnings(fast, monkeypatch):
    seed(fast, "AAA")
    def handler(p, n):
        if n <= 2:
            raise requests.ConnectionError("reset")
        return json_resp()
    session = Session(handler)
    monkeypatch.setattr(ing, "get_session", lambda: session)
    msgs, sink = capture()
    try:
        result = ing.refresh_symbol("AAA", date(2026, 9, 1), 2026)
    finally:
        logger.remove(sink)
    assert result["status"] == "ok" and len(session.calls) == 3
    warns = [m for lvl, m in msgs if lvl == "WARNING" and "AAA" in m and "attempt" in m]
    assert len(warns) == 2 and "1" in warns[0] and "2" in warns[1]


def test_three_errors_fail_the_symbol_and_leave_the_file_untouched(fast, monkeypatch):
    seed(fast, "AAA")
    before = (fast / "AAA.parquet").read_bytes()
    session = Session(lambda p, n: (_ for _ in ()).throw(requests.ConnectionError("reset")))
    monkeypatch.setattr(ing, "get_session", lambda: session)
    result = ing.refresh_symbol("AAA", date(2026, 9, 1), 2026)
    assert result["status"] == "failed" and len(session.calls) == 3
    assert (fast / "AAA.parquet").read_bytes() == before


def test_the_retries_are_bounded_at_three_attempts(fast):
    class Stop(BaseException):
        pass

    def handler(p, n):
        if n > 8:
            raise Stop()                                        # a runaway retry loop is stopped here, and the assert below fails
        raise requests.ConnectionError("down")
    session = Session(handler)
    with pytest.raises((requests.ConnectionError, Stop)):
        ing.fetch_symbol_year(session, "AAA", 2026)
    assert len(session.calls) == 3


def test_the_backoff_is_two_then_five_seconds_with_jitter_and_goes_through_tenacity(fast, monkeypatch):
    monkeypatch.setattr(ing, "BACKOFF_S", (2, 5))
    monkeypatch.setattr(ing, "BACKOFF_JITTER_S", 1.0)
    slept = []
    monkeypatch.setattr(ing, "_backoff_sleep", slept.append)
    session = Session(lambda p, n: (_ for _ in ()).throw(requests.ConnectionError("x")))
    with pytest.raises(requests.ConnectionError):
        ing.fetch_symbol_year(session, "AAA", 2026)
    assert len(slept) == 2 and 2 <= slept[0] <= 3 and 5 <= slept[1] <= 6
    assert "tenacity" in ing.__dict__ or "Retrying" in ing.__dict__


# ---------------------------------------------------------------------------------------------------------------- progress
def _many(fast, n):
    for i in range(n):
        (fast / f"S{i:03d}.parquet").write_bytes(b"x")


def test_250_symbols_give_exactly_two_progress_lines_and_one_summary(fast, monkeypatch):
    _many(fast, 250)

    def fake(symbol, refresh_from, end_year):
        i = int(symbol[1:])
        if i == 3:
            return {"symbol": symbol, "status": "failed", "error": "boom"}
        if i == 4:
            return {"symbol": symbol, "status": "skipped"}
        if i in (5, 150):
            return {"symbol": symbol, "status": "ok", "added": [("2026-10-01", "bonus"), ("2026-10-02", "split")]}
        return {"symbol": symbol, "status": "ok", "added": []}
    monkeypatch.setattr(ing, "refresh_symbol", fake)
    msgs, sink = capture()
    try:
        ing.run_refresh(date(2026, 9, 1), workers=1)
    finally:
        logger.remove(sink)
    prog = [m for lvl, m in msgs if "progress" in m]
    assert len(prog) == 2
    assert "100/250" in prog[0] and "ok 98" in prog[0] and "skipped 1" in prog[0] and "failed 1" in prog[0] and "new actions 2" in prog[0]
    assert "200/250" in prog[1] and "ok 198" in prog[1] and "new actions 4" in prog[1]
    for needle in ("elapsed", "/min", "ETA"):
        assert needle in prog[0]
    assert len([m for lvl, m in msgs if m.startswith("refresh complete")]) == 1


def test_99_symbols_give_no_progress_line(fast, monkeypatch):
    _many(fast, 99)
    monkeypatch.setattr(ing, "refresh_symbol", lambda s, f, y: {"symbol": s, "status": "ok", "added": []})
    msgs, sink = capture()
    try:
        ing.run_refresh(date(2026, 9, 1), workers=1)
    finally:
        logger.remove(sink)
    assert not [m for lvl, m in msgs if "progress" in m]


# ---------------------------------------------------------------------------------------------------------------- watchdog
def test_the_watchdog_names_a_symbol_in_flight_past_the_stall_window_and_kills_nothing(fast, monkeypatch):
    _many(fast, 2)
    monkeypatch.setattr(ing, "STALL_SECONDS", 0.25)
    release = threading.Event()

    def fake(symbol, refresh_from, end_year):
        if symbol == "S001":
            release.wait(5)
        return {"symbol": symbol, "status": "ok", "added": []}
    monkeypatch.setattr(ing, "refresh_symbol", fake)
    threading.Timer(0.8, release.set).start()
    msgs, sink = capture()
    try:
        summary = ing.run_refresh(date(2026, 9, 1), workers=2)
    finally:
        logger.remove(sink)
        release.set()
    stalls = [m for lvl, m in msgs if lvl == "WARNING" and "stall" in m.lower()]
    assert stalls and "S001" in stalls[0] and "S000" not in stalls[0]
    assert summary["failed"] == [] and not summary["gained"]          # the slow symbol finished normally: nothing was killed


def test_a_quiet_fast_run_raises_no_stall_warning(fast, monkeypatch):
    _many(fast, 5)
    monkeypatch.setattr(ing, "STALL_SECONDS", 0.25)
    monkeypatch.setattr(ing, "refresh_symbol", lambda s, f, y: {"symbol": s, "status": "ok", "added": []})
    msgs, sink = capture()
    try:
        ing.run_refresh(date(2026, 9, 1), workers=2)
    finally:
        logger.remove(sink)
    assert not [m for lvl, m in msgs if "stall" in m.lower()]


# ---------------------------------------------------------------------------------------------------------------- own log
def test_refresh_mode_writes_its_own_log_file(fast, monkeypatch):
    seed(fast, "AAA")
    monkeypatch.setattr(ing, "get_session", lambda: Session(lambda p, n: json_resp()))
    assert ing.cli(["--refresh-from", "2026-09-01"]) == 0
    logs = list((fast.parent / "logs").glob("corporate_actions_refresh_*.log"))
    assert len(logs) == 1 and "refresh complete" in logs[0].read_text(encoding="utf-8")
