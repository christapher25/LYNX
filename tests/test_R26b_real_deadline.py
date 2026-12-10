"""R26b round 2: the total deadline on the REAL requests/urllib3 stack, against a throw-away server on 127.0.0.1 only (no outside network).
A fake iter_content cannot show this: the real iter_content(8192) blocks inside recv, and every trickled byte resets the socket timeout."""
import socket
import threading
import time

import pytest
import requests

from data import ingest_corporate_actions as ing

DEADLINE = 0.6


def serve(mode, gap=0.2, n=60):
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(5)

    def handle(c):
        try:
            c.recv(65536)
            if mode == "fast":
                c.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\n[]")
            elif mode == "body":                                     # Content-Length body, one byte per gap
                c.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 100000\r\n\r\n[")
                for _ in range(n):
                    time.sleep(gap)
                    c.sendall(b" ")
            elif mode == "headers":                                  # the header block itself trickles
                for b in b"HTTP/1.1 200 OK\r\nX-A: " + b"a" * 80 + b"\r\nContent-Length: 2\r\n\r\n[]":
                    time.sleep(gap)
                    c.sendall(bytes([b]))
            elif mode == "chunked":
                c.sendall(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n")
                for _ in range(n):
                    time.sleep(gap)
                    c.sendall(b"1\r\n \r\n")
            elif mode == "keepalive":                                # one connection, two requests: the second one trickles its headers
                c.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n[]")
                c.recv(65536)
                for b in b"HTTP/1.1 200 OK\r\nX-A: " + b"a" * 80 + b"\r\nContent-Length: 2\r\n\r\n[]":
                    time.sleep(gap)
                    c.sendall(bytes([b]))
            elif mode == "silent":                                   # accepts and never answers
                time.sleep(n * gap)
        except OSError:
            pass
        finally:
            try:
                c.close()
            except OSError:
                pass

    def loop():
        srv.settimeout(0.2)
        t_end = time.monotonic() + 20
        while time.monotonic() < t_end:
            try:
                c, _ = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            threading.Thread(target=handle, args=(c,), daemon=True).start()
        srv.close()
    threading.Thread(target=loop, daemon=True).start()
    return srv.getsockname()[1], srv


def timed(mode, monkeypatch, session=None, **kw):
    monkeypatch.setattr(ing, "REQUEST_DEADLINE_S", DEADLINE)
    port, srv = serve(mode, **kw)
    t0 = time.monotonic()
    try:
        try:
            out = ing._http_get(session or requests.Session(), f"http://127.0.0.1:{port}/x")
        except Exception as e:                                       # noqa: BLE001
            out = type(e).__name__
    finally:
        srv.close()
    return out, time.monotonic() - t0


@pytest.mark.parametrize("mode", ["body", "headers", "chunked", "silent"])
def test_a_trickle_or_a_silent_server_is_cut_within_the_deadline_plus_one_second(mode, monkeypatch):
    out, took = timed(mode, monkeypatch)
    assert out == "RequestDeadlineError" and DEADLINE - 0.05 <= took < DEADLINE + 1.0, (out, took)


def test_a_fast_response_is_unaffected(monkeypatch):
    out, took = timed("fast", monkeypatch)
    assert out == b"[]" and took < DEADLINE


def test_the_timer_never_fires_after_success_and_no_thread_is_left(monkeypatch):
    kills = []
    monkeypatch.setattr(ing, "_kill_socket", lambda s: kills.append(s))
    before = threading.active_count()
    out, _ = timed("fast", monkeypatch)
    assert out == b"[]"
    time.sleep(DEADLINE + 0.4)                                       # past the deadline: a stray timer would fire now
    assert kills == []
    assert threading.active_count() <= before + 0                   # the server's own daemon threads end by themselves; the timer was joined


@pytest.mark.parametrize("mode", ["body", "headers"])
def test_no_thread_is_left_after_a_cut_request(mode, monkeypatch):
    out, _ = timed(mode, monkeypatch)
    assert out == "RequestDeadlineError"
    time.sleep(0.5)
    assert not [t for t in threading.enumerate() if "deadline" in t.name.lower()]


def test_the_session_is_usable_after_a_cut_request_with_a_fresh_connection(monkeypatch):
    s = requests.Session()
    out, _ = timed("body", monkeypatch, session=s)
    assert out == "RequestDeadlineError"
    out2, _ = timed("fast", monkeypatch, session=s)
    assert out2 == b"[]"


def test_a_deadline_that_expires_before_any_socket_exists_kills_the_socket_the_moment_it_appears():
    holder = ing._DeadlineHolder()
    holder.expire()
    a, b = socket.socketpair()
    try:
        holder.set_sock(a)
        assert a.fileno() == -1                                      # closed at once
    finally:
        b.close()


def test_a_holder_that_finished_never_kills():
    holder = ing._DeadlineHolder()
    a, b = socket.socketpair()
    try:
        holder.set_sock(a)
        holder.finish()
        holder.expire()
        assert a.fileno() != -1
    finally:
        a.close()
        b.close()


def test_through_fetch_symbol_year_a_trickled_body_fails_the_attempt_and_three_attempts_fail_the_symbol(monkeypatch):
    monkeypatch.setattr(ing, "REQUEST_DEADLINE_S", 0.4)
    monkeypatch.setattr(ing, "REQUEST_DELAY", 0)
    monkeypatch.setattr(ing, "BACKOFF_S", (0, 0))
    monkeypatch.setattr(ing, "BACKOFF_JITTER_S", 0)
    port, srv = serve("body")
    s = requests.Session()
    real_get = ing._http_get
    monkeypatch.setattr(ing, "_http_get", lambda sess, url, params=None, headers=None: real_get(sess, f"http://127.0.0.1:{port}/x"))
    t0 = time.monotonic()
    try:
        with pytest.raises(requests.Timeout):
            ing.fetch_symbol_year(s, "AAA", 2026)
    finally:
        srv.close()
    assert time.monotonic() - t0 < 3 * 0.4 + 1.5


def test_a_reused_keep_alive_connection_is_covered_too(monkeypatch):
    monkeypatch.setattr(ing, "REQUEST_DEADLINE_S", DEADLINE)
    port, srv = serve("keepalive")
    s = requests.Session()
    try:
        assert ing._http_get(s, f"http://127.0.0.1:{port}/a") == b"[]"        # connects, and the pool keeps the connection
        t0 = time.monotonic()
        with pytest.raises(ing.RequestDeadlineError):
            ing._http_get(s, f"http://127.0.0.1:{port}/b")                   # reuses it: no connect() happens, only getresponse()
        assert time.monotonic() - t0 < DEADLINE + 1.0
    finally:
        srv.close()
