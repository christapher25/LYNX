# APP-1: FastAPI backend, read-only snapshot of the latest published signals (queue row 22a)

Status: assigned 2026-11-16 · Lane: DEV-A · Branch: `app/api-snapshot` (from main) · After R20-11.

## Owner order (2026-11-16)
"FastAPI backend serving the latest published signals (current B1 baseline through the existing gate) as a read-only snapshot, with tiers enforced on the server and the disclaimer on every signal; tests first. No decision logic in clients and no trade execution, ever."

## Sources
v6 architecture sections 3.1, 3.2, 13.2 and 17 item 2; CLAUDE.md forbidden list; `scripts/run_paper_log.py::decision_rows` (the fields a decision row carries: symbol, horizon, score, percentile, pub_<arm>, published, regime_posterior, model versions, calibration status); `docs/vanta/M3_PREREG.md` section 3 (hold-to-horizon: entry at the next session open, exit at the horizon-end close, NO stop, NO target).

## Design fixed by LEAD (provisional points are marked; they are listed for the owner in OWNER.md item 01)
1. The API computes NOTHING. It reads one snapshot file, `config.SIGNAL_SNAPSHOT_PATH` (add to config.py: `PROCESSED_DATA_DIR / "signal_snapshot" / "latest.json"`), validates it against a pydantic model, and serves it. No import from `vanta/`, `signals/`, `features/`, `scripts/`, no model load, no database, no network call. A test enforces the import rule by scanning the imports of the `api` package.
2. Snapshot contract (`api/snapshot.py`, pydantic v2, extra fields forbidden): `schema_version` 1; `decision_date`; `generated_at_utc`; `model_version`; `gate` {q, cap, arm}; `source` (free text naming the producing run); `horizons` [20, 60]; `signals`: list of {symbol, horizon, entry_rule = "next session open", exit_rule = "close of session <horizon> after entry", percentile (0-1), published (bool), rank (1 = highest percentile within its horizon)}. There is NO stop and NO target field: the current baseline has none, and a missing value is never invented. Who writes the file is a later task (APP-1b, exporter from the paper log); this task ships only the contract, a validator CLI (`python -m api.snapshot validate PATH`) and test fixtures.
3. Endpoints (GET only; every other method on every path returns 405; there is no write endpoint and no endpoint that takes an order, a quantity or a broker field):
   - `GET /health` (no token): {"status": "ok", "snapshot": "present" | "absent"}.
   - `GET /v1/lite/summary` (Lite, Pro, Max): decision_date, generated_at_utc, per-horizon COUNT of published signals, disclaimer. No symbols. (PROVISIONAL: v6 says the exact Lite contents are fixed at Stage 26.)
   - `GET /v1/pro/signals` (Pro, Max): the signals with published == true, each with its own `disclaimer` field, plus snapshot metadata.
   - `GET /v1/max/watchlist` (Max): every signal row ordered by horizon, rank, as a watchlist: symbol, horizon, percentile, rank, published, disclaimer, and NO entry_rule/exit_rule for rows with published == false (v6 section 17 item 2 recommendation; PROVISIONAL).
4. Tiers on the server: `Authorization: Bearer <token>`. Missing, malformed or unknown token: 401 with no body. A valid token whose tier is too low: 403 with NO body (v6 13.2). Tier order Lite < Pro < Max. Tokens are never stored: `config.API_TOKEN_HASHES_PATH` (from `.env`, no default; unset -> every protected endpoint answers 503 "auth not configured", never open access) points to a JSON file of {sha256_hex_of_token: tier}; lookup compares with `hmac.compare_digest` over all entries. A helper CLI `python -m api.tokens new --tier pro` prints a new random 32-byte urlsafe token ONCE and its hash line; it writes nothing. (PROVISIONAL: v6 names passkeys and Argon2id; that needs a new dependency and is a later, owner-approved task. One comment in the code, nothing more.)
5. Disclaimer: one constant in `api/disclaimer.py`, attached by the server to EVERY signal object and to the summary; a response-model validator makes it impossible to serialise a signal without it. Text (PROVISIONAL, owner to confirm wording): "Research output of an academic project. Not investment advice and not a recommendation to buy or sell. LYNX does not execute trades. The selection gate has not met its pre-registered acceptance criteria (M3: NO-GO), so these signals are unvalidated. Past results do not predict future returns."
6. Snapshot absent or invalid: protected endpoints answer 503 with {"detail": "no valid snapshot"}; never an empty list that could read as "no signals today". A snapshot older than 10 calendar days is still served but every response carries `"stale": true` (constant `STALE_AFTER_DAYS = 10`).
7. Responses carry `Cache-Control: no-store`; no CORS wildcard (allowed origins from `config.API_ALLOWED_ORIGINS`, default empty = same-origin only); errors never echo the token or a file path; Loguru logging without the Authorization header.
8. Layout: `api/__init__.py`, `api/main.py` (app factory `create_app(snapshot_path=None, token_hashes_path=None)` so tests inject tmp files), `api/snapshot.py`, `api/auth.py`, `api/disclaimer.py`, `api/tokens.py`, `api/routes/` (existing empty folder). FastAPI and uvicorn are already in `requirements/serve.txt`; if they are not installed in the venv write a NOTE (LEAD installs; you add no dependency). Tests use `fastapi.testclient` (httpx is in the lockfile).

## Allowed paths
`api/**`, `tests/api/**`, `config.py` (the three new settings only, lazy like DATABASE_URL: importing config without them must still work), `tests/invariants/test_api_no_decision_logic.py` (new).

## Tests to write first
Tier matrix: for each endpoint x {no token, garbage, lite, pro, max} the exact status, and for 401/403 an EMPTY body. Every signal object in every response has the disclaimer (also when a snapshot row tries to carry its own, different text: rejected as an extra field). Unpublished rows never appear in `/v1/pro/signals`; unpublished rows in the watchlist have no entry/exit rule. POST/PUT/PATCH/DELETE on every route: 405. Snapshot absent, truncated JSON, extra field, a `stop` or `target` field, a row with percentile outside 0-1: 503, nothing served. Auth file unset: 503, not open. Stale flag at 10 and 11 days. Import scan invariant (api imports none of vanta, signals, features, scripts, pipeline, models, and makes no outbound HTTP call). Token compare uses compare_digest (unit test on the helper with equal-length wrong tokens). Token never appears in logs (capture Loguru output).
## Mutation proofs
(a) tier check reversed for one endpoint; (b) disclaimer dropped from one route; (c) absent snapshot served as an empty list; (d) unset auth file treated as open access; (e) 403 returns a JSON body; (f) a POST route added.

## Passing check
`python -m pytest tests/api tests/invariants/test_api_no_decision_logic.py -q` green; `python -m pytest tests/invariants -q` green; `python -m api.snapshot validate tests/api/fixtures/snapshot_ok.json` exits 0 and the bad fixtures exit 1.

## Evidence for the report
The tier matrix as a table (endpoint x token -> status, body length); test and mutation output; the list of provisional points exactly as implemented.

## Out of scope
The exporter that writes the real snapshot (APP-1b; it must not touch the paper log before the owner gives the backfill go). Users, sign-up, payments, passkeys, admin, the immutable signal log, explanations/LLM text, charts, Next.js (APP-2), mobile (APP-3). Deployment.

## LEAD answer to NOTE-DEV-A-20261207-2330
Installed in the main venv: fastapi 0.165.2, uvicorn 0.56.0, starlette 1.10.0, opentelemetry-api 1.46.1 (a fastapi requirement). Add exactly these four pins to requirements/lockfile.txt in this task (keep it UTF-8; change no other line). You may create api/ and api/routes/. No telemetry exporter or SDK.
CI installs only requirements/base.txt: anything under tests/invariants/ must import and pass without fastapi. Endpoint tests go in tests/ outside invariants.

## Round 1 fixes (LEAD review of 9c8b7e8, 2026-12-08)
1. REQUIRED (LOW, fails closed): api/auth.py load_token_hashes: an unhashable tier value (e.g. `{"<hash>": ["pro"]}`) makes `v in TIERS` raise TypeError, so the request ends in a 500 instead of 503 "auth not configured". Check `isinstance(v, str)` first; test with a list and an object value.
2. REQUIRED: history without bytecode. 78ffed7 holds 10 __pycache__ files that would be pushed with the branch. Create app/api-snapshot-r2 from main (17e3f27) and bring over the final files by explicit path (`git restore --source 9c8b7e8 --staged --worktree -- api config.py requirements/lockfile.txt tests/api tests/invariants/test_api_no_decision_logic.py`), then commit with item 1. No rebase, no amend; keep the old branch.
3. From now on, every task: stage files by explicit path, never `git add -A`, `git add .` or a bare folder that may hold __pycache__. In the worktrees .env and data\ are NOT ignored (the owner keeps .gitignore local to the main checkout).
Accepted as built: routes in api/main.py, docs endpoints off, staleness measured on decision_date.
Logged for later, not this round: login/request rate limits before any deployment; the exporter (APP-1b) must refuse a decision_date in the future.
