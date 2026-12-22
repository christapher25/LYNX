"""P-EXPORT invariants (SNAPSHOT_CONTRACT.md section 3 and 4): verify BEFORE validate, a TEST- key is never trusted by default, no unsigned or v1 file is
served, and the writer cannot sign a NaN. Pure code: needs only pydantic and cryptography."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:                                         # CI installs requirements/base.txt only: the file must still COLLECT, and every test skip by name
    import cryptography  # noqa: F401
    import pydantic  # noqa: F401
except ImportError:
    S = KEYS = None
else:
    from api import snapshot as S
    from snapshot_v2_support import FIXTURES, TEST_KEYS_FILE, signed_bytes
    KEYS = S.load_trusted_keys(TEST_KEYS_FILE)

pytestmark = pytest.mark.skipif(S is None, reason="cryptography or pydantic is not installed (CI installs requirements/base.txt only)")


def test_the_test_key_is_refused_unless_the_caller_allows_it():
    raw = (FIXTURES / "normal_week.json").read_bytes()
    assert S.ALLOW_TEST_KEYS is False
    with pytest.raises(S.SnapshotRefused):
        S.parse_snapshot(raw, KEYS)
    assert S.parse_snapshot(raw, KEYS, allow_test_keys=True).schema_version == 2


def test_a_tampered_payload_fails_on_the_signature_not_on_validation():
    d = json.loads((FIXTURES / "normal_week.json").read_text(encoding="utf-8"))
    d["payload"]["disclaimer"] = "x"
    with pytest.raises(S.SnapshotRefused, match="signature"):
        S.parse_snapshot(json.dumps(d).encode(), KEYS, True)


def test_v1_and_unsigned_files_are_never_accepted():
    p = json.loads((FIXTURES / "normal_week.json").read_text(encoding="utf-8"))["payload"]
    for raw in (json.dumps(p).encode(), signed_bytes({**p, "schema_version": 1})):
        with pytest.raises(S.SnapshotRefused):
            S.parse_snapshot(raw, KEYS, True)


def test_a_nan_cannot_be_signed_or_read():
    with pytest.raises(ValueError):
        S.canonical_bytes({"x": float("nan")})
    with pytest.raises(S.SnapshotRefused):
        S.parse_snapshot(b'{"payload": {"x": NaN}, "signature": {}}', KEYS, True)
