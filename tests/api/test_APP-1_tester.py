"""TESTER edge cases for APP-1 (read-only snapshot API). Everything under tmp_path; no network."""
import hashlib
import json
import shutil
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api import main as api_main
from api import tokens as api_tokens
from api.auth import hash_token
from api.disclaimer import DISCLAIMER
from api.main import create_app
from snapshot_v2_support import signed_bytes

FIX = Path(__file__).parent / "fixtures"
PRO = "pro-token-tester-0123456789abcdefghijklmnop"
MAX = "max-token-tester-0123456789abcdefghijklmnop"


@pytest.fixture(autouse=True)
def _day(monkeypatch):
    monkeypatch.setattr(api_main, "_today", lambda: date(2026, 9, 25))


def _app(tmp_path, token_bytes=None, snap_bytes=None):
    snap = tmp_path / "latest.json"
    if snap_bytes is None:
        shutil.copy(FIX / "snapshot_ok.json", snap)
    else:
        snap.write_bytes(snap_bytes)
    tok = tmp_path / "tokens.json"
    tok.write_bytes(token_bytes if token_bytes is not None else
                    json.dumps({hash_token(PRO): "pro", hash_token(MAX): "max"}).encode())
    return TestClient(create_app(snapshot_path=snap, token_hashes_path=tok, allowed_origins=[]), raise_server_exceptions=False)


def auth(t):
    return {"Authorization": f"Bearer {t}"}


# ------------------------------------------------------------------------------------------------ token-hash file shapes
@pytest.mark.parametrize("body", [b"[" * 100000 + b"]" * 100000, ('{"a":' * 50000 + "1" + "}" * 50000).encode()],
                         ids=["list", "dict"])
def test_deeply_nested_token_file_is_503_not_500(tmp_path, body):
    r = _app(tmp_path, token_bytes=body).get("/v1/pro/signals", headers=auth(PRO))
    assert r.status_code == 503 and r.json() == {"detail": "auth not configured"}
    assert r.headers.get("cache-control") == "no-store"


def test_token_file_with_a_utf8_bom_is_read(tmp_path):
    """Windows PowerShell 5.1 `Out-File -Encoding utf8` writes a BOM. Since APP-2 item 8 the file is read as utf-8-sig: the tiers still hold
    (pro allowed, max refused, an unknown token 401), so the BOM neither opens nor blocks access."""
    good = json.dumps({hash_token(PRO): "pro"}).encode()
    c = _app(tmp_path, token_bytes=b"\xef\xbb\xbf" + good)
    assert c.get("/v1/pro/signals", headers=auth(PRO)).status_code == 200
    assert c.get("/v1/max/watchlist", headers=auth(PRO)).status_code == 403
    assert c.get("/v1/pro/signals", headers=auth(MAX)).status_code == 401


def test_token_file_with_a_double_bom_fails_closed(tmp_path):
    """Only one leading BOM is stripped; anything stranger is still 'auth not configured', never open."""
    good = json.dumps({hash_token(PRO): "pro"}).encode()
    r = _app(tmp_path, token_bytes=b"\xef\xbb\xbf\xef\xbb\xbf" + good).get("/v1/pro/signals", headers=auth(PRO))
    assert r.status_code == 503 and r.json() == {"detail": "auth not configured"}


def test_utf16_token_file_fails_closed(tmp_path):
    """PowerShell 5.1's default `>` redirection writes UTF-16LE with a BOM: not readable as utf-8-sig, so 503, never open."""
    good = json.dumps({hash_token(PRO): "pro"}).encode("utf-16")
    r = _app(tmp_path, token_bytes=good).get("/v1/pro/signals", headers=auth(PRO))
    assert r.status_code == 503 and r.json() == {"detail": "auth not configured"}


def test_uppercase_hash_file_fails_closed_not_401(tmp_path):
    body = json.dumps({hash_token(PRO).upper(): "pro"}).encode()
    r = _app(tmp_path, token_bytes=body).get("/v1/pro/signals", headers=auth(PRO))
    assert r.status_code == 503 and r.json() == {"detail": "auth not configured"}


def test_unknown_tier_name_fails_closed(tmp_path):
    body = json.dumps({hash_token(PRO): "pro", hash_token(MAX): "admin"}).encode()
    assert _app(tmp_path, token_bytes=body).get("/v1/pro/signals", headers=auth(PRO)).status_code == 503


# ------------------------------------------------------------------------------------------------ how the token arrives
def test_token_in_the_query_string_is_not_accepted(tmp_path):
    r = _app(tmp_path).get(f"/v1/pro/signals?token={PRO}")
    assert r.status_code == 401 and r.content == b""


def test_a_second_authorization_header_never_upgrades(tmp_path):
    c = _app(tmp_path)
    r = c.get("/v1/max/watchlist", headers=[("Authorization", f"Bearer {PRO}"), ("Authorization", f"Bearer {MAX}")])
    assert r.status_code == 403 and r.content == b""                     # the first header decides
    r = c.get("/v1/pro/signals", headers=[("Authorization", "Bearer junk"), ("Authorization", f"Bearer {PRO}")])
    assert r.status_code == 401 and r.content == b""


def test_token_with_surrounding_or_inner_whitespace_is_refused(tmp_path):
    c = _app(tmp_path)
    for h in (f"Bearer  {PRO}", f"Bearer {PRO} ", f"Bearer\t{PRO}", f"Bearer {PRO[:-1]}"):
        r = c.get("/v1/pro/signals", headers={"Authorization": h})
        assert r.status_code == 401 and r.content == b"", h


def test_head_and_options_leak_nothing(tmp_path):
    c = _app(tmp_path)
    for m in ("head", "options"):
        r = getattr(c, m)("/v1/pro/signals", headers=auth(PRO))
        assert r.status_code == 405 and "PRO" not in r.text and "symbol" not in r.text


def test_trailing_slash_redirect_carries_no_data_and_no_token(tmp_path):
    r = _app(tmp_path).get("/v1/pro/signals/", headers=auth(PRO), follow_redirects=False)
    assert r.status_code in (307, 404) and b"symbol" not in r.content and PRO not in r.headers.get("location", "")


# ------------------------------------------------------------------------------------------------ content
def _snap(**over):
    d = json.loads((FIX / "snapshot_ok.json").read_text(encoding="utf-8"))["payload"]
    d.update(over)
    return signed_bytes(d)


def test_summary_counts_only_published_and_zero_for_an_empty_horizon(tmp_path):
    d = json.loads((FIX / "snapshot_ok.json").read_text(encoding="utf-8"))["payload"]
    rows20 = [r for r in d["signals"] if r["horizon"] == 20]
    body = _snap(signals=rows20)
    r = _app(tmp_path, snap_bytes=body).get("/v1/lite/summary", headers=auth(PRO))
    assert r.status_code == 200
    assert r.json()["published_counts"] == {"20": sum(x["published"] for x in rows20), **{str(h): 0 for h in d["horizons"] if h != 20}}


def test_an_empty_signal_list_is_served_as_empty_with_its_date(tmp_path):
    """A VALID snapshot with no rows is a real 'no signals' day: 200 with decision_date, distinguishable from 503 (no snapshot)."""
    r = _app(tmp_path, snap_bytes=_snap(signals=[])).get("/v1/pro/signals", headers=auth(PRO))
    assert r.status_code == 200 and r.json()["signals"] == [] and r.json()["decision_date"] == "2026-09-25"


def test_every_watchlist_row_carries_the_exact_disclaimer_published_or_not(tmp_path):
    rows = _app(tmp_path).get("/v1/max/watchlist", headers=auth(MAX)).json()["watchlist"]
    assert rows and {r["published"] for r in rows} == {True, False}
    assert all(r["disclaimer"] == DISCLAIMER for r in rows)
    assert all(("entry_rule" in r) == r["published"] and ("exit_rule" in r) == r["published"] for r in rows)


def test_no_stop_target_quantity_or_broker_field_anywhere(tmp_path):
    c = _app(tmp_path)
    text = " ".join(c.get(p, headers=auth(MAX)).text.lower() for p in ("/v1/lite/summary", "/v1/pro/signals", "/v1/max/watchlist"))
    for word in ("stop", "target", "quantity", "qty", "broker", "order", "price"):
        assert f'"{word}' not in text, word


def test_decision_date_in_the_future_is_not_stale(tmp_path, monkeypatch):
    """Pins today's behaviour; LEAD logged that APP-1b must refuse a future decision_date."""
    monkeypatch.setattr(api_main, "_today", lambda: date(2026, 9, 20))
    assert _app(tmp_path).get("/v1/pro/signals", headers=auth(PRO)).json()["stale"] is False


# ------------------------------------------------------------------------------------------------ tokens CLI
def test_tokens_cli_prints_a_token_whose_hash_is_the_printed_line(capsys):
    assert api_tokens.main(["new", "--tier", "max"]) == 0
    out = capsys.readouterr().out.splitlines()
    token = out[0].rsplit(" ", 1)[1]
    assert len(token) >= 43 and f'"{hashlib.sha256(token.encode()).hexdigest()}": "max"' in out[1]
    assert api_tokens.main(["new", "--tier", "max"]) == 0
    assert capsys.readouterr().out.splitlines()[0].rsplit(" ", 1)[1] != token        # a new token every time
