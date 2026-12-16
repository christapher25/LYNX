Task: APP-1
Role: DEV-A
Branch: app/api-snapshot-r2
Head SHA: b98e9b3
Result: READY
Date: 2026-12-08

## Commits (from main 2abbf74; main is an ancestor)
- 78ffed7 the API, tests, fixtures, config settings, invariant, lock pins
- 9c8b7e8 removes bytecode that 78ffed7 committed by mistake (api/__pycache__, tests/api/__pycache__): the repo has no .gitignore. Adding one is a shared-file change for LEAD.

## Files
api/__init__.py, api/disclaimer.py, api/snapshot.py, api/auth.py, api/tokens.py, api/main.py, api/routes/__init__.py (empty; see differences); config.py (three settings); requirements/lockfile.txt (exactly the four pins from LEAD: fastapi==0.165.2, opentelemetry-api==1.46.1, starlette==1.10.0, uvicorn==0.56.0, inserted in alphabetical order, CRLF kept, no other line changed); tests/api/ (test_api_snapshot.py, test_api_auth.py, test_api_config.py, test_api_app.py, fixtures/snapshot_ok.json plus 6 bad fixtures); tests/invariants/test_api_no_decision_logic.py.

## Tier matrix (fixture snapshot, measured with TestClient; status (body bytes))
| endpoint | none | garbage | lite | pro | max |
|---|---|---|---|---|---|
| /health | 200 (36 B) | 200 (36 B) | 200 (36 B) | 200 (36 B) | 200 (36 B) |
| /v1/lite/summary | 401 (0 B) | 401 (0 B) | 200 (430 B) | 200 (430 B) | 200 (430 B) |
| /v1/pro/signals | 401 (0 B) | 401 (0 B) | 403 (0 B) | 200 (1614 B) | 200 (1614 B) |
| /v1/max/watchlist | 401 (0 B) | 401 (0 B) | 403 (0 B) | 403 (0 B) | 200 (2382 B) |
Malformed Authorization headers ("Basic x", "Bearer", a bare token, "Bearer t extra") give 401 with an empty body. 401 also carries WWW-Authenticate: Bearer.
Auth file unset or invalid: every protected endpoint answers 503 {"detail": "auth not configured"}, whatever the token.
Snapshot absent or invalid: 503 {"detail": "no valid snapshot"}, and /health says "absent".

## Commands and results
- python -m pytest tests/api tests/invariants/test_api_no_decision_logic.py -q → before the code: collection errors (no api package); after: 225 passed with tests/invariants/test_config_database_url.py included. The 1 warning is TestClient's httpx2 deprecation notice, ignored as LEAD said.
- python -m pytest tests/invariants -q: run by the pre-commit hook on both commits, passed.
- The invariant with fastapi and starlette blocked (sys.modules[...] = None): 16 passed, so it runs on CI's base.txt.
- python -m api.snapshot validate tests/api/fixtures/snapshot_ok.json → exit 0 ("OK: ... 5 rows, 3 published"). Each of the 6 snapshot_bad_*.json exits 1.

## Tests (225 in the run above)
- snapshot contract:
  - the ok fixture loads; every bad fixture is refused (truncated, extra field, stop, target, percentile 1.2, the row's own disclaimer)
  - 16 more contract violations: schema 2, negative or NaN percentile, "yes" as a bool, rank 0, wrong entry rule, an exit rule that does not match the horizon, a horizon not listed, duplicate rows, empty symbol, naive timestamp, gate q > 1, extra gate field, missing model_version, duplicate rank, rank order that contradicts percentile order
  - the contract has no stop/target/disclaimer field; CLI exit codes
- auth:
  - sha256 hashing; the right tier per token; an equal-length wrong token is refused
  - compare_digest is called for EVERY entry, with no early exit
  - tier order; bearer parsing; bad or unset hash files give "not configured"
  - tokens CLI: prints the token once plus its hash line, writes nothing, refuses an unknown tier
- config: snapshot path; token path unset or empty is None; origins parsed; a wildcard origin raises; `import config` needs none of them
- app:
  - the full tier matrix with empty 401/403 bodies; malformed headers
  - the disclaimer on every signal object and on the summary; SignalOut cannot be built without the exact disclaimer
  - the summary has counts and no symbols; pro shows published rows only; the watchlist is ordered and unpublished rows have no entry/exit rule (WatchRow refuses one)
  - POST/PUT/PATCH/DELETE give 405 on all 4 paths; only GET/HEAD routes exist; no /docs, /redoc or /openapi.json
  - 503 for an absent snapshot and every bad fixture on every protected path; the snapshot is re-read per request
  - 503 for unset or bad auth for every token; default paths come from config
  - stale at 0 / 10 / 11 days; STALE_AFTER_DAYS == 10
  - no-store on every response, including errors and /health; no CORS header by default, only for listed origins
  - no token in the logs or in any response body, and no file path in a body
- invariant: AST scan of every api/*.py. No import of vanta, signals, features, scripts, pipeline, models, gates or data. No requests, httpx, urllib, urllib3, aiohttp, socket, http, importlib or subprocess. No __import__, import_module, exec or eval. Plus a self-test that the scan catches an import.

## Mutation proofs (api/main.py; applied, tests/api run, restored with git checkout --)
- (a) pro route gated at lite: test_tier_matrix (1 case)
- (b) disclaimer made optional and dropped from /v1/pro/signals: test_every_signal_and_the_summary_carry_the_disclaimer, test_a_signal_cannot_be_serialised_without_the_disclaimer
- (c) absent snapshot served as an empty signal list: test_no_valid_snapshot_is_503_and_nothing_is_served (and 22 more failures)
- (d) unset auth file treated as open access: test_unset_auth_file_is_503_never_open, test_bad_auth_file_is_503 (18)
- (e) 403 returns a JSON body: test_tier_matrix (3)
- (f) a POST route added: test_every_other_method_is_405, test_the_app_has_get_routes_only
git status was clean of tracked changes after each (only the then-tracked pycache, removed in 9c8b7e8).

## Provisional points, exactly as implemented
1. Lite = /v1/lite/summary: decision_date, generated_at_utc, stale, published_counts per horizon in `horizons` (string keys "20", "60"; 0 when none), disclaimer. No symbols.
2. Max watchlist: every row ordered by (horizon, rank); fields symbol, horizon, percentile, rank, published, disclaimer; entry_rule/exit_rule only on published rows (the keys are omitted on unpublished rows).
3. Disclaimer: the brief's text verbatim, in api/disclaimer.py.
4. Auth: sha256 token hashes in a JSON file (API_TOKEN_HASHES_PATH), compare_digest over all entries. Passkeys and Argon2id are noted in one docstring as a later, owner-approved task.

## Where I differed from the brief, and choices it left open
- Routes live in api/main.py (create_app). api/routes/ exists with an empty __init__.py. Splitting them out adds a module cycle for the test clock and gains nothing at this size.
- create_app takes a third keyword argument, allowed_origins (default: config.API_ALLOWED_ORIGINS), so the CORS test can inject origins. Paths default to config and are read per request; passing None means "not configured".
- 401/403 are decided before the snapshot is read, so an unauthenticated caller cannot learn whether a snapshot exists. /health (no token) does say present/absent, as the brief specifies.
- "Stale": (today in IST - decision_date) > 10 calendar days, measured on decision_date, not generated_at_utc. The brief does not name the field.
- /health "present" means a VALID snapshot: an invalid file reports "absent", matching the 503s.
- Contract checks beyond the brief: exit_rule must equal "close of session <h> after entry"; signal horizons must be listed in `horizons`; ranks are unique per horizon and agree with percentile order; generated_at_utc must carry a time zone; strict ints and bools. q in (0, 1], cap >= 1.
- The docs, redoc and openapi endpoints are disabled (smaller surface; not in the brief).
- config.py gained a wildcard check: API_ALLOWED_ORIGINS="*" raises (the brief says no CORS wildcard).
- No .gitignore exists in the repo, so bytecode was committed once and then removed (9c8b7e8). A .gitignore is LEAD's call (shared file).

## For LEAD: no long job
To run locally: `uvicorn api.main:app` from the main checkout with API_TOKEN_HASHES_PATH set in .env. Without it, every protected endpoint answers 503. Without a snapshot file (APP-1b writes it), they answer 503 too.

## Round 1 (2026-12-08): branch app/api-snapshot-r2, head b98e9b3, Result: READY
1. api/auth.py load_token_hashes now checks isinstance(v, str) before `v in TIERS`. An unhashable or non-string tier value (list, object, null, int) gives "not configured", so the protected endpoints answer 503 "auth not configured" instead of 500. Tests added:
   - test_bad_table_is_not_configured: list, object, null and int values
   - test_bad_auth_file_is_503: list and object values, through the app
   Before the fix, 4 of them failed (the list and object cases; null and int already failed closed). With the fix: all pass.
2. app/api-snapshot-r2 was created from main 17e3f27. The final files came over by explicit path (`git restore --source 9c8b7e8 --staged --worktree -- api config.py requirements/lockfile.txt tests/api tests/invariants/test_api_no_decision_logic.py`) and were committed with item 1 as ONE commit, b98e9b3.
   - Main changed none of these paths between 2abbf74 and 17e3f27, so config.py and lockfile.txt carry only this task's lines.
   - The commit holds no __pycache__, .env or data/ file.
   - The old branch app/api-snapshot is kept.
3. Staging is by explicit path only from now on.
Commands: python -m pytest tests/api tests/invariants/test_api_no_decision_logic.py -q → 221 passed (the count differs from the earlier 225 because that run also included test_config_database_url.py). The pre-commit invariant suite passed.
