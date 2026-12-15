"""R26d TESTER: edge cases and security checks for the CA breaker, the redirect allowlist and the exit file. No network, tmp_path only."""
from __future__ import annotations

import json
import threading

import pytest
import requests
from urllib3.util import parse_url

from data import ingest_corporate_actions as ing
from scripts import run_job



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
    "https://nseindia.in/x", "https://www.nseindia.com.evil.com/x", "https://evil.com#@www.nseindia.com/x",
    "https://evil.com?@www.nseindia.com/", "//evil.com/x", "https://www.nseindia.com%2f@evil.com/", "http://www.nseindia.com/x",
    "https://WWW.NSEINDIA.COM./x", "https://nseindia.com/x", "ftp://www.nseindia.com/x", "https://www.nseindia.com\t.evil.com/x"])
def test_foreign_or_odd_redirect_targets_are_refused_with_no_second_request(loc):
    s, exc = _follow(loc)
    assert isinstance(exc, ing.RedirectError) and len(s.urls) == 1


@pytest.mark.parametrize("loc", ["https://evil.com\\@www.nseindia.com/x"])
def test_the_host_checked_is_the_host_requests_connects_to(loc):
    s, exc = _follow(loc)
    for url in s.urls[1:]:                      # any second request must really go to NSE
        assert _real_host(url) in ing.ALLOWED_HOSTS, url


def test_a_port_other_than_443_or_userinfo_on_the_nse_host_is_refused():
    for loc in ("https://www.nseindia.com:8443/x", "https://user@www.nseindia.com/x", "https://www.nseindia.com:@evil.com/x"):
        s, exc = _follow(loc)
        assert isinstance(exc, ing.RedirectError) and len(s.urls) == 1, loc


def test_plain_same_host_targets_are_still_followed():
    for loc in ("/api/y", "https://www.nseindia.com/api/y?a=1#f", "https://WWW.NseIndia.com:443/y", "api/z"):
        s, exc = _follow(loc)
        assert exc is None and len(s.urls) == 2, (loc, exc)


def test_fuzz_nothing_the_guard_lets_through_connects_anywhere_but_nse():
    import random
    rng = random.Random(26)
    toks = ["https://", "http://", "//", "www.nseindia.com", "evil.com", "nseindia.com", ".", ":", "443", "8443", "@", "\\\\", "\\", "#", "?",
            "/", "%2f", "%40", "%5c", "\t", " ", "\x00", "\u2024", "\uff0e", "[::1]", "127.0.0.1", "..", "user", "pw", ";"]
    hits = 0
    for _ in range(20000):
        loc = "".join(rng.choice(toks) for _ in range(rng.randint(1, 7)))
        s, exc = _follow(loc)
        for url in s.urls[1:]:
            hits += 1
            assert _real_host(url) in ing.ALLOWED_HOSTS, (loc, url)
            assert parse_url(url).scheme == "https" and parse_url(url).port in (None, 443), (loc, url)
    assert hits > 0                                   # the fuzz did let some targets through, so the check above ran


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


def test_an_unexpected_error_in_the_probe_path_never_leaves_workers_blocked(breaker, monkeypatch):
    def boom(h, p):
        raise RuntimeError("resolver bug")
    monkeypatch.setattr(ing, "_getaddrinfo", boom)
    try:
        _fail(breaker, 20)
    except Exception:                           # raising is allowed; leaving the workers blocked is not
        pass
    assert breaker.stopped or breaker.gate.is_set()
    with pytest.raises(ing.BreakerOpen):
        breaker.before_request() if breaker.stopped else (_ for _ in ()).throw(ing.BreakerOpen())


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


# ---- round 2: ALLOWED_HOSTS ---------------------------------------------------------------------------------------
def test_allowed_hosts_is_exactly_the_one_nse_host_and_immutable():
    assert ing.ALLOWED_HOSTS == frozenset({"www.nseindia.com", "www.nseindia.in"}) and isinstance(ing.ALLOWED_HOSTS, frozenset)
    assert "nseindia.in" not in ing.ALLOWED_HOSTS and "nseindia.com" not in ing.ALLOWED_HOSTS


@pytest.mark.parametrize("host", ["nseindia.in", "www.nseindia.in.", "www.nseindia.in.evil.net", "evil-nseindia.in", "www.nseindia.co.in", "nseindia.com", "api.www.nseindia.com", "www.nseindia.com.", "", "wwwxnseindia.com",
                                  "www.nseindia.com.evil.net", "evil-www.nseindia.com", "www.nseindia.co"])
def test_only_the_exact_allowed_host_passes_the_check(host):
    with pytest.raises(ing.RedirectError):
        ing._check_redirect_target(f"https://{host}/x")


def test_one_parser_disagreeing_is_refused_in_either_direction(monkeypatch):
    class W:
        def __init__(self, host): self.host, self.auth, self.netloc, self.scheme, self.port = host, None, host, "https", None
    ing._check_redirect_target("https://www.nseindia.com/x")                       # baseline passes
    monkeypatch.setattr(ing, "parse_url", lambda t: W("evil.com"))
    with pytest.raises(ing.RedirectError):
        ing._check_redirect_target("https://www.nseindia.com/x")                   # urlparse says NSE, urllib3 says evil
    monkeypatch.setattr(ing, "parse_url", lambda t: W(None))
    with pytest.raises(ing.RedirectError):
        ing._check_redirect_target("https://www.nseindia.com/x")                   # urllib3 reads no host


def test_adding_a_host_to_the_constant_is_the_only_thing_that_opens_it(monkeypatch):
    monkeypatch.setattr(ing, "ALLOWED_HOSTS", frozenset({"www.nseindia.com", "www.nseindia.in", "www.nseindia.co.in"}))
    ing._check_redirect_target("https://www.nseindia.co.in/x")
    with pytest.raises(ing.RedirectError):
        ing._check_redirect_target("https://www.nseindia.co.in:8443/x")             # the port, userinfo and scheme rules still apply
    with pytest.raises(ing.RedirectError):
        ing._check_redirect_target("http://www.nseindia.co.in/x")


# ---- round 3: certificate organisation check, against a REAL local TLS server (own CA, no network) ---------------------
import datetime
import http.server
import ipaddress
import ssl
import threading

import requests as _rq


def _make_pki(tmp_path, orgs):
    """A CA plus a leaf for localhost whose subject carries the given organisationName values (each in its own RDN)."""
    pytest.importorskip("cryptography", reason="cryptography is not in requirements/base.txt")
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    now = datetime.datetime.now(datetime.timezone.utc)

    def key(): return ec.generate_private_key(ec.SECP256R1())
    ca_key, leaf_key = key(), key()
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Test CA")])
    ca = (x509.CertificateBuilder().subject_name(ca_name).issuer_name(ca_name).public_key(ca_key.public_key())
          .serial_number(1).not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=2))
          .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True).sign(ca_key, hashes.SHA256()))
    attrs = [x509.NameAttribute(NameOID.ORGANIZATION_NAME, o) for o in orgs] + [x509.NameAttribute(NameOID.COMMON_NAME, "localhost")]
    leaf_name = x509.Name(attrs)
    leaf = (x509.CertificateBuilder().subject_name(leaf_name).issuer_name(ca_name).public_key(leaf_key.public_key())
            .serial_number(2).not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=2))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
                           critical=False).sign(ca_key, hashes.SHA256()))
    enc = serialization.Encoding.PEM
    (tmp_path / "ca.pem").write_bytes(ca.public_bytes(enc))
    (tmp_path / "leaf.pem").write_bytes(leaf.public_bytes(enc))
    (tmp_path / "leaf.key").write_bytes(leaf_key.private_bytes(enc, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return str(tmp_path / "ca.pem"), str(tmp_path / "leaf.pem"), str(tmp_path / "leaf.key")


class _H(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        body = b"[]"
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

    def log_message(self, *a): pass


@pytest.fixture
def tls_server(tmp_path, monkeypatch):
    started = []

    def start(orgs, checked=True, org="National Stock Exchange of India Ltd."):
        ca, leaf, key = _make_pki(tmp_path, orgs)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); ctx.load_cert_chain(leaf, key)
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _H)
        srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        started.append(srv)
        monkeypatch.setattr(ing, "CERT_CHECKED_HOSTS", frozenset({"127.0.0.1"}) if checked else frozenset())
        monkeypatch.setattr(ing, "EXPECTED_CERT_ORG", org)
        s = _rq.Session(); s.verify = ca
        return s, f"https://127.0.0.1:{srv.server_address[1]}/api"
    yield start
    for srv in started:
        srv.shutdown(); srv.server_close()


def test_a_certificate_with_the_expected_organisation_is_accepted_over_real_tls(tls_server):
    s, url = tls_server(["National Stock Exchange of India Ltd."])
    assert ing._http_get(s, url) == b"[]"
    assert ing._http_get(s, url) == b"[]"             # a second request (reused or new connection) also works


@pytest.mark.parametrize("orgs", [[], ["Some Other Ltd."], ["national stock exchange of india ltd."], ["National Stock Exchange of India Ltd"],
                                  ["National Stock Exchange of India Ltd.", "Other"], ["National Stock Exchange of India Ltd.",
                                                                                         "National Stock Exchange of India Ltd."]])
def test_a_wrong_missing_or_doubled_organisation_is_refused_over_real_tls_and_counts_for_the_breaker(tls_server, orgs):
    s, url = tls_server(orgs)
    with pytest.raises(_rq.exceptions.SSLError) as ei:
        ing._http_get(s, url)
    assert ing.is_connection_class(ei.value)
    with pytest.raises(_rq.exceptions.SSLError):      # and the next attempt, on a fresh connection, is refused too
        ing._http_get(s, url)


def test_a_host_outside_the_checked_set_is_not_checked(tls_server):
    s, url = tls_server(["Some Other Ltd."], checked=False)
    assert ing._http_get(s, url) == b"[]"


def test_tls_verification_still_fails_for_an_untrusted_ca_even_with_the_right_organisation(tls_server):
    s, url = tls_server(["National Stock Exchange of India Ltd."])
    s.verify = True                                   # the system store does not hold the test CA
    with pytest.raises(_rq.exceptions.SSLError):
        ing._http_get(s, url)


def test_the_guard_fails_closed_when_there_is_no_peer_certificate_object():
    for cert in (None, {}, {"subject": ()}, {"subject": (((("commonName", "x"),),))}):
        with pytest.raises(ssl.SSLError):
            ing.check_peer_certificate(cert, "www.nseindia.in")
    ing.check_peer_certificate(None, "www.nseindia.com")           # not a checked host
    ing.check_peer_certificate({"subject": ((("organizationName", "National Stock Exchange of India Ltd."),),)}, "www.nseindia.in")


def test_the_production_constants_name_the_owner_approved_host_and_organisation():
    assert ing.CERT_CHECKED_HOSTS == frozenset({"www.nseindia.in"})
    assert ing.EXPECTED_CERT_ORG == "National Stock Exchange of India Ltd."
    assert ing.NSE_HOST == "www.nseindia.in" and ing.NSE_BASE == "https://www.nseindia.in"
