"""N1 network guard. Reuses R26d's session, deadline machinery and cert helper (data.ingest_corporate_actions); R26d's constants are NOT widened.

Rules (LEAD, NOTE-LEAD-N1-answers.md): https only; exact host match in N1_ALLOWED_HOSTS; no userinfo; the certificate organisation
check applies on every new connection to EACH of these hosts; a redirect to any host outside the set is refused before it connects.
www.niftyindices.com was accepted by the owner (2026-12-16 12:40, OWNER.md AL) for this host ONLY, exact match: bare niftyindices.com and every look-alike stay refused.
"""
from __future__ import annotations

import ssl
from urllib.parse import urlparse

from urllib3.util import parse_url

from data import ingest_corporate_actions as ca

N1_ALLOWED_HOSTS = frozenset({"nsearchives.nseindia.com", "www.nseindia.com", "www.nseindia.in", "www.niftyindices.com"})
# Owner decision 2026-12-16: the exact organizationName per host, no case folding, no other host or string accepted.
HOST_CERT_ORG = {
    "nsearchives.nseindia.com": "NATIONAL STOCK EXCHANGE OF INDIA LIMITED",
    "www.nseindia.com": "National Stock Exchange of India Ltd.",
    "www.nseindia.in": "National Stock Exchange of India Ltd.",
    "www.niftyindices.com": "National Stock Exchange of India Ltd.",      # owner AL: this exact string, for this host only
}
assert set(HOST_CERT_ORG) == set(N1_ALLOWED_HOSTS)
EXPECTED_CERT_ORG = ca.EXPECTED_CERT_ORG                  # kept for callers; the per-host table above is what is enforced
_REWRITE = {"nsearchives.nseindia.in": "nsearchives.nseindia.com"}      # the circular feed links the .in archive host; the .com host serves the same file


class N1HostError(ValueError):
    pass


def check_url(url: str) -> str:
    """Return url if it is https://<a host of N1_ALLOWED_HOSTS>[:443]/... as BOTH urllib.parse and urllib3 read it; else raise N1HostError."""
    if any(ch == "\\" or ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in url):
        raise N1HostError("URL with a backslash, whitespace or control character")
    try:
        std, wire = urlparse(url), parse_url(url)
    except Exception as exc:                                    # noqa: BLE001
        raise N1HostError(f"unparsable URL ({type(exc).__name__})") from exc
    hosts = {(std.hostname or "").lower(), (wire.host or "").lower()}
    if len(hosts) != 1 or not hosts <= N1_ALLOWED_HOSTS:
        raise N1HostError(f"host not approved for N1: {wire.host or std.hostname}")
    if std.scheme != "https" or wire.scheme != "https":
        raise N1HostError("not https")
    if wire.auth is not None or std.username is not None or std.password is not None or "@" in (wire.netloc or ""):
        raise N1HostError("userinfo in URL")
    if wire.port not in (None, 443):
        raise N1HostError(f"port {wire.port}")
    return url


def to_approved(url: str) -> str:
    """Map the archive host the circular feed links to its approved twin, then check the result."""
    wire = parse_url(url)
    host = (wire.host or "").lower()
    if host in _REWRITE:
        url = url.replace(wire.host, _REWRITE[host], 1)
    return check_url(url)


def check_peer_certificate(cert, host: str) -> None:
    """Exactly one subject organizationName and it equals HOST_CERT_ORG[host] exactly, for every N1 host. Raises ssl.SSLError otherwise (never loosened)."""
    expected = HOST_CERT_ORG.get((host or "").lower())
    orgs = [value for rdn in (cert or {}).get("subject", ()) for key, value in rdn if key == "organizationName"]
    if expected is None or orgs != [expected]:
        raise ssl.SSLError(f"certificate of {host} does not carry organizationName {expected!r} (found {orgs or 'none'})")


class _N1Connection(ca._GuardedHTTPSConnection):
    def connect(self):
        if (self.host or "").lower() not in N1_ALLOWED_HOSTS:
            raise N1HostError(f"connection to {self.host} refused: not an N1 host")
        super().connect()                                       # R26d's socket guard (its own cert check covers only www.nseindia.in)
        try:
            check_peer_certificate(self.sock.getpeercert() if hasattr(self.sock, "getpeercert") else None, self.host)
        except ssl.SSLError:
            ca._kill_socket(self.sock)
            raise


class _N1Pool(ca._GuardedHTTPSPool):
    ConnectionCls = _N1Connection


class _N1Adapter(ca._GuardedAdapter):
    def init_poolmanager(self, *args, **kwargs):
        super().init_poolmanager(*args, **kwargs)
        self.poolmanager.pool_classes_by_scheme = {"https": _N1Pool}      # no plain-http pool: an http:// URL cannot connect


def make_session():
    """R26d's warmed-up session with the N1 adapter mounted for https and http (http has no pool class, so it fails)."""
    session = ca.get_session()
    adapter = _N1Adapter()
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session._ca_guarded = True                                  # stop R26d mounting its own adapter over ours
    return session


def get(session, url: str, **kw) -> bytes:
    """GET through R26d's _http_get (deadline, size cap, redirect hops) after the N1 URL check."""
    return ca._http_get(session, check_url(url), **kw)
