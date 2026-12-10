APPROVED

Task: APP-1
Role: TESTER (verifier checks, lean mode)
Branch: app/api-snapshot-r2 (checked detached at b98e9b3)
Head SHA: b98e9b3
Result: APPROVED
Date: 2026-12-08

## Findings
1. MINOR. Brief items 4 and 7: a deeply nested token-hash file gives a 500 without `Cache-Control: no-store`, instead of 503 "auth not configured" (api/auth.py:30-33; details in APP-1-test.md finding 1). It fails closed, since no data is served and access is never opened, so it is not blocking. It is the same class as round-1 item 1, so LEAD may want it in a round. Fix: catch RecursionError too.
2. MINOR (report accuracy). APP-1-dev.md says "only GET/HEAD routes exist"; HEAD actually returns 405. The code matches the brief; only the sentence is wrong.

## Checks that passed
a. Every behaviour maps to the brief.

| brief item | what is implemented |
|---|---|
| 1. Computes nothing | One file at `config.SIGNAL_SNAPSHOT_PATH` = PROCESSED_DATA_DIR/signal_snapshot/latest.json, validated by pydantic. The import scan forbids vanta, signals, features, scripts, pipeline, models (plus gates, data, HTTP/socket clients, dynamic import). |
| 2. Contract | Fields exactly as listed, extra forbidden at every level. No stop/target/disclaimer field. entry_rule "next session open"; exit_rule "close of session <h> after entry". Validator CLI exits 0 / 1. |
| 3. Endpoints | /health, /v1/lite/summary, /v1/pro/signals, /v1/max/watchlist, GET only. The watchlist omits entry/exit rules on unpublished rows. |
| 4. Auth | Bearer token, sha256 hashes in API_TOKEN_HASHES_PATH (no default; unset gives 503). compare_digest over every entry. tokens CLI prints and writes nothing. Passkeys/Argon2id named once as later work. |
| 5. Disclaimer | The brief's text verbatim, one constant. The response models refuse any other value or a missing one. |
| 6. Snapshot | Absent or invalid gives 503 "no valid snapshot"; stale when more than 10 days old. |
| 7. Headers and logs | no-store (except finding 1). No CORS wildcard, refused both in config and in create_app. Errors echo no token or path. Logs carry method, path and status only. |
| 8. Layout | create_app factory with injectable paths. |

   Additions, all stated in the dev report, all stricter or smaller in surface, none changing a result: stricter contract checks, docs endpoints off, auth decided before the snapshot is read, the third create_app argument, and the wildcard check in config.
b. Nothing missing:
   - Every tests-first item has a test: tier matrix with empty 401/403 bodies; disclaimer everywhere, and a row's own disclaimer refused; unpublished rows; 405 for POST/PUT/PATCH/DELETE; absent, truncated, extra, stop, target and bad percentile all give 503; unset auth gives 503; stale at 10 and 11 days; the import scan, with a self-test; compare_digest with equal-length wrong tokens; no token in the logs.
   - Mutations (a)-(f) were shown by the dev; TESTER killed 8 more.
c. No pre-registered value involved. The disclaimer states M3 NO-GO, which matches the recorded result.
d. Data and rules: nothing is computed or filled in. A missing stop/target is never invented, because the contract has no such fields. CLAUDE.md holds: signal only, no execution, and no order, quantity or broker endpoint or field (TESTER test).
e. Conventions:
   - Paths go through config: lazy API settings via PEP 562, and `import config` works without them (tested).
   - Logging is Loguru.
   - Secrets: only token hashes on disk, file path from .env.
   - Dependencies: exactly LEAD's four lockfile pins, no other line changed.
   - Allowed paths only.
   - The r2 commit holds no __pycache__, .env or data file (`git diff --stat main...b98e9b3`: 21 files, all under api/, tests/api/, config.py, requirements/lockfile.txt and the new invariant).
f. Tests read: they assert exact status codes, body bytes, header values, field sets and log text.
g. Hand check of the tier matrix (fixture, TestClient):
   - /health: 200 for everyone.
   - lite summary: 401/401/200/200/200.
   - pro signals: 401/401/403/200/200.
   - max watchlist: 401/401/403/403/200.
   - 401 and 403 bodies are 0 bytes.
   
   This matches v6 13.2 and the brief's tier order Lite < Pro < Max.
- Round 1: item 1 (non-string tier → 503) is in and tested. Item 2: a clean branch from main 17e3f27, one commit. Item 3: explicit-path staging.
- At b98e9b3: invariants 841 passed; tests/api + the invariant 221 passed (235 + 2 xfailed with TESTER's file).
