"""Helpers for the schema_version 2 tests: sign with the published TEST-ONLY seed (32 bytes of 0x01, SNAPSHOT_CONTRACT.md section 5)."""
import base64
import json
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from api.snapshot import canonical_bytes

FIXTURES = Path(__file__).parent / "fixtures" / "snapshots"
TEST_KEYS_FILE = FIXTURES / "TEST_PUBLIC_KEY.json"
TEST_KEY_ID = "TEST-ed25519-2026-12"
TEST_SEED = b"\x01" * 32


def test_key() -> Ed25519PrivateKey:
    return Ed25519PrivateKey.from_private_bytes(TEST_SEED)


test_key.__test__ = False   # a helper, not a test: modules that import it must not have it collected


def signed_doc(payload: dict, key_id: str = TEST_KEY_ID, key=None) -> dict:
    sig = base64.b64encode((key or test_key()).sign(canonical_bytes(payload))).decode("ascii")
    return {"payload": payload, "signature": {"alg": "Ed25519", "key_id": key_id, "sig": sig}}


def signed_bytes(payload: dict, **kw) -> bytes:
    return json.dumps(signed_doc(payload, **kw), indent=2).encode("utf-8")
