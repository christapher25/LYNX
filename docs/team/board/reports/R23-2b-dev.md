# R23-2b rate limits (APP-3): state note, NOT ready for review (2026-12-10, stopped for the week)
Branch row23/rate-limits, from main 2b6e73b. Code and tests are in the WIP commit 32fb10a. Nothing pushed.

## Done
- `redis==8.2.0` pinned in requirements/serve.txt and lockfile.txt and installed. pip-audit (throwaway venv, `redis==8.2.0 --no-deps`): "No known vulnerabilities found". No other package.
- `api/ratelimit.py`: Redis fixed window per IP and per token (token hashed, never stored raw); stricter per-IP counter for `/v1/auth/` and `/v1/recovery/`; 429 with Retry-After; Redis only through `config.REDIS_URL`. Redis down: sign-in class 503 (fail closed), other routes open with one WARNING a minute; a 5 s circuit after a failure; errors carry only the exception type.
- `api/guards.py` (outermost ASGI middleware): 413 (Content-Length, and chunked bodies read up to the limit), 400 bad length, 408 slow body, 504 handler timeout. `api/server.py`: uvicorn timeouts, localhost only. `api/main.py`: `create_app(..., limiter=...)`.
- Tests `tests/test_R23_2b_rate_limits.py`: 44 passed, 2 skipped; `tests/conftest.py` autouse fixture keeps a local Redis out of other tests. Names `test_rate_limit_429` and `test_body_over_limit_413` match the standard. 19 mutants, all killed.
- Docs: APP-3 row in SECURITY_STANDARD.md names the implementation. MAY-SKIP entries for the two opt-in Redis tests are in tests/invariants/ci_expected_skips.txt.
- Hook passed at commit (invariants 895 passed).

## Not done / next
1. Not run: the two opt-in Redis integration tests (`LYNX_REDIS_INTEGRATION=1`; no Redis or Docker here). LEAD runs them.
2. Write the full report (mutant list, limits and proxy notes below) and send READY with the head SHA. Do not amend 32fb10a; use a new commit.
3. Limits are `Limits` defaults (120/min IP, 60/min token, 10/min sign-in), not config settings yet; no proxy header is trusted (peer address only); the 429 does not carry CORS headers (CORS middleware is innermost).
4. Then R23-2c (passkeys, py_webauthn approved: current stable release, all dependencies pinned, pip-audit output and licences in the report).
