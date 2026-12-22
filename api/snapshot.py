"""The signal snapshot contract (schema_version 2, signed; docs/contracts/SNAPSHOT_CONTRACT.md) and its verifier.

The API serves exactly one file, config.SIGNAL_SNAPSHOT_PATH: {"payload": {...}, "signature": {"alg", "key_id", "sig"}}. The Ed25519 signature over the
canonical payload bytes is verified FIRST, against a key in the trusted-key file (config.SNAPSHOT_TRUSTED_KEYS_PATH); only then is the payload validated
against these models. A schema_version 1 file (no signature) is refused. A key_id beginning TEST- is trusted only when allow_test_keys is set (tests). Extra fields are forbidden at every
level, so a row can carry neither its own disclaimer nor a stop or a target: the current baseline is hold-to-horizon (M3_PREREG section 3:
entry at the next session's open, exit at the horizon-end close, no stop, no target) and a missing value is never invented. A file that
fails validation is not served at all (load_snapshot returns None), never partly.

    python -m api.snapshot validate PATH KEYS [--allow-test-keys]  # exit 0 valid, 1 invalid or unreadable
"""
from __future__ import annotations

import base64
import binascii
import json
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Literal

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from loguru import logger
from api.disclaimer import DISCLAIMER
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, ValidationError, field_validator, model_validator

ENTRY_RULE = "next session open"
ALLOW_TEST_KEYS = False       # only the test suite sets this (conftest); no production code path does. The per-call argument overrides it
# the public half of the TEST seed, which is published in SNAPSHOT_CONTRACT.md section 5: anyone can sign with it, so no key_id makes it trusted
TEST_PUBLIC_KEY = base64.b64decode("iojj3XQJ8ZX9UtstPLpdcspnCb8dlBIb83SIAbQPb1w=")


def exit_rule(horizon: int) -> str:
    return f"close of session {horizon} after entry"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Gate(_Strict):
    q: float = Field(gt=0, le=1, allow_inf_nan=False)
    cap: StrictInt = Field(ge=1)
    arm: str = Field(min_length=1)


class SignalRow(_Strict):
    symbol: str = Field(min_length=1)
    horizon: StrictInt = Field(ge=1)
    entry_rule: Literal["next session open"]
    exit_rule: str
    percentile: float = Field(ge=0, le=1, allow_inf_nan=False)
    published: StrictBool
    rank: StrictInt = Field(ge=1)

    @model_validator(mode="after")
    def _exit_matches_horizon(self):
        if self.exit_rule != exit_rule(self.horizon):
            raise ValueError(f"exit_rule must be {exit_rule(self.horizon)!r} for horizon {self.horizon}")
        return self


class Snapshot(_Strict):
    schema_version: Literal[2]
    decision_date: date
    data_through: date
    generated_at_utc: datetime
    model_version: str = Field(min_length=1)
    gate: Gate
    source: str = Field(min_length=1)
    horizons: list[StrictInt] = Field(min_length=1)
    disclaimer: str
    signals: list[SignalRow]

    @field_validator("generated_at_utc")
    @classmethod
    def _aware(cls, v: datetime) -> datetime:
        if v.tzinfo is None or v.utcoffset() is None:
            raise ValueError("generated_at_utc must carry a time zone")
        return v

    @model_validator(mode="after")
    def _consistent(self):
        if self.data_through != self.decision_date:
            raise ValueError("data_through must equal decision_date")
        if self.disclaimer != DISCLAIMER:
            raise ValueError("disclaimer is not the approved text")
        if len(set(self.horizons)) != len(self.horizons):
            raise ValueError("horizons must be unique")
        keys = [(r.symbol, r.horizon) for r in self.signals]
        if len(set(keys)) != len(keys):
            raise ValueError("duplicate (symbol, horizon) row")
        for h in set(r.horizon for r in self.signals):
            if h not in self.horizons:
                raise ValueError(f"signal horizon {h} is not in horizons")
            rows = sorted((r for r in self.signals if r.horizon == h), key=lambda r: r.rank)
            if len({r.rank for r in rows}) != len(rows):
                raise ValueError(f"duplicate rank within horizon {h}")
            if any(a.percentile < b.percentile for a, b in zip(rows, rows[1:])):
                raise ValueError(f"rank order contradicts percentile order within horizon {h} (rank 1 = highest percentile)")
        return self


class SnapshotRefused(ValueError):
    """The file is not served: bad shape, unknown or test-only key, failed signature, or an invalid payload."""


def canonical_bytes(payload: dict) -> bytes:
    """The bytes that are signed (contract section 3). allow_nan=False: a NaN can never be signed."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")


def _no_constant(name):
    raise ValueError(f"{name} is not valid JSON")


def load_trusted_keys(path) -> dict[str, bytes]:
    """key_id -> 32-byte public key from the trusted-key file: one key object, or {"keys": [objects]}. Empty when unset, missing or unreadable."""
    if path is None:
        return {}
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"), parse_constant=_no_constant)
        items = doc["keys"] if isinstance(doc, dict) and "keys" in doc else [doc]
        out = {}
        for k in items:
            if k["alg"] != "Ed25519":
                continue
            raw = base64.b64decode(k["public_key_b64"], validate=True)
            if len(raw) == 32 and isinstance(k["key_id"], str) and k["key_id"]:
                out[k["key_id"]] = raw
        return out
    except (OSError, ValueError, KeyError, TypeError, binascii.Error):
        return {}


def parse_snapshot(raw: bytes | str, keys: dict[str, bytes], allow_test_keys: bool | None = None) -> Snapshot:
    """Verify, then validate. Raises SnapshotRefused (a ValueError) on anything wrong: malformed JSON, an unsigned or v1 file, an unknown key, a
    TEST- key outside tests, a bad signature, or an invalid payload."""
    try:
        doc = json.loads(raw, parse_constant=_no_constant)
    except (ValueError, RecursionError) as e:
        raise SnapshotRefused("not valid JSON") from e
    if not isinstance(doc, dict) or set(doc) != {"payload", "signature"} or not isinstance(doc["payload"], dict):
        raise SnapshotRefused("not a signed snapshot (payload and signature are required)")
    sig = doc["signature"]
    if not isinstance(sig, dict) or set(sig) != {"alg", "key_id", "sig"} or sig["alg"] != "Ed25519" or not all(isinstance(sig[k], str) for k in sig):
        raise SnapshotRefused("bad signature block")
    key_id = sig["key_id"]
    if allow_test_keys is None:
        allow_test_keys = ALLOW_TEST_KEYS
    if key_id.startswith("TEST-") and not allow_test_keys:
        raise SnapshotRefused("a TEST- key is not trusted outside the test suite")
    if key_id not in keys:
        raise SnapshotRefused("unknown key_id")
    if keys[key_id] == TEST_PUBLIC_KEY and not allow_test_keys:
        raise SnapshotRefused("the published TEST public key is not trusted outside the test suite, under any key_id")
    try:
        signature = base64.b64decode(sig["sig"], validate=True)
        if len(signature) != 64:
            raise ValueError("signature is not 64 bytes")
        Ed25519PublicKey.from_public_bytes(keys[key_id]).verify(signature, canonical_bytes(doc["payload"]))
    except (ValueError, binascii.Error, InvalidSignature) as e:
        raise SnapshotRefused("signature does not verify") from e
    try:
        return Snapshot.model_validate(doc["payload"])
    except ValidationError as e:
        first = e.errors()[0]
        raise SnapshotRefused(f"{'.'.join(str(x) for x in first['loc']) or 'payload'}: {first['msg']}") from e


def load_snapshot(path, keys: dict[str, bytes] | None = None, allow_test_keys: bool | None = None) -> Snapshot | None:
    """The verified, validated snapshot, or None when the path is unset, missing, unreadable, unsigned or invalid. Logs the file NAME only."""
    if path is None:
        return None
    p = Path(path)
    try:
        return parse_snapshot(p.read_bytes(), {} if keys is None else keys, allow_test_keys)
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError) as e:
        logger.warning("signal snapshot {} is not served: {}", p.name, str(e).splitlines()[0])
        return None


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    test_keys = "--allow-test-keys" in argv
    argv = [a for a in argv if a != "--allow-test-keys"]
    if len(argv) != 3 or argv[0] != "validate":
        print("usage: python -m api.snapshot validate PATH TRUSTED_KEYS_FILE [--allow-test-keys]", file=sys.stderr)
        return 2
    p = Path(argv[1])
    try:
        s = parse_snapshot(p.read_bytes(), load_trusted_keys(argv[2]), test_keys)
    except OSError as e:
        print(f"INVALID: cannot read {p}: {e.strerror}")
        return 1
    except ValueError as e:
        print(f"INVALID: {p}\n{e}")
        return 1
    published = sum(r.published for r in s.signals)
    print(f"OK: {p} schema_version {s.schema_version}, decision_date {s.decision_date}, {len(s.signals)} rows, {published} published")
    return 0


if __name__ == "__main__":
    sys.exit(main())
