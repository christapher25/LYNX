Task: R23-2b (rate limits, APP-3)
Role: DEV-A
Branch: row23/rate-limits (WIP 32fb10a from main 2b6e73b, then `git merge main` d10551f, clean, no conflicts; no rebase)
Head SHA: 0dd3447
Result: READY
Date: 2026-12-16

## Commands and results
- `python -m pytest tests/test_R23_2b_rate_limits.py -q` -> 44 passed, 2 skipped (the two opt-in Redis integration tests; no Redis here, LEAD runs them with `LYNX_REDIS_INTEGRATION=1`).
- `python -m pytest tests/api tests/test_R23-2a_tester.py tests/test_R23_2a_unified_scrubber.py tests/test_R23-0b_safety2.py tests/test_R23_1a_privacy.py -q` on the merged tree -> 656 passed.
- Pre-commit invariants on the merge commit passed (the hook runs on commit). Free RAM was 5.2 GB.

## Built
- `redis==8.2.0` pinned in requirements/serve.txt and lockfile.txt, installed; pip-audit of `redis==8.2.0 --no-deps` in a throwaway venv: "No known vulnerabilities found". No other package.
- `api/ratelimit.py`: Redis fixed window (INCR + EXPIRE NX in one transaction); per-IP counter on every route, per-token counter (sha256, never the token) when a bearer token is sent, a stricter per-IP counter for `/v1/auth/` and `/v1/recovery/`; 429 with Retry-After. Redis only through `config.REDIS_URL`. Failure policy: sign-in class 503 (fail closed, ERROR log), everything else fails open with one WARNING a minute; a 5 s circuit after a failure so a dead Redis costs one short timeout; errors carry only the exception type (no URL, no password).
- `api/guards.py` (outermost ASGI middleware): 413 (Content-Length and chunked bodies, bounded), 400 bad or negative length, 408 slow body, 504 handler timeout. `api/server.py`: uvicorn timeouts, localhost only. `api/main.py`: `create_app(..., limiter=...)`.
- Tests: `test_rate_limit_429`, `test_body_over_limit_413`, Retry-After present, IP vs token keying, both Redis-down cases, guards. `tests/conftest.py` autouse fixture keeps a local Redis out of other tests. MAY-SKIP entries for the two opt-in tests are in tests/invariants/ci_expected_skips.txt (LEAD: they are new skips, pass --allow-new-skips with that reason).

## Mutation proofs (restored with git checkout; all killed; tests/test_R23_2b_rate_limits.py)
`>` becomes `>=` 8 tests; token counter skipped 2; token stored raw 1; sign-in fails open 3; read-only fails closed 3; Retry-After 0 gives 2; window missing from the key 1; sign-in shares the IP cap 2; body limit off 1; chunked limit off 1; no handler timeout 1; negative length accepted 1; down circuit never opens 1.

## Differences / notes for LEAD
1. Limits are the `Limits` defaults (120/min per IP, 60/min per token, 10/min sign-in), not config settings yet.
2. No proxy header is trusted (peer address only). Behind a reverse proxy every client would share one IP key: a trusted-proxy setting is needed before that deployment (R23-2c or a follow-up).
3. The 429/503/413 replies carry no CORS headers (the CORS middleware is innermost); a browser client sees an opaque failure. Fine for the current clients; note for the web app.
4. The API has only GET routes, so MAX_BODY is 64 KiB and any body is unusual.
5. Not run here: the two Redis integration tests (LEAD).
6. Long job for LEAD: none.
