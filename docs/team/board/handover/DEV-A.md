# DEV-A handover (2026-12-10, stop for the week)

Role: DEV-A. Worktree: C:\Users\chris\PycharmProjects\LYNX_V1-devA. No loop or cron job is running (CronList empty). Nothing is pushed.

## Branch and last commit
- Branch checked out now: **row23/rate-limits**, last commit **32fb10a** ("WIP R23-2b ..."), from main 2b6e73b. Tree clean for tracked files (untracked `catboost_info/` and `tests/_round2_never_written*` are not mine to stage).

## Done
- R26, R26 CA_TERMS change, R26b: merged (main eeb7969).
- **R23-2a** (one log scrubber, job bootstrap, git verdict cache, key-store content-digest stamp, user-key refresh, 8 more secret shapes): TESTER APPROVED 6e709e4, merged into main as 2b6e73b.
- Root cause worth remembering: a key-store handle compared (mtime_ns, size); Windows gives equal mtime_ns within a ~15 ms tick, so a same-size rotate+retire left a stale handle encrypting under a retired key. The stamp is now (size, blake2b digest).

## In progress: R23-2b (rate limits, APP-3), WIP commit 32fb10a
Built and tested (new file 44 passed, 2 skipped; tests/api and invariants pass; 19 mutants run, all killed):
- `api/ratelimit.py`: Redis fixed window per IP and per token (token hashed), stricter per-IP counter for `/v1/auth/` and `/v1/recovery/`; 429 + Retry-After; Redis down: sign-in class 503 (fail closed), others open with one WARNING a minute; 5 s circuit after a failure; errors carry the exception type only. Redis only through `config.REDIS_URL`.
- `api/guards.py` (pure ASGI, outermost): 413 (Content-Length and chunked), 400 bad length, 408 slow body, 504 handler timeout. `api/server.py`: uvicorn timeouts (localhost only).
- `api/main.py`: `create_app(..., limiter=...)`; `tests/conftest.py`: autouse fixture so the default limiter counts nothing in tests.
- `redis==8.2.0` pinned in serve.txt and lockfile, installed. pip-audit (run in a throwaway venv under the scratchpad, `redis==8.2.0 --no-deps`): "No known vulnerabilities found".
- Docs: APP-3 row in SECURITY_STANDARD.md names the implementation. Two MAY-SKIP entries added to tests/invariants/ci_expected_skips.txt for the opt-in Redis tests.
- Not run: the two opt-in Redis integration tests (`LYNX_REDIS_INTEGRATION=1`; no Redis or Docker on this machine). LEAD runs them.
- Limits are `Limits` defaults (120/min per IP, 60/min per token, 10/min sign-in), not yet config settings. No proxy header is trusted (peer address only).

## Exact next step
1. Check RAM (3.5 GB free or more, no python over 500 MB).
2. On row23/rate-limits: write `LYNX-team\reports\R23-2b-dev.md` (what is above, mutant list M1-M18 plus the declared-length one, the not-run integration tests, the limits and proxy notes), then SendMessage LEAD (`uds:\\.\pipe\LOCAL\cc-msg-37c38f85afe1bc893f94848662772003`) "READY" with the head SHA. If the commit message should not say WIP, make a new commit; do not amend.
3. After R23-2b is merged: R23-2c on its own branch from main. Owner answered YES (OWNER AA) to py_webauthn ("webauthn", Duo Labs): current stable release, pinned with ALL its dependencies in serve.txt and lockfile, pip-audit clean; paste the pip-audit output and the licences in the report. Scope: tasks/R23-2.md part 2c (AUTH-1/3/4/7) plus the carried R23-1b residuals (stale shredded user key is already fixed in 2a; remaining: `LYNX_ENV=prod` exactness, NULL `retained_until` backfill).

## Things to know
- Process: commit failing tests first, then code; run mutants and restore after each; explicit-path staging only; never `git add -A`; never stage `tests/_round2_never_written*` or `catboost_info/`; no `--no-verify`; commit only at 3.5 GB free or more. Commit trailer: Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>.
- Never write under `data/` or `logs/` (data is linked to the main checkout). Real-data runs and the Postgres/Redis integration tests are LEAD's.
- Bash heredocs mangle backslashes (`\n` became real newlines several times): write scripts with the Write tool, or build escapes with `chr(92)`. Many files here are CRLF: edit scripts must normalise newlines.
- The pre-commit hook runs the invariant suite (about 90 s to 3 min).
- A hook blocks shell commands naming the job allowlist file.
- Scratch dir: C:\Users\chris\AppData\Local\Temp\claude\s\591002994092\scratchpad\ (mutant scripts mut19-21.py, auditvenv\ for pip-audit).
- A background RAM-wait loop was reaped by the harness for low memory; do not restart it unasked.
