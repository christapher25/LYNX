"""R26b round 2 TESTER: the timer-thread deadline on the real requests/urllib3 stack (plain and TLS), against throw-away servers on
127.0.0.1 only: keep-alive reuse, kill racing a normal finish, the session after a kill, parallel requests on one session, no leaks."""
import datetime
import gzip
import socket
import ssl
import threading
import time

import pytest
import requests

from data import ingest_corporate_actions as ing


def _cert(tmp_path):
    crypto = pytest.importorskip("cryptography")
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(1)
            .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost"), x509.IPAddress(__import__("ipaddress").ip_address("127.0.0.1"))]), False)
            .sign(key, hashes.SHA256()))
    cf, kf = tmp_path / "c.pem", tmp_path / "k.pem"
    cf.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    kf.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()))
    return str(cf), str(kf)


class Server:
    """Routes by path: /fast, /trickle (Content-Length body, 1 byte/gap, never ends), /theaders, /silent, /slow (a valid 10-byte
    body over `slow_s`), /gz (gzip bomb), /race (answers after `race_s`). keep_alive: the connection serves many requests."""

    def __init__(self, tls=None, gap=0.1, slow_s=1.0, race_s=0.0, bomb=1 << 20):
        self.gap, self.slow_s, self.race_s, self.bomb, self.tls = gap, slow_s, race_s, bomb, tls
        self.srv = socket.socket()
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(50)
        self.port = self.srv.getsockname()[1]
        self.stop = False
        self.accepted = 0
        threading.Thread(target=self.loop, daemon=True).start()

    def close(self):
        self.stop = True
        self.srv.close()

    def loop(self):
        self.srv.settimeout(0.2)
        while not self.stop:
            try:
                c, _ = self.srv.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            self.accepted += 1
            threading.Thread(target=self.handle, args=(c,), daemon=True).start()

    def handle(self, c):
        try:
            if self.tls:
                ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                ctx.load_cert_chain(*self.tls)
                if self.tls_silent:
                    time.sleep(30)
                    return
                c = ctx.wrap_socket(c, server_side=True)
            while True:
                data = c.recv(65536)
                if not data:
                    return
                path = data.split(b" ")[1].decode()
                if path == "/fast":
                    c.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n[]")
                elif path == "/trickle":
                    c.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 100000\r\n\r\n[")
                    for _ in range(600):
                        time.sleep(self.gap)
                        c.sendall(b" ")
                    return
                elif path == "/theaders":
                    for b in b"HTTP/1.1 200 OK\r\nX-A: " + b"a" * 200 + b"\r\nContent-Length: 2\r\n\r\n[]":
                        time.sleep(self.gap)
                        c.sendall(bytes([b]))
                elif path == "/silent":
                    time.sleep(30)
                    return
                elif path == "/slow":
                    c.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 10\r\n\r\n[")
                    for _ in range(8):
                        time.sleep(self.slow_s / 9)
                        c.sendall(b" ")
                    time.sleep(self.slow_s / 9)
                    c.sendall(b"]")
                elif path == "/race":
                    time.sleep(self.race_s)
                    c.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n[]")
                elif path == "/gz":
                    body = gzip.compress(b"[" + b" " * self.bomb + b"]")
                    c.sendall(b"HTTP/1.1 200 OK\r\nContent-Encoding: gzip\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
        except (OSError, ssl.SSLError, ValueError):
            pass
        finally:
            try:
                c.close()
            except OSError:
                pass

    tls_silent = False


def _get(srv, path, session, scheme="http"):
    return ing._http_get(session, f"{scheme}://127.0.0.1:{srv.port}{path}")


def _outcome(fn):
    t0 = time.monotonic()
    try:
        out = fn()
    except Exception as e:                                   # noqa: BLE001
        out = type(e).__name__
    return out, time.monotonic() - t0


@pytest.fixture
def srv():
    made = []

    def make(**kw):
        s = Server(**kw)
        made.append(s)
        return s
    yield make
    for s in made:
        s.close()


@pytest.fixture
def deadline(monkeypatch):
    monkeypatch.setattr(ing, "REQUEST_DEADLINE_S", 0.6)


def _deadline_threads():
    return [t for t in threading.enumerate() if t.name == "ca-request-deadline" and t.is_alive()]


# ------------------------------------------------------------------ TLS
@pytest.fixture
def tls(tmp_path):
    return _cert(tmp_path)


@pytest.mark.parametrize("path", ["/trickle", "/theaders"])
def test_tls_trickles_are_cut_at_the_deadline(srv, deadline, tls, path):
    s = srv(tls=tls)
    sess = requests.Session()
    sess.verify = tls[0]
    out, took = _outcome(lambda: _get(s, path, sess, "https"))
    assert out == "RequestDeadlineError" and 0.5 <= took < 1.6, (out, took)


def test_tls_fast_response_ok_and_the_connection_is_reused(srv, deadline, tls):
    s = srv(tls=tls)
    sess = requests.Session()
    sess.verify = tls[0]
    assert _get(s, "/fast", sess, "https") == b"[]" and _get(s, "/fast", sess, "https") == b"[]"
    assert s.accepted == 1


def test_tls_reused_connection_then_a_trickle_is_cut_and_the_session_still_works(srv, deadline, tls):
    s = srv(tls=tls)
    sess = requests.Session()
    sess.verify = tls[0]
    assert _get(s, "/fast", sess, "https") == b"[]"
    out, took = _outcome(lambda: _get(s, "/theaders", sess, "https"))
    assert out == "RequestDeadlineError" and took < 1.6
    assert _get(s, "/fast", sess, "https") == b"[]"


def test_tls_silent_handshake_is_bounded_by_the_connect_timeout(srv, deadline, tls, monkeypatch):
    monkeypatch.setattr(ing, "CONNECT_TIMEOUT_S", 1)
    s = srv(tls=tls)
    s.tls_silent = True
    sess = requests.Session()
    sess.verify = tls[0]
    out, took = _outcome(lambda: _get(s, "/fast", sess, "https"))
    assert took < 2.5 and out in ("RequestDeadlineError", "ConnectTimeout", "ReadTimeout", "SSLError", "ConnectionError"), (out, took)


# ------------------------------------------------------------------ plain: keep-alive, race, session after kill
def test_keep_alive_reuse_of_a_healthy_connection_is_not_killed_by_an_earlier_request_timer(srv, monkeypatch):
    monkeypatch.setattr(ing, "REQUEST_DEADLINE_S", 0.3)
    s = srv()
    sess = requests.Session()
    for _ in range(5):
        assert _get(s, "/fast", sess) == b"[]"
    time.sleep(0.5)                                              # past every old timer: none may kill the pooled socket
    assert _get(s, "/fast", sess) == b"[]" and s.accepted == 1


def test_a_cut_request_is_followed_by_a_fresh_connection_not_the_killed_one(srv, deadline):
    s = srv()
    sess = requests.Session()
    assert _get(s, "/fast", sess) == b"[]"
    out, _ = _outcome(lambda: _get(s, "/trickle", sess))
    assert out == "RequestDeadlineError"
    assert _get(s, "/fast", sess) == b"[]" and _get(s, "/fast", sess) == b"[]"
    assert s.accepted >= 2


def test_a_kill_racing_a_normal_finish_is_either_ok_or_a_deadline_error_never_a_hang_or_a_stray_kill(srv, monkeypatch):
    monkeypatch.setattr(ing, "REQUEST_DEADLINE_S", 0.05)
    s = srv(race_s=0.05)
    sess = requests.Session()
    seen = set()
    before = threading.active_count()
    for _ in range(40):
        out, took = _outcome(lambda: _get(s, "/race", sess))
        seen.add(out if isinstance(out, str) else "ok")
        assert took < 1.0
    assert seen <= {"ok", "RequestDeadlineError"}, seen
    time.sleep(0.3)
    assert not _deadline_threads() and threading.active_count() <= before + 2
    monkeypatch.setattr(ing, "REQUEST_DEADLINE_S", 5)
    assert _get(s, "/fast", sess) == b"[]"                          # whatever the race left in the pool, the next request works


def test_a_stray_kill_after_success_never_touches_a_later_request_on_the_same_pooled_socket(srv, monkeypatch):
    monkeypatch.setattr(ing, "REQUEST_DEADLINE_S", 0.4)
    s = srv()
    sess = requests.Session()
    assert _get(s, "/fast", sess) == b"[]"
    monkeypatch.setattr(ing, "REQUEST_DEADLINE_S", 5)
    out, took = _outcome(lambda: _get(s, "/slow", sess))              # in flight across the old 0.4 s deadline
    assert out == b"[        ]" or out.startswith(b"["), out
    assert took >= 0.5 and s.accepted == 1


def test_killed_requests_leave_no_threads_and_no_unbounded_growth(srv, deadline):
    s = srv()
    sess = requests.Session()
    before = threading.active_count()
    for _ in range(15):
        assert _outcome(lambda: _get(s, "/trickle", sess))[0] == "RequestDeadlineError"
    time.sleep(0.3)
    assert not _deadline_threads() and threading.active_count() <= before + 1


# ------------------------------------------------------------------ concurrency
def test_parallel_requests_on_one_session_a_kill_leaves_the_others_untouched(srv, monkeypatch):
    monkeypatch.setattr(ing, "REQUEST_DEADLINE_S", 1.5)
    s = srv(slow_s=1.2)
    sess = requests.Session()
    res = {}

    def run(name, path, delay):
        time.sleep(delay)
        res[name] = _outcome(lambda: _get(s, path, sess))
    threads = [threading.Thread(target=run, args=("bad", "/trickle", 0))]
    threads += [threading.Thread(target=run, args=(f"ok{i}", "/slow", 0.8)) for i in range(4)]   # in flight when the bad one is killed (t=1.5)
    for t in threads:
        t.start()
    for t in threads:
        t.join(15)
    assert res["bad"][0] == "RequestDeadlineError"
    for i in range(4):
        assert res[f"ok{i}"][0].startswith(b"["), res[f"ok{i}"]
        assert res[f"ok{i}"][1] >= 1.0
    assert _get(s, "/fast", sess) == b"[]"


def test_many_parallel_requests_some_killed_some_ok_each_gets_its_own_result(srv, monkeypatch):
    monkeypatch.setattr(ing, "REQUEST_DEADLINE_S", 0.6)
    s = srv()
    sess = requests.Session()
    res = {}

    def run(i):
        path = "/trickle" if i % 3 == 0 else "/fast"
        res[i] = (path, _outcome(lambda: _get(s, path, sess))[0])
    ts = [threading.Thread(target=run, args=(i,)) for i in range(18)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(20)
    assert len(res) == 18
    for i, (path, out) in res.items():
        assert out == ("RequestDeadlineError" if path == "/trickle" else b"[]"), (i, path, out)
    time.sleep(0.3)
    assert not _deadline_threads()


def test_per_thread_holders_do_not_cross(srv, monkeypatch):
    """The holder lives in a thread-local: a request on thread B must not be killed by thread A's timer."""
    monkeypatch.setattr(ing, "REQUEST_DEADLINE_S", 0.4)
    s = srv(slow_s=0.9)
    sess = requests.Session()
    res = {}
    a = threading.Thread(target=lambda: res.setdefault("a", _outcome(lambda: _get(s, "/trickle", sess))))
    a.start()
    time.sleep(0.2)
    monkeypatch.setattr(ing, "REQUEST_DEADLINE_S", 5)
    b = threading.Thread(target=lambda: res.setdefault("b", _outcome(lambda: _get(s, "/slow", sess))))
    b.start()
    a.join(10)
    b.join(10)
    assert res["a"][0] == "RequestDeadlineError" and res["b"][0].startswith(b"[")


# ------------------------------------------------------------------ cap on the real stack
def test_a_gzip_bomb_is_refused_by_decoded_size_on_the_real_stack(srv, monkeypatch):
    monkeypatch.setattr(ing, "MAX_BODY_BYTES", 10000)
    s = srv(bomb=1 << 20)
    out, took = _outcome(lambda: _get(s, "/gz", requests.Session()))
    assert out == "ValueError" and took < 2


def test_the_real_five_megabyte_cap_constant(srv):
    assert ing.MAX_BODY_BYTES == 5 * 1024 * 1024
