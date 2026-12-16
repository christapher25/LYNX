"""R27-N1: host guard, certificate check and discovery parsing. No network."""
from __future__ import annotations

import json
import ssl
from datetime import date

import pytest

from constituents import discover as D
from constituents import fetch as F

OK = [("https://nsearchives.nseindia.com/content/indices/ind_nifty50list.csv"), "https://www.nseindia.com/x", "https://www.nseindia.in/api/circulars?a=1",
      "https://www.nseindia.in:443/x", "https://www.niftyindices.com/Index_Contituent/x.pdf", "https://WWW.NIFTYINDICES.COM/x"]
BAD = ["http://www.nseindia.in/x", "https://niftyindices.com/x", "https://www.niftyindices.com.evil.com/x", "https://evilwww.niftyindices.com/x", "https://archives.niftyindices.com/x",
       "http://www.niftyindices.com/x", "https://www.niftyindices.com:8443/x", "https://nsearchives.nseindia.in/x",
       "https://www.nseindia.in.evil.com/x", "https://evil.com/www.nseindia.in", "https://user@www.nseindia.in/x", "https://www.nseindia.in:8443/x",
       "https://www.nseindia.in\\@evil.com/x", "https://www.nseindia.in /x", "https://WWW.NSEINDIA.IN.evil.com/", "ftp://www.nseindia.in/x", ""]


@pytest.mark.parametrize("u", OK)
def test_approved_urls_pass(u):
    assert F.check_url(u) == u


@pytest.mark.parametrize("u", BAD)
def test_every_other_url_is_refused(u):
    with pytest.raises(F.N1HostError):
        F.check_url(u)


def test_the_circular_feed_archive_host_is_rewritten_to_the_approved_one_and_nothing_else_is():
    assert F.to_approved("https://nsearchives.nseindia.in/content/circulars/FAOP1.pdf") == "https://nsearchives.nseindia.com/content/circulars/FAOP1.pdf"
    with pytest.raises(F.N1HostError):
        F.to_approved("https://niftyindices.com/content/x.pdf")


def _cert(*orgs):
    return {"subject": tuple((("organizationName", o),) for o in orgs)}


NSE_LTD, NSE_LIMITED = "National Stock Exchange of India Ltd.", "NATIONAL STOCK EXCHANGE OF INDIA LIMITED"


def test_the_per_host_organisation_table_is_the_owners_decision():
    assert F.HOST_CERT_ORG == {"nsearchives.nseindia.com": NSE_LIMITED, "www.nseindia.com": NSE_LTD, "www.nseindia.in": NSE_LTD,
                              "www.niftyindices.com": NSE_LTD}


@pytest.mark.parametrize("host", sorted(F.N1_ALLOWED_HOSTS))
def test_the_certificate_organisation_is_an_exact_match_for_each_n1_host(host):
    right, wrong = F.HOST_CERT_ORG[host], (NSE_LTD if F.HOST_CERT_ORG[host] == NSE_LIMITED else NSE_LIMITED)
    F.check_peer_certificate(_cert(right), host)
    for bad in (_cert(wrong), _cert(right.upper() if right != right.upper() else right.title()), _cert(right + " "), _cert("Someone Else"), _cert(),
                _cert(right, "Other"), _cert(right, right), None, {}):
        with pytest.raises(ssl.SSLError):
            F.check_peer_certificate(bad, host)


def test_niftyindices_accepts_only_the_exact_owner_string_and_no_other_host_borrows_it():
    F.check_peer_certificate(_cert(NSE_LTD), "www.niftyindices.com")
    for bad in ("National Stock Exchange of India Ltd", "NATIONAL STOCK EXCHANGE OF INDIA LIMITED", "National Stock Exchange of India Ltd. ", "NSE Indices Limited"):
        with pytest.raises(ssl.SSLError):
            F.check_peer_certificate(_cert(bad), "www.niftyindices.com")
    assert F.HOST_CERT_ORG["www.niftyindices.com"] == "National Stock Exchange of India Ltd."
    assert F.N1_ALLOWED_HOSTS == {"nsearchives.nseindia.com", "www.nseindia.com", "www.nseindia.in", "www.niftyindices.com"}


def test_a_host_outside_the_table_has_no_acceptable_certificate():
    with pytest.raises(ssl.SSLError):
        F.check_peer_certificate(_cert(NSE_LTD), "niftyindices.com")


def test_a_connection_to_a_host_outside_the_set_is_refused_before_connecting():
    c = F._N1Connection("niftyindices.com", 443)
    with pytest.raises(F.N1HostError):
        c.connect()
    c2 = F._N1Connection("nsearchives.nseindia.in", 443)          # the .in archive host is not an N1 host either
    with pytest.raises(F.N1HostError):
        c2.connect()


def test_r26d_constants_are_not_widened():
    from data import ingest_corporate_actions as ca
    assert ca.ALLOWED_HOSTS == frozenset({"www.nseindia.com", "www.nseindia.in"}) and ca.CERT_CHECKED_HOSTS == frozenset({"www.nseindia.in"})


def test_n1_session_uses_the_n1_adapter_and_no_http_pool(monkeypatch):
    import requests
    monkeypatch.setattr(F.ca, "get_session", lambda: requests.Session())
    s = F.make_session()
    assert isinstance(s.get_adapter("https://www.nseindia.in/x"), F._N1Adapter)
    assert s._ca_guarded is True
    assert s.get_adapter("https://x").poolmanager.pool_classes_by_scheme == {"https": F._N1Pool}


# ---- discovery -------------------------------------------------------------------------------------------
def _feed(rows):
    return json.dumps({"data": [{"cirDate": d, "circDepartment": "Futures & Options", "sub": s, "circFilelink": l, "circFilename": l.rsplit("/", 1)[1]} for d, s, l in rows]})


def test_feed_url_uses_the_camel_case_parameters_the_feed_honours():
    assert D.feed_url(date(2020, 3, 1), date(2020, 3, 31)) == "https://www.nseindia.in/api/circulars?fromDate=01-03-2020&toDate=31-03-2020"
    with pytest.raises(ValueError):
        D.feed_url(date(2020, 3, 2), date(2020, 3, 1))


def test_parse_keeps_only_index_change_subjects_and_rewrites_links():
    raw = _feed([("20200316", "Change in the Constituents of Indices", "https://nsearchives.nseindia.in/content/circulars/FAOP1.pdf"),
                 ("20200313", "Change in the Constituents of Indices", "https://nsearchives.nseindia.in/content/circulars/FAOP0.pdf"),
                 ("20200314", "Margin changes", "https://nsearchives.nseindia.in/content/circulars/CMPT9.pdf")])
    rows = D.parse_feed(raw)
    assert [r["date"] for r in rows] == [date(2020, 3, 13), date(2020, 3, 16)]
    assert all(r["url"].startswith("https://nsearchives.nseindia.com/") for r in rows)


def test_a_candidate_on_a_foreign_host_fails_loudly():
    with pytest.raises(F.N1HostError):
        D.parse_feed(_feed([("20200316", "Change in the Constituents of Indices", "https://niftyindices.com/a.pdf")]))


def test_a_feed_without_data_raises_and_the_range_is_enforced_on_rows():
    with pytest.raises(ValueError):
        D.parse_feed('{"error":true,"status":500}')
    rows = D.parse_feed(_feed([("20200316", "Change in the Constituents of Indices", "https://nsearchives.nseindia.in/content/circulars/F.pdf")]))
    assert D.in_range(rows, date(2020, 4, 1), date(2020, 4, 30)) == []


def test_a_long_range_is_refused_by_the_script(capsys):
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from scripts import n1_discover
    assert n1_discover.main(["--from", "2015-01-01", "--to", "2020-01-01"]) == 2
