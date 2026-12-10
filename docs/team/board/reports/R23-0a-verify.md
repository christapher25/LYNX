APPROVED (three LOW suggestions in R23-0a-test.md; none blocks the merge)

# R23-0a verify (TESTER, lean mode, 2026-12-10)
Head **2c8bac4** on row23/dev-safety, against tasks/R23-0a.md and SECURITY_STANDARD.md SUP-1 and SUP-6.

## Allowed paths
The diff from 3dee60f touches `.gitignore`, `docker-compose.yml`, `.env.example`, `config.py` (Redis and Neo4j credentials only), and tests/invariants/test_R23_0a_dev_safety.py. Nothing else: no `.env`, no container, no data, no CI file.

## Items
1. **SUP-1: met.** A tracked root `.gitignore` (added with `add -f` because of the shared local exclude) ignores `.env` and `.env.*` except `.env.example`, `*.pem`, `*.key`, token-hash and token files, and keeps every data, log and model rule; the duplicate tail block was dropped. No tracked file of this repository is matched by it. LEAD must remove `.gitignore` from the main checkout's local exclude list after the merge.
2. **SUP-6: met.** Every published port is `127.0.0.1:...` (Postgres through `POSTGRES_HOST_PORT`, 5433 still works; Redis; Neo4j 7474 and 7687); passwords only through `${VAR:?message}` (empty is refused too); `lynx_dev_only` is gone; Redis starts with `--requirepass` and its healthcheck authenticates and cannot pass on a refusal; `NEO4J_AUTH` is built from `.env` variables only. Non-secret `POSTGRES_DB`/`POSTGRES_USER` keep defaults.
3. **Clients read the password through config.py: met.** Lazy `REDIS_URL` (password percent-encoded, 127.0.0.1), `NEO4J_USER`, `NEO4J_PASSWORD`, `NEO4J_URI`; no default; importing config needs none. No Redis or Neo4j client exists in the repository today. `.env.example` has placeholders only and lists every required variable.
4. **No container touched: met.** The report gives the four variables, the volume-password caveat for Postgres and Neo4j, and the one recreate command (`docker compose up -d --force-recreate`, volumes kept).
- **Tests first / invariants / mutants: met** (DEV-A's 34 tests in tests/invariants, four mutants; mine add 71 tests and ten more mutants, all killed).
- **Not verified here:** `docker compose config` (Docker is not installed on this machine). My interpolation-level check covers the same properties; run the real command once with a dummy env file before recreating the owner's containers.

## Leakage and rule check
No real secret in the diff or in `.env.example`. config.py's errors name the variable, never a value. The only gap that touches secrecy in code is the unvalidated `REDIS_HOST_PORT` (LOW).

## Verdict
APPROVED at 2c8bac4.
