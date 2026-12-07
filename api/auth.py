"""Server-side tiers. Tokens are never stored: the file named by config.API_TOKEN_HASHES_PATH maps sha256(token) hex -> tier, and a lookup
compares the presented token's hash with EVERY entry through hmac.compare_digest (no early exit).
PROVISIONAL: v6 names passkeys and Argon2id; they need a new dependency and are a later, owner-approved task."""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
from pathlib import Path

TIERS = {"lite": 1, "pro": 2, "max": 3}
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_token() -> str:
    return secrets.token_urlsafe(32)


def load_token_hashes(path) -> dict[str, str] | None:
    """{hash: tier}, or None (auth not configured) when the path is unset, missing, unreadable or not exactly that shape."""
    if path is None:
        return None
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))      # utf-8-sig: a PowerShell-written BOM is accepted
    except (OSError, ValueError, RecursionError):                         # RecursionError: a deeply nested file
        return None
    if not isinstance(data, dict) or not data:
        return None
    if not all(isinstance(k, str) and _HEX64.match(k) and isinstance(v, str) and v in TIERS for k, v in data.items()):
        return None
    return dict(data)


def lookup_tier(token: str, table: dict[str, str]) -> str | None:
    presented = hash_token(token)
    found = None
    for stored, tier in table.items():
        if hmac.compare_digest(presented, stored):
            found = tier
    return found


def parse_bearer(header: str | None) -> str | None:
    """The token of an `Authorization: Bearer <token>` header; None when absent or malformed."""
    if not header:
        return None
    parts = header.split(" ")
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1]:
        return None
    return parts[1]


def tier_allows(tier: str, required: str) -> bool:
    return TIERS[tier] >= TIERS[required]
