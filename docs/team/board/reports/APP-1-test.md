APPROVED

Task: APP-1
Role: TESTER
Branch: app/api-snapshot-r2 (tested detached at b98e9b3); tester tests on tester/APP-1
Head SHA: b98e9b3
Tester branch SHA: 7d9551d (one commit on b98e9b3: tests/api/test_APP-1_tester.py only, staged by explicit path)
Result: APPROVED
Date: 2026-12-08

## Findings (none blocking; everything below fails closed: no data is served, access is never opened)
1. LOW. api/auth.py:30-33 (load_token_hashes) catches `(OSError, ValueError)` around `json.loads`. A deeply nested token-hash file (e.g. 100,000 `[`) raises RecursionError, which is neither. The request ends in a 500 "Internal Server Error". That 500 also lacks `Cache-Control: no-store`, because the http middleware never sees a response when the dependency raises. The brief (item 4) wants unset or invalid auth to give 503 "auth not configured"; this is the same class as round-1 item 1. The snapshot path is not affected: pydantic's JSON parser turns deep nesting into a ValidationError, so it gives 503. Minimal fix: add RecursionError to the except in load_token_hashes. Pinned by test_deeply_nested_token_file_is_503_not_500[list|dict] (xfail strict); remove the marker with the fix.
2. Info (operations). A token-hash file saved with a UTF-8 BOM gives 503 "auth not configured", because `read_text(encoding="utf-8")` keeps the BOM and json rejects it. Windows PowerShell 5.1 `Out-File -Encoding utf8` writes exactly that, so an operator on this laptop could hit it. It fails closed (pinned by test_token_file_with_a_utf8_bom_fails_closed). If wanted, read with `utf-8-sig`, or say in the tokens CLI help how to write the file.
3. Info. The dev report says "only GET/HEAD routes exist". In fact HEAD returns 405 like every other non-GET method; FastAPI adds no HEAD route. That matches the brief ("every other method ... returns 405"). Only the report wording is off.
4. Info. A snapshot JSON with a duplicated key (e.g. "signals" twice) is accepted, last value wins (pydantic/jiter). The exporter (APP-1b) writes the file with json.dumps, which cannot produce duplicates. No action.

## Commands and results
- `git switch --detach b98e9b3`: no tracked changes. Free RAM 5.6 GB.
- `python -m pytest tests/invariants -q` → `841 passed, 1914 warnings in 80.72s (0:01:20)`. 825 plus the 16 new api-invariant cases.
- `python -m pytest tests/api tests/invariants/test_api_no_decision_logic.py -q` (brief's passing check) → 221 passed before my file; with it `235 passed, 2 xfailed, 1 warning`.
- `tests/invariants/test_api_no_decision_logic.py` with fastapi, starlette and uvicorn blocked in sys.modules → `16 passed` (CI has only base.txt).
- `python -m api.snapshot validate tests/api/fixtures/snapshot_ok.json` → exit 0 ("5 rows, 3 published"). Each of the 6 snapshot_bad_*.json → exit 1.
- Probe results through TestClient:

| probe | result |
|---|---|
| token file with BOM | 503 |
| token file nested 100k deep | 500, no no-store (finding 1) |
| snapshot with BOM | 503 |
| snapshot nested 100k deep | 503 |
| HEAD / OPTIONS | 405, nothing leaked |
| `/v1/pro/signals/` | 307 redirect, no data, no token in Location |
| lowercase `bearer` | accepted |
| token only in the query string | 401, empty body |
| two Authorization headers | the first decides; a second never upgrades |

## Tests added (tests/api/test_APP-1_tester.py: 14 + 2 strict xfails) and the mutant each killed
Mutants were applied to a scratch copy (git archive of b98e9b3), run, and restored. The restored copy gives 14 passed, 2 xfailed.
- a1 the LAST Authorization header decides → test_a_second_authorization_header_never_upgrades
- a2 token also accepted from `?token=` → test_token_in_the_query_string_is_not_accepted
- a3 bearer parser strips or splits on any whitespace → test_token_with_surrounding_or_inner_whitespace_is_refused
- a4 hash file accepts uppercase hex (then every token is 401 instead of 503) → test_uppercase_hash_file_fails_closed_not_401
- a5 bad entries skipped instead of failing the whole file → test_unknown_tier_name_fails_closed
- a6 summary counts unpublished rows → test_summary_counts_only_published_and_zero_for_an_empty_horizon
- a7 a valid empty snapshot answered 503 → test_an_empty_signal_list_is_served_as_empty_with_its_date
- a8 tokens CLI prints a fixed token → test_tokens_cli_prints_a_token_whose_hash_is_the_printed_line
- also passing, no dedicated mutant:
  - HEAD/OPTIONS leak nothing
  - the trailing-slash redirect carries no data
  - every watchlist row, published or not, has the exact disclaimer, and has entry/exit rules exactly when published
  - no stop/target/quantity/broker/order/price key in any response
  - a future decision_date is not stale (pins today's behaviour; LEAD logged that APP-1b must refuse a future date)
- The dev's six brief mutants (a)-(f) were reported in APP-1-dev.md; I did not repeat them.

## Flakiness
`pytest tests/api tests/invariants/test_api_no_decision_logic.py -q` 3 times: `235 passed, 2 xfailed` each time (4.90s, 5.32s, 5.05s). Pre-commit hook on 7d9551d: invariants 841 passed.

## For LEAD
Merge tester/APP-1 (7d9551d) with the task. If finding 1 is fixed, remove the xfail marker in the same commit.
