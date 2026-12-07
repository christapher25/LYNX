"""APP-1: token helpers (api/auth.py) and the token CLI (api/tokens.py). Tokens are never stored: only sha256 hashes, compared with
hmac.compare_digest over every entry."""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from api import auth

REPO = Path(__file__).resolve().parents[2]


def h(token):
    return hashlib.sha256(token.encode()).hexdigest()


def table_file(tmp_path, mapping):
    p = tmp_path / "tokens.json"
    p.write_text(json.dumps(mapping), encoding="utf-8")
    return p


def test_hash_is_sha256_hex():
    assert auth.hash_token("abc") == h("abc")


def test_lookup_returns_the_tier():
    table = {h("t-lite"): "lite", h("t-pro"): "pro", h("t-max"): "max"}
    assert [auth.lookup_tier(t, table) for t in ("t-lite", "t-pro", "t-max")] == ["lite", "pro", "max"]


def test_equal_length_wrong_token_is_refused():
    table = {h("aaaaaaaa"): "max"}
    assert auth.lookup_tier("aaaaaaab", table) is None


def test_lookup_uses_compare_digest_on_every_entry(monkeypatch):
    calls = []
    real = auth.hmac.compare_digest
    monkeypatch.setattr(auth.hmac, "compare_digest", lambda a, b: (calls.append(1), real(a, b))[1])
    table = {h("first"): "lite", h("second"): "pro", h("third"): "max"}
    assert auth.lookup_tier("first", table) == "lite"
    assert len(calls) == 3                                    # no early exit after the match


def test_tier_order():
    assert auth.tier_allows("max", "pro") and auth.tier_allows("pro", "pro") and auth.tier_allows("pro", "lite")
    assert not auth.tier_allows("lite", "pro") and not auth.tier_allows("pro", "max")


@pytest.mark.parametrize("header, token", [
    ("Bearer abc", "abc"), ("bearer abc", "abc"),
    (None, None), ("", None), ("Bearer", None), ("Bearer ", None), ("Basic abc", None), ("Bearer a b", None), ("abc", None),
])
def test_parse_bearer(header, token):
    assert auth.parse_bearer(header) == token


def test_load_table(tmp_path):
    p = table_file(tmp_path, {h("x"): "pro"})
    assert auth.load_token_hashes(p) == {h("x"): "pro"}


@pytest.mark.parametrize("content", ["not json", "[]", json.dumps({"short": "pro"}), json.dumps({"a" * 64: "gold"}),
                                     json.dumps({"A" * 64: "pro"}), json.dumps({"a" * 64: ["pro"]}), json.dumps({"a" * 64: {"t": "pro"}}),
                                     json.dumps({"a" * 64: None}), json.dumps({"a" * 64: 2})])
def test_bad_table_is_not_configured(tmp_path, content):
    p = tmp_path / "tokens.json"
    p.write_text(content, encoding="utf-8")
    assert auth.load_token_hashes(p) is None


def test_unset_or_missing_table_is_not_configured(tmp_path):
    assert auth.load_token_hashes(None) is None
    assert auth.load_token_hashes(tmp_path / "missing.json") is None


def test_tokens_cli_prints_a_token_once_and_its_hash_and_writes_nothing(tmp_path):
    before = sorted(p.name for p in tmp_path.iterdir())
    r = subprocess.run([sys.executable, "-m", "api.tokens", "new", "--tier", "pro"], cwd=tmp_path, capture_output=True, text=True,
                       env={**__import__("os").environ, "PYTHONPATH": str(REPO)})
    assert r.returncode == 0, r.stderr
    lines = [ln for ln in r.stdout.splitlines() if ln.strip()]
    token = lines[0].split()[-1]
    assert len(token) >= 43                                   # 32 random bytes, urlsafe base64
    assert f'"{h(token)}": "pro"' in r.stdout
    assert r.stdout.count(token) == 1
    assert sorted(p.name for p in tmp_path.iterdir()) == before


def test_tokens_cli_refuses_an_unknown_tier():
    r = subprocess.run([sys.executable, "-m", "api.tokens", "new", "--tier", "gold"], cwd=REPO, capture_output=True, text=True)
    assert r.returncode != 0


def test_two_tokens_differ():
    assert auth.new_token() != auth.new_token()


# ---- APP-2 item 8 -------------------------------------------------------------------------------------------------
DEEP = {"list": b"[" * 100000 + b"]" * 100000, "dict": ('{"a":' * 50000 + "1" + "}" * 50000).encode()}


@pytest.mark.parametrize("kind", sorted(DEEP))
def test_deeply_nested_table_is_not_configured(tmp_path, kind):
    p = tmp_path / "tokens.json"
    p.write_bytes(DEEP[kind])
    assert auth.load_token_hashes(p) is None


def test_table_with_a_utf8_bom_is_read(tmp_path):
    p = tmp_path / "tokens.json"
    p.write_bytes(b"\xef\xbb\xbf" + json.dumps({h("x"): "pro"}).encode())
    assert auth.load_token_hashes(p) == {h("x"): "pro"}
