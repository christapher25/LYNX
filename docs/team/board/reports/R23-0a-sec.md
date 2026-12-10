# R23-0a security review (LEAD)

Head SHA: 2c8bac4 (row23/dev-safety; tests first 1cd0de8)
Result: CLEAR

## Scope
`.gitignore` (new, tracked), `docker-compose.yml`, `config.py` (Redis and Neo4j settings, lazy), `.env.example`, `tests/invariants/test_R23_0a_dev_safety.py`.

## Checked
- **Ports.** Every published port is on 127.0.0.1: Postgres (`POSTGRES_HOST_PORT`, so 5433 keeps working), Redis 6379, and Neo4j 7474 and 7687.
- **No default passwords.** POSTGRES_PASSWORD, REDIS_PASSWORD, NEO4J_USER and NEO4J_PASSWORD all use `${VAR:?}`, so compose refuses to start without them. No `lynx_dev_only` is left anywhere in the tree (git grep, excluding tests and docs, finds no other credential or URL). POSTGRES_USER and POSTGRES_DB keep non-secret defaults, which is acceptable.
- **Redis.** Redis starts with `--requirepass`, and its healthcheck authenticates and checks for PONG.
- **config.py.** `REDIS_URL`, `NEO4J_USER` and `NEO4J_PASSWORD` are resolved lazily and raise if unset, with no default. The password is URL-quoted, and the host is fixed to 127.0.0.1.
- **.gitignore** covers `.env`, `.env.*` except `.env.example`, `*.pem`, `*.key`, token-hash files, `*tokens.json` and `*.token`. No tracked file is newly matched (`.env.example` is re-included). All the earlier data, log and model rules are kept.
- **.env.example** holds placeholders only.
- Nothing was started, and `.env` and the containers were not touched.

## INFO (not a finding)
The Redis password is on the redis-server command line, so `docker inspect` and the process list inside the container show it. On this single-user laptop anyone who can run docker already controls the host, so it is accepted for dev. For production (R27), Redis must read the password from a config file or secret, never from argv.

## After the merge (LEAD)
Remove the `.gitignore` line from the main checkout's local exclude list. The owner must set the four variables in `.env` before recreating the containers. Postgres and Neo4j keep the password stored in their existing volumes (see reports/R23-0a-dev.md).
