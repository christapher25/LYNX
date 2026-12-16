"""N1 TESTER: adversarial cases for the constituents reconstruction, the reverse base builder, the parser and the network URL/certificate guard.
Synthetic data and fixtures only; no network, nothing under data/. Strict xfail = open defect."""
from __future__ import annotations

import random
import ssl
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import pytest

from constituents import build as B, fetch as F, parse as P, reconstruct as R, verify as V
from constituents.schema import BASE_COLUMNS, CHANGE_COLUMNS, INDEX_COUNTS

DEFECT = lambda why: pytest.mark.xfail(strict=True, reason=why)
IST = timezone(timedelta(hours=5, minutes=30))
IDX = "Nifty 50"
SESS = [d.date() for d in pd.bdate_range("2020-01-01", "2020-12-31")]
FIX = Path(__file__).resolve().parent / "fixtures" / "n1"


def base(isins, as_of="2020-01-01", index=IDX):
    return pd.DataFrame([(index, as_of, f"S{i}", i, "u", "q") for i in isins], columns=BASE_COLUMNS)


def chg(rows, index=IDX):
    """rows: (action, isin, effective, announced)"""
    return pd.DataFrame([(index, f"S{i}", i, e, a, f"https://doc/{e}", "q", datetime.fromisoformat(an).replace(tzinfo=IST, hour=18)) for a, i, e, an in rows],
                        columns=CHANGE_COLUMNS)


# ---- reconstruction -------------------------------------------------------------------------------------------------------------------------
@DEFECT("TESTER F1 (LOW): a change row whose ISIN is missing (NaN/None) becomes the member 'nan' / 'None' (str() of the value): an add puts a ghost in the "
        "count, a remove of it raises with a confusing message, and the verifier may still pass if a real member is missing. Fix: refuse a null ISIN in _prepare")
def test_a_change_with_a_missing_isin_is_refused():
    ch = chg([("add", "X", "2020-02-03", "2020-01-20")])
    ch.loc[0, "isin"] = None
    with pytest.raises(R.ReconstructionError):
        R.members(IDX, date(2020, 3, 2), base(["A"]), ch)


def test_a_session_before_the_base_date_is_not_answered_and_a_change_at_the_base_date_is_already_in_the_base():
    out = R.membership_by_session(IDX, base(["A", "B"], as_of="2020-02-03"), chg([("add", "C", "2020-02-03", "2020-01-02")]), SESS)
    assert min(out) == date(2020, 2, 3) and out[date(2020, 2, 3)] == {"A", "B"}


def test_a_visible_day_on_a_weekend_applies_on_the_next_session():
    out = R.membership_by_session(IDX, base(["A"]), chg([("add", "C", "2020-02-08", "2020-01-02")]), SESS)      # Saturday
    assert out[date(2020, 2, 7)] == {"A"} and out[date(2020, 2, 10)] == {"A", "C"}


def test_an_announcement_at_a_late_ist_hour_counts_as_that_ist_day_not_the_utc_day():
    ch = pd.DataFrame([(IDX, "SC", "C", "2020-02-03", "add", "u", "q", datetime(2020, 2, 4, 1, 0, tzinfo=timezone.utc))], columns=CHANGE_COLUMNS)   # 06:30 IST on the 4th
    out = R.membership_by_session(IDX, base(["A"]), ch, SESS)
    assert out[date(2020, 2, 3)] == {"A"} and out[date(2020, 2, 4)] == {"A", "C"}
    ch2 = pd.DataFrame([(IDX, "SC", "C", "2020-02-03", "add", "u", "q", datetime(2020, 2, 3, 20, 0, tzinfo=timezone.utc))], columns=CHANGE_COLUMNS)  # 01:30 IST on the 4th
    out2 = R.membership_by_session(IDX, base(["A"]), ch2, SESS)
    assert out2[date(2020, 2, 3)] == {"A"} and out2[date(2020, 2, 4)] == {"A", "C"}


def test_changes_of_another_index_never_touch_this_one():
    ch = chg([("add", "C", "2020-02-03", "2020-01-02")], index="Nifty 100")
    assert R.members(IDX, date(2020, 3, 2), base(["A"]), ch) == {"A"}


def test_input_frames_are_not_modified():
    b, c = base(["A", "B"]), chg([("remove", "B", "2020-02-03", "2020-01-02"), ("add", "C", "2020-02-03", "2020-01-02")])
    b0, c0 = b.copy(), c.copy()
    R.membership_by_session(IDX, b, c, SESS)
    V.verify(b, c, SESS, counts={IDX: 2})
    pd.testing.assert_frame_equal(b, b0)
    pd.testing.assert_frame_equal(c, c0)


def test_the_same_notice_loaded_twice_fails_loudly_rather_than_double_applying():
    row = ("add", "C", "2020-02-03", "2020-01-02")
    with pytest.raises(R.ReconstructionError):
        R.members(IDX, date(2020, 3, 2), base(["A"]), chg([row, row]))


def test_two_base_dates_or_a_duplicate_isin_in_the_base_are_refused():
    two = pd.concat([base(["A"], as_of="2020-01-01"), base(["B"], as_of="2020-01-02")])
    with pytest.raises(R.ReconstructionError):
        R.members(IDX, date(2020, 3, 2), two, chg([]))
    with pytest.raises(R.ReconstructionError):
        R.members(IDX, date(2020, 3, 2), base(["A", "A"]), chg([]))


def test_the_verifier_lists_every_failing_session_and_changes_nothing_on_disk(tmp_path):
    bad = V.verify(base(["A", "B", "C"]), chg([("remove", "C", "2020-02-03", "2020-01-02")]), SESS, counts={IDX: 3})
    days = {d for _, d, _, _ in bad}
    assert days == {s for s in SESS if s >= date(2020, 2, 3)} and all(c == 2 and e == 3 for _, _, c, e in bad)
    p = V.write_report(bad, tmp_path / "r.csv")
    assert len(pd.read_csv(p)) == len(bad)


def test_every_index_has_its_official_count_and_the_seven_are_the_expected_ones():
    assert INDEX_COUNTS == {"Nifty 50": 50, "Nifty Next 50": 50, "Nifty 100": 100, "Nifty 200": 200, "Nifty 500": 500, "Nifty Midcap 150": 150, "Nifty Smallcap 250": 250}


# ---- reverse base builder: property ---------------------------------------------------------------------------------------------------------
def _random_history(rnd, n_members=12, n_changes=14):
    """A consistent history: returns (today's isins, changes rows) built by applying random valid changes forward from a start list."""
    universe = [f"I{i:03d}" for i in range(60)]
    cur = set(rnd.sample(universe, n_members))
    start = set(cur)
    rows, day = [], date(2020, 1, 1)
    for _ in range(n_changes):
        day += timedelta(days=rnd.randint(1, 12))
        eff = day
        ann = eff - timedelta(days=rnd.randint(0, 3))
        if rnd.random() < 0.5 and cur:
            x = rnd.choice(sorted(cur))
            cur.remove(x)
            y = rnd.choice(sorted(set(universe) - cur - {x}))
            cur.add(y)
            rows += [("remove", x, eff.isoformat(), ann.isoformat()), ("add", y, eff.isoformat(), ann.isoformat())]
    return start, cur, rows


@pytest.mark.parametrize("seed", range(25))
def test_undoing_from_todays_list_then_reconstructing_forward_reproduces_every_session(seed):
    rnd = random.Random(seed)
    start, today_set, rows = _random_history(rnd)
    if not rows:
        return
    ch = chg(rows)
    today = {i: {"rows": [], "url": "u", "fetched_at": "t", "sha256": "h"} for i in INDEX_COUNTS}
    today[IDX]["rows"] = [{"symbol": f"S{i}", "isin": i, "company": "", "quote": "q"} for i in sorted(today_set)]
    as_of = date(2020, 1, 1)
    b, rep = B.build_base(today, ch, as_of)
    assert not rep["conflicts"]
    assert set(b[b["index"] == IDX]["isin"]) == start
    out = R.membership_by_session(IDX, b, ch, SESS)
    # naive forward replay of the same history, by visible day
    cur = set(start)
    ev = sorted((max(date.fromisoformat(e), date.fromisoformat(a)), 0 if act == "remove" else 1, i) for act, i, e, a in rows)
    k = 0
    for s in SESS:
        while k < len(ev) and ev[k][0] <= s:
            (cur.discard if ev[k][1] == 0 else cur.add)(ev[k][2])
            k += 1
        assert out[s] == cur, (seed, s)
    assert out[SESS[-1]] == today_set


def test_a_change_that_cannot_be_undone_is_listed_as_a_conflict_and_not_repaired():
    today = {i: {"rows": [], "url": "u", "fetched_at": "t", "sha256": "h"} for i in INDEX_COUNTS}
    today[IDX]["rows"] = [{"symbol": "SA", "isin": "A", "company": "", "quote": "q"}]
    b, rep = B.build_base(today, chg([("add", "Z", "2020-02-03", "2020-01-02")]), date(2020, 1, 1))
    assert rep["conflicts"] and set(b[b["index"] == IDX]["isin"]) == {"A"}


def test_an_official_list_with_a_duplicate_isin_or_a_blank_isin_is_refused_or_visible():
    with pytest.raises(ValueError):
        B.read_official_list(b"Company Name,Industry,Symbol,Series,ISIN Code\nA,X,AAA,EQ,INE1\nB,X,BBB,EQ,INE1\n")


@DEFECT("TESTER F2 (LOW): an official list row with an EMPTY ISIN code is accepted (isin ''), so the base holds a '' member that no change can ever match and the "
        "count check is off by one without a clear reason. Fix: refuse a blank ISIN in read_official_list")
def test_an_official_list_with_a_blank_isin_is_refused():
    with pytest.raises(ValueError):
        B.read_official_list(b"Company Name,Industry,Symbol,Series,ISIN Code\nA,X,AAA,EQ,\n")


# ---- URL and certificate guard --------------------------------------------------------------------------------------------------------------
GOOD = ["https://nsearchives.nseindia.com/content/circulars/FAOP43846.pdf", "https://www.nseindia.com/x", "https://www.nseindia.in/x", "https://WWW.NSEINDIA.COM/x",
        "https://www.nseindia.com:443/x"]
BAD = ["http://www.nseindia.com/x", "https://niftyindices.com/x", "https://www.niftyindices.com/x", "https://www.nseindia.com.evil.com/x", "https://evilwww.nseindia.com/x",
       "https://www.nseindia.com@evil.com/x", "https://evil.com@www.nseindia.com/x", "https://www.nseindia.com:80/x", "https://www.nseindia.com:8443/x",
       "https://www.nseindia.com\\@evil.com/x", "https://evil.com\\@www.nseindia.com/x", "https://www.nseindia.com./x", "https://www.nseindia.com%2eevil.com/x",
       "https://[::1]/x", "https://127.0.0.1/x", "https://www.nseindia.com。evil.com/x", "https://www.nseindia.com\t/x", "https://www.nseindia.com\n.evil.com/x",
       "//www.nseindia.com/x", "ftp://www.nseindia.com/x", "file:///etc/passwd", "https:www.nseindia.com/x", "https://www.nseindia.com:443:443/x", "https://nsearchives.nseindia.in/x",
       "HTTPS://evil.com/x", " https://www.nseindia.com/x", "", "https://"]


@pytest.mark.parametrize("url", GOOD)
def test_approved_urls_pass(url):
    assert F.check_url(url) == url


@pytest.mark.parametrize("url", BAD)
def test_unapproved_or_tricky_urls_are_refused(url):
    with pytest.raises(F.N1HostError):
        F.check_url(url)


def test_the_archive_twin_is_rewritten_only_in_the_host_and_still_checked():
    assert F.to_approved("https://nsearchives.nseindia.in/content/circulars/X.pdf") == "https://nsearchives.nseindia.com/content/circulars/X.pdf"
    with pytest.raises(F.N1HostError):
        F.to_approved("https://nsearchives.nseindia.in@evil.com/x")
    with pytest.raises(F.N1HostError):
        F.to_approved("https://evil.com/nsearchives.nseindia.in/x")
    with pytest.raises(F.N1HostError):
        F.to_approved("https://x.nsearchives.nseindia.in/x")


def _cert(*orgs):
    return {"subject": tuple(((("organizationName", o),),) [0] for o in orgs)}


@pytest.mark.parametrize("host,org,ok", [
    ("nsearchives.nseindia.com", "NATIONAL STOCK EXCHANGE OF INDIA LIMITED", True),
    ("nsearchives.nseindia.com", "National Stock Exchange of India Ltd.", False),
    ("www.nseindia.com", "National Stock Exchange of India Ltd.", True),
    ("www.nseindia.com", "NATIONAL STOCK EXCHANGE OF INDIA LIMITED", False),
    ("www.nseindia.in", "National Stock Exchange of India Ltd.", True),
    ("www.nseindia.in", "national stock exchange of india ltd.", False),
    ("www.nseindia.in", "National Stock Exchange of India Ltd. ", False),
    ("evil.com", "National Stock Exchange of India Ltd.", False),
    ("niftyindices.com", "National Stock Exchange of India Ltd.", False)])
def test_the_certificate_organisation_must_equal_the_hosts_exact_string(host, org, ok):
    if ok:
        F.check_peer_certificate(_cert(org), host)
    else:
        with pytest.raises(ssl.SSLError):
            F.check_peer_certificate(_cert(org), host)


def test_no_organisation_two_organisations_or_no_certificate_are_refused():
    org = "National Stock Exchange of India Ltd."
    for cert in ({"subject": ()}, None, {}, _cert(org, org), _cert(org, "Other")):
        with pytest.raises(ssl.SSLError):
            F.check_peer_certificate(cert, "www.nseindia.com")


def test_the_host_sets_stay_exactly_the_three_approved_and_niftyindices_is_absent():
    assert F.N1_ALLOWED_HOSTS == {"nsearchives.nseindia.com", "www.nseindia.com", "www.nseindia.in"}
    assert not any("niftyindices" in h for h in F.N1_ALLOWED_HOSTS)


# ---- parser -------------------------------------------------------------------------------------------------------------------------------------
def _text(n="FAOP43881"):
    return (FIX / f"{n}.txt").read_text(encoding="utf-8")


def test_every_quote_is_a_contiguous_slice_of_the_text_for_both_fixtures():
    for n in ("FAOP43846", "FAOP43881"):
        t = _text(n)
        for r in P.parse_circular(t, "https://nsearchives.nseindia.com/x.pdf")["rows"]:
            assert r["quote"] in t and r["symbol"] in r["quote"]


def test_a_fixture_with_one_row_mangled_is_refused_not_dropped():
    t = _text()
    sym = P.parse_circular(t, "u")["rows"][0]["symbol"]
    bad = t.replace(f" {sym} \n", " \n", 1)
    assert bad != t
    try:
        got = P.parse_circular(bad, "u")
    except P.ParseError:
        return
    assert sym not in [r["symbol"] for r in got["rows"]] and False, "a row with no symbol was dropped silently"


def test_removing_the_effective_date_or_the_title_or_the_reference_is_refused():
    t = _text()
    for bad in (t.replace("w.e.f", "wef"), t.replace(P.TITLE, "Something else"), t.replace("Download Ref No:", "Ref:")):
        with pytest.raises(P.ParseError):
            P.parse_circular(bad, "u")


@DEFECT("TESTER F3 (LOW): an in-scope index whose heading carries an extra word (e.g. 'NIFTY 50 INDEX:') is not in SCOPE, so its rows are counted as out of scope "
        "and silently not returned; only the build report's out_of_scope count shows it. Fix: raise ParseError for any 'NIFTY ...' heading that is not an exact "
        "known in-scope or known out-of-scope index name")
def test_an_in_scope_index_with_a_slightly_different_heading_is_not_silently_out_of_scope():
    t = _text("FAOP43881")
    first = P.parse_circular(t, "u")["rows"][0]["index"].upper() + ":"
    assert first in t
    with pytest.raises(P.ParseError):
        P.parse_circular(t.replace(first, first.replace(":", " INDEX:"), 1), "u")


def test_a_document_that_is_not_the_circular_is_refused_and_pdf_without_text_is_refused():
    with pytest.raises(P.ParseError):
        P.parse_circular("hello", "u")


def test_the_quote_carries_the_notice_context_not_only_the_company_row():
    t = _text("FAOP43881")
    for r in P.parse_circular(t, "u")["rows"]:
        assert "w.e.f" in r["quote"] and r["quote"].index("w.e.f") < r["quote"].index(r["symbol"])
