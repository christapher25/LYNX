APPROVED at 97affc6 (R23-0c), with one INFO

# R23-0c test and verify report (TESTER, 2026-12-10)
Head **97affc6** on row23/redis-port (already up to date with main). Tester branch **tester/R23-0c (b9f5f4e)**, nothing pushed. The real `docker compose config` was run (dummy env, `--env-file` an empty file so the developer's own .env is never read); nothing was started.

## Suites (single files, 3 passes)
tests/test_R23-0c_tester.py (mine, 30 + 1 pinned INFO) with test_R23-0c_redis_port (DEV-A), invariants/test_R23_0a_dev_safety (33 + 1 skipped: no docker CLI on PATH), test_R23_0a_tester (71) and test_R23-0b_tester (63): 199 passed, 1 skipped every pass. tests/invariants run by the pre-commit hook on my commit.

## Items
1. **Redis mapping follows REDIS_HOST_PORT, default 6379, loopback only: met.** Real compose: unset or empty gives 127.0.0.1:6379; 6380, 1 and 65535 give the same on 127.0.0.1. Container side stays 6379. Postgres and neo4j ports are unchanged and do not follow the Redis variable.
2. **Hostile values fail closed in real compose:** `0.0.0.0:6380`, `6380:6379`, `6380/udp`, `-1`, `abc`, `1 2`, `99999`, `127.0.0.1:1`, `:`, `::1`, `6380,6381`, `$HOME`: compose errors ("invalid IP address" / "invalid hostPort"), and no accepted value publishes on another address (every bind in the resolved config is 127.0.0.1).
3. **The edit to the invariant test_R23_0a_dev_safety is exactly one line** (the Redis ports assertion now expects `127.0.0.1:${REDIS_HOST_PORT:-6379}:6379`); nothing else in the file changed. The REDIS_PASSWORD requirement (`:?`, no default) is unchanged and still fails without it.
4. **Diff of docker-compose.yml: one line.**

## Finding
**INFO, compose accepts a range.** `REDIS_HOST_PORT=6380-6390` publishes a loopback range in compose while `config._port_env` refuses it, so compose and the app can disagree for that value (the app fails loudly at config access, so no silent wrong port). Pinned.

## Mutants (scratch copy of 97affc6 + my file; each fails a named test)
Fixed 6379 (fails the 6380, 1, 65535 cases), no loopback bind (fails), default 6380 (fails), container side follows the variable (fails), Postgres follows the Redis variable (fails): all killed.

## Verdict
APPROVED at 97affc6.
