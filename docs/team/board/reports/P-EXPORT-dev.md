Task: P-EXPORT (real signals into the API: signed snapshot v2 writer, API moves to v2)
Role: DEV-A
Branch: app/snapshot-v2 (from main d10551f; main is an ancestor)
Head SHA: 1ceaad2 (06e6f0d + merge of main 77fe21b)
Result: READY
Date: 2026-12-16

## Commands and results
- `python -m pytest tests/test_snapshot_v2.py tests/invariants/test_snapshot_v2_invariants.py tests/api -q` -> 273 + 4 passed (48 in the two new files; tests/api 229 incl. the converted ones).
- Pre-commit invariants at 06e6f0d: 942 passed, 1 skipped. Nothing was run on the real forward log; nothing under data/.

## Built
- **API moves to v2 (api/snapshot.py, api/main.py):** the signature is verified FIRST over the canonical bytes, then the payload is validated (schema_version 2, data_through == decision_date, disclaimer == api.disclaimer.DISCLAIMER byte for byte, extra fields forbidden, everything v1 required). Any failure (unsigned, v1, unknown key_id, TEST- key, bad base64 or length, NaN token, bad shape, deep nesting) -> None -> 503 "no valid snapshot". v1 files are refused once this is merged. `stale` stays server-computed (10 days). Trusted keys are read per request from `config.SNAPSHOT_TRUSTED_KEYS_PATH` (a rotation needs no restart); `api.snapshot.ALLOW_TEST_KEYS` is False and only tests/api/conftest.py sets it; `python -m api.snapshot validate PATH KEYS [--allow-test-keys]`.
- **Writer (vanta/snapshot_export.py, not api/: the invariant test_api_no_decision_logic forbids a vanta import under api/):** read-only on the forward log (only `read_decision` and `week_block`), builds the payload, signs Ed25519, self-verifies with the API's own parser, then temp file in the same folder + fsync + os.replace. Refuses with nothing written on: data_through != decision_date, NaN or out-of-range percentile, duplicate (symbol, horizon), missing key column, no decision for the week, empty rows, a TEST- key outside tests, empty key id, a file that does not verify.
- **CLI:** `scripts/export_snapshot.py --decision-date D [--arm a] [--run 0] [--log-dir] [--out]`, loguru only, exit 2 on refusal. NOT run on the real log (LEAD, through a job).
- **config.py:** `SNAPSHOT_SIGNING_KEY_FILE` (must be outside the repo, else RuntimeError naming the variable), `SNAPSHOT_TRUSTED_KEYS_PATH`, `SNAPSHOT_KEY_ID`; all lazy, no defaults (unset -> None).
- **Existing tests/api converted** (outside the brief's allowed paths, but unavoidable once v1 is refused): the six `snapshot_*.json` fixtures are now v2 signed with the TEST key (bad ones keep their defect inside a signed payload; `snapshot_bad_truncated.json` unchanged), tests/api/conftest.py trusts the TEST key, test_api_snapshot.py and test_APP-1_tester.py sign what they write. Helper: tests/snapshot_v2_support.py.

## Tests (tests/test_snapshot_v2.py, tests/invariants/test_snapshot_v2_invariants.py)
All three committed fixtures verify and validate (and facts match the contract); one flipped payload byte, every payload field covered by the signature, swapped key_id, TEST- refused in production mode, disclaimer one character off (5 variants), extra field at payload/gate/row/signature/top level, data_through mismatch, v1 shape, unsigned and malformed files, verify-before-validate (a tampered payload reports "signature"), canonical bytes, trusted-key file shapes; API: the three fixtures with a fixed clock (stale at 11 days, not at 10, zero-publish served not 503), 503 for flipped byte / production mode / no key file; writer: export-then-API round trip, deterministic bytes, row selection and ranks, forward-log folder hash unchanged, every refusal writes nothing, crash between temp write and rename keeps the old file, temp file in the same folder, key file reading never echoes content, key path outside repo, CLI.

## Mutation proofs (restored with git checkout from the committed state; failing tests)
validate before verify 8; serve unsigned on a missing signature 1; write in place instead of temp+rename 2; sort_keys off 15; TEST key trusted by default 2; disclaimer unchecked 1; data_through unchecked (API) 1; NaN percentile allowed 1; rank order ascending 7. Two-layer controls (writer check AND the API self-verify), each alone equivalent, pair killed: data_through 1, duplicate 1, TEST key 2.

## Owner step: create the real signing key (LEAD: put in OWNER.md; nothing here was run)
Outside the repository, e.g. `C:\lynx-keys\` (path of your choice):
```
python - <<'PY'
import base64, os
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization
seed = os.urandom(32)
open(r"C:\lynx-keys\snapshot_signing.key", "wb").write(base64.b64encode(seed))          # private: guard like the master key (DATA-9)
pub = Ed25519PrivateKey.from_private_bytes(seed).public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
import json
json.dump({"keys": [{"key_id": "prod-ed25519-2027-01", "alg": "Ed25519", "public_key_b64": base64.b64encode(pub).decode()}]}, open(r"C:\lynx-keys\snapshot_trusted_keys.json", "w"), indent=2)
PY
```
Then in .env: `SNAPSHOT_SIGNING_KEY_FILE` (the private key file; the exporter's machine only), `SNAPSHOT_KEY_ID=prod-ed25519-2027-01`, and for the API host `SNAPSHOT_TRUSTED_KEYS_PATH` (the public file only). The private key never goes to the API host or the repository; rotation = add a new key to the trusted file, switch SNAPSHOT_KEY_ID, retire the old one later.

## Differences / decisions for LEAD
1. Writer lives in vanta/snapshot_export.py (brief allowed either; the api/ invariant forbids vanta imports).
2. WHICH rows: the forward log holds 5 runs x 4 arms. The default is arm `a`, run 0, per horizon every published row plus the top `cap` (10) by percentile; rank 1 = highest (ties by symbol). The brief does not say which run; the owner should pick (or a mean-of-runs rule would need a pre-registration check). `gate.arm` records the arm; the run is not in the contract.
3. `model_version` is `forward-<first 8 of the decision block's model_hash>`; `source` is `forward_log`; `generated_at_utc` is the write time.
4. `data_through` is taken from the decision week (the log refuses later prices); the log stores no separate field to compare, so the writer's check is against a value the caller may pass.
5. Edits outside the brief's allowed paths: tests/api/** (fixtures, conftest, two test files) as above.
6. The 429/503 etc. unchanged. Merge note: touches api/main.py create_app signature like R23-2b/R23-2c (new args trusted_keys_path, allow_test_keys): expect a small textual conflict; I can merge main into this branch after those land.

## Merge of main (LEAD's order), head 1ceaad2
`git merge main` (77fe21b, with R23-2b and R23-2c): one conflict, create_app in api/main.py; resolved as `create_app(snapshot_path, token_hashes_path, allowed_origins, limiter, auth_service, trusted_keys_path, allow_test_keys)` (main's order first, mine appended; all keyword use). Tests that serve the TEST-signed API fixture outside tests/api (the R23-2b and R23-2c files) now ask for a new non-autouse fixture `trust_test_key` in tests/conftest.py (module-level pytestmark); tests/api uses it autouse; nothing else trusts the TEST key. Results: API suites + snapshot v2 + R23-2b/2c files and their TESTER files: 446 passed, 2 skipped, 7 xfailed; pre-commit invariants 984 passed, 1 skipped. TESTER: re-check all of P-EXPORT (not reviewed yet) and the merge.
