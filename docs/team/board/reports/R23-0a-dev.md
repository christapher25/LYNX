# R23-0a DEV-A report: root .gitignore committed; dev compose on localhost with no default passwords (G1, G2)

Branch row23/dev-safety from main 3dee60f. Head 2c8bac4. Tests first: 1cd0de8 (failing). Spec: SECURITY_STANDARD.md SUP-1 and SUP-6.
No container was started, stopped or recreated. The owner's `.env` was not read or touched. The compose file was only validated with `docker compose config` and a dummy env file in the scratch folder.

## What changed
- **`.gitignore` (new, tracked):** the main checkout's file, minus the duplicate tail block ("Append to LYNX_V1\.gitignore" and its three lines). Every data, log, model and cache rule is kept. Added: `.env.*` (with `!.env.example` kept), `*.pem`, `*.key`, and API token material: `*token_hashes*`, `*tokens.json`, `*.token`.
- **`docker-compose.yml`:**
  - Every published port is `127.0.0.1:<host>:<container>`: Postgres `127.0.0.1:${POSTGRES_HOST_PORT:-5432}:5432` (5433 still works through that variable), Redis `127.0.0.1:6379`, Neo4j `127.0.0.1:7474` and `127.0.0.1:7687`.
  - `POSTGRES_PASSWORD`, `REDIS_PASSWORD`, `NEO4J_USER` and `NEO4J_PASSWORD` use `${VAR:?message}`, so compose refuses to start when one is unset. `lynx_dev_only` no longer appears anywhere. The non-secret `POSTGRES_DB` and `POSTGRES_USER` keep their defaults.
  - Redis starts with `redis-server --requirepass ${REDIS_PASSWORD:?...}`. Its healthcheck authenticates (`redis-cli -a "$$REDIS_PASSWORD" --no-auth-warning ping`).
  - Neo4j: `NEO4J_AUTH` is built from the two required variables, so it comes from `.env` only.
- **`config.py` (Redis and Neo4j credentials only):** lazy `REDIS_URL` (password quoted, 127.0.0.1, `REDIS_HOST_PORT` optional), `NEO4J_USER`, `NEO4J_PASSWORD`, `NEO4J_URI`. No default password; unset raises, and importing config never needs them. No Python client for Redis or Neo4j exists in the repo today, so there is nothing else to rewire. Future clients must read these names.
- **`.env.example`:** the four new variables with placeholders only (`change-me`).

## Tests (tests/invariants/test_R23_0a_dev_safety.py, 34, all pass; invariant suite 875 pass)
Tracked `.gitignore`; `git check-ignore` on a temp repo for `.env`, `.env.*`, nested `.env`, keys, token-hash files and the data, log and model rules; source files stay trackable; no duplicate tail; compose ports, no defaults, required form on every password variable; Redis requirepass and authenticating healthcheck; config credentials; `.env.example` placeholders; and (docker CLI present) `docker compose config` refuses with no env.

**Mutants (each kills named tests):**
| mutant | killed by |
|---|---|
| one port without 127.0.0.1 | test_compose_binds_localhost_and_has_no_default_passwords, test_neo4j_ports_are_the_browser_and_bolt_ports_on_localhost |
| `:-lynx_dev_only` default restored | test_compose_binds_localhost_and_has_no_default_passwords, test_neo4j_auth_and_postgres_password_come_only_from_env |
| Redis without requirepass | test_redis_requires_password |
| `.env` removed from `.gitignore` | test_root_gitignore_ignores_env_and_keys[.env], [sub/.env] |

## Process notes, disclosed
- The tests were committed failing first at tests/test_R23_0a_dev_safety.py, then moved into tests/invariants with the fix. Reason: the pre-commit hook runs tests/invariants, so a failing test there cannot be committed.
- The first fix commit was blocked by the hook: inside a hook, GIT_DIR leaks into the temp-repo `git init`. The temp-repo calls now drop the GIT_* variables (tested with GIT_DIR set).
- `.gitignore` was added with `git add -f`, because the main checkout's local exclude list (`.git/info/exclude`, shared by every worktree) lists `.gitignore`.

## Needed from LEAD after the merge
Remove the `.gitignore` line from the main checkout's `.git/info/exclude`. Until then the main checkout still hides the file (the merge itself tracks it; the line is only cosmetic after that, but remove it so a later edit shows).

## What the owner must do (nothing was done for them)
1. Add to `.env` (long random values): `POSTGRES_PASSWORD`, `REDIS_PASSWORD`, `NEO4J_USER` (neo4j), `NEO4J_PASSWORD`. Keep `POSTGRES_HOST_PORT=5433`. `DATABASE_URL` must carry the same Postgres password.
2. **Important:** Postgres and Neo4j apply their password only when their data volume is first created. The existing volumes keep the old password (the previous default, `lynx_dev_only`, unless the owner changed it). Either set `POSTGRES_PASSWORD` and `NEO4J_PASSWORD` in `.env` to the old values for now, or change the password inside the running service first (Postgres: `ALTER USER lynx PASSWORD '...'`; Neo4j: `ALTER CURRENT USER SET PASSWORD FROM '...' TO '...'` in cypher-shell), then set the same value in `.env`. Redis is different: `requirepass` applies at every start, so the new `REDIS_PASSWORD` takes effect on recreate.
3. Recreate the containers with one command from the repo folder: `docker compose up -d --force-recreate`. The named volumes (`postgres_data`, `redis_data`, `neo4j_data`) are kept; never add `-v` or run `docker compose down -v`.
4. Afterwards, anything on the laptop that connected to Postgres, Redis or Neo4j from another machine on the network stops working: that is the point (localhost only).
