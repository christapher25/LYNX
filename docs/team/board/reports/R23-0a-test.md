APPROVED (with three LOW and two INFO items)

# R23-0a test report (TESTER, 2026-12-10)
Head **2c8bac4** on row23/dev-safety (tests first 1cd0de8), from main 3dee60f. Tester branch **tester/R23-0a at 2097571** (on 2c8bac4), nothing pushed. Temp repos and parsed files only: no container started, the owner's `.env` and running containers untouched, nothing under data/. Temp-repo git calls drop GIT_*.

## Suites at the head
| Suite | Result |
|---|---|
| tests/test_R23_0a_tester.py (mine, 71) and tests/invariants/test_R23_0a_dev_safety.py (33 passed, 1 skipped), 3 passes | all passed each pass |
| tests/invariants (pre-commit on 2097571) | 874 passed, 1 skipped |
**Not run: `docker compose config`.** Docker is not installed on this machine, so DEV-A's docker-dependent test is the 1 skip. I reimplemented compose's interpolation for the forms the file uses (`${VAR}`, `${VAR:-d}`, `${VAR:?msg}` with empty counted as unset, `$$`) and parsed the file with PyYAML, which checks the same properties; LEAD (or the owner) should still run `docker compose config` once with a dummy env file before the real recreate.

## What I attacked (71 tests)
- **.gitignore:** `.env` at depth 1 and 4, `.env.local/.production/.test`, `mobile/.env`, `web/.env.local`, `.pem`, `.key`, `.token`, `tokens.json`, `token_hashes`, and the data/log/model rules, all ignored; `.env.example` (also nested), `config.py`, the CI workflow, `api/auth.py`, `tests/test_token_budget.py`, `scripts/ci_equivalent.py`, `data/raw/DATA_NOTES.md`, `docs/vanta/*` and others stay trackable; **no file tracked in this repository is matched by the root rules**; a tracked file that later matches still shows its edits.
- **Compose, after interpolation:** exactly postgres, redis, neo4j; every published port is `127.0.0.1:<host>:<container>` (Postgres with `POSTGRES_HOST_PORT` = 5433 or empty both keep the prefix); no `0.0.0.0`, `network_mode`, `privileged`, `cap_add`, `pid`, `devices`, `extra_hosts`, `expose`, host-path or docker.sock volume; each of the four secrets unset or empty is refused naming the variable; every variable named like a secret uses `:?`; Redis's command is exactly `redis-server --requirepass <pw>` and, for a password full of shell and URL characters, stays one argument, while the healthcheck reads `$REDIS_PASSWORD` from the environment, authenticates, and cannot pass without `PONG`; `NEO4J_AUTH` is `user/password` from the environment only.
- **.env.example:** every variable compose requires is listed, with placeholders, and no real-looking secret.
- **config.py:** importing config needs none of the new variables; `REDIS_URL`, `NEO4J_USER`, `NEO4J_PASSWORD` raise `RuntimeError` naming the variable when unset or empty (and never print a value); the Redis URL round-trips passwords with `@ : / % $ ? # space`, non-ASCII and 300 characters, always to 127.0.0.1:6379/0; `NEO4J_URI` is `bolt://127.0.0.1:7687`.

## Mutants (scratch copy of 2c8bac4 plus my file; each fails a named test)
| Mutant | Killed by |
|---|---|
| k1 Redis healthcheck without the password | healthcheck test (2 fail) |
| k2 Redis healthcheck that cannot fail (no grep) | healthcheck test |
| k3 URL password not quoted | the round-trip test (2 fail) |
| k4 empty credential accepted | the unset/empty test (3 fail) |
| k5 `!.env.example` removed | the trackable-source test (2 fail) |
| k6 REDIS_PASSWORD missing from .env.example | the cross-check (2 fail) |
| k7 Neo4j port on all interfaces | the ports test |
| k8 Redis password given a default | the required-form test |
| k9 docker.sock mounted | the exposure test |
| k10 `.env.*` ignore removed | the ignore test (4 fail) |
After the restore: 71 passed. DEV-A's four mutants are in R23-0a-dev.md.

## Findings
1. **LOW, secrets in other file names are not ignored.** Only `.env` and `.env.*` (and `*.pem`, `*.key`) are. `prod.env`, `deploy/local.env`, `keystore.p12`, `cert.pfx`, `id_rsa` and `credentials.json` would be staged by `git add -A`. The brief named only the first group, so this is a suggestion: add `*.env`, `*.p12`, `*.pfx`, `id_rsa*`. Pinned: `test_KNOWN_GAP_a_secret_in_a_named_env_file_is_not_ignored`.
2. **LOW, `*token_hashes*` is too wide.** It matches any path containing the text, so a future `api/token_hashes.py` or `tests/test_token_hashes.py` is untracked with no warning (nothing tracked matches today). Safer: name the one file the API writes (`/…/token_hashes.json`), or anchor it. Pinned: `test_KNOWN_GAP_a_source_file_with_token_hashes_in_its_name...`.
3. **LOW, `REDIS_HOST_PORT` is not validated.** `1@evil.example` makes the URL's host `evil.example`, so the password goes there. Only whoever controls the environment can do it, but the 127.0.0.1 guarantee should hold in the URL builder too: `int()` and a range check. Pinned: `test_KNOWN_GAP_redis_host_port_is_not_validated...`.
4. **INFO, the Redis password sits in the container's command line** (`docker inspect`, process list inside the container). The brief asked for exactly `--requirepass ${REDIS_PASSWORD:?...}`; a config file, or `sh -c 'exec redis-server --requirepass "$REDIS_PASSWORD"'`, would hide it from inspect. Localhost only mitigates.
5. **INFO, `cp .env.example .env` starts the services with `change-me`.** `:?` rejects unset and empty, not the placeholder. A README line or a wrapper check would cover it. Also, compose's own .env parsing interpolates `$` in an unquoted value: owners should avoid `$` in the generated passwords or single-quote them (not tested, no docker here).

## Notes from DEV-A's report that I confirm
The owner must set the four variables; Postgres and Neo4j keep the old password in their existing volumes until it is changed inside the service (the report's step 2 matters: with a new `POSTGRES_PASSWORD` the app will fail to log in); Redis applies `requirepass` on every start; recreate with `docker compose up -d --force-recreate`, never `-v`. LEAD must remove `.gitignore` from the main checkout's `.git/info/exclude` after the merge (the shared exclude list is why `git ls-files -ci --exclude-standard` lists `.gitignore`, `mobile/.gitignore` and `web/.gitignore` today).
