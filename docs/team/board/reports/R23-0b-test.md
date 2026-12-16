APPROVED at f1d9b78 (R23-0b), with one INFO

# R23-0b test and verify report (TESTER, 2026-12-10)
Head **f1d9b78** on row23/dev-safety-2 (code aa7f576, tests first e78db86, then the `*.env` follow-up). Tester branch **tester/R23-0b** (on f1d9b78), nothing pushed. Temp repos (GIT_* cleared) and env variables only. Allowed paths respected: config.py (port parsing only), .gitignore, .env.example, tests.

## Suites (single files, 3 passes)
tests/test_R23-0b_tester.py (mine, 63): 63 passed every pass; tests/test_R23-0b_safety2.py (DEV-A, 58), tests/test_R23_0a_tester.py (71) and tests/invariants/test_R23_0a_dev_safety.py (33 + 1 skipped): all passed. tests/invariants run by the pre-commit hook on my commit.

## Items
1. **Port: met.** `_port_env` accepts only 1 to 65535 written with ASCII digits (surrounding whitespace trimmed, leading zeros fine); anything else raises a RuntimeError naming the variable and the range and never the value. Checked with 23 hostile values: `1@evil.example`, `0`, `65536`, `70000`, `abc`, empty, blanks, `-1`, `+80`, `1e3`, `80.0`, `6379/0`, `6379:1`, Arabic-Indic and full-width digits, `0x1BEB`, `123456`, `1 2`, `6379@evil`, `http://evil`, `%36379`, `NaN`, `inf`: all refused, no message contains the value; valid values (`6379`, `1`, `65535`, ` 6380 `, `06379`, `6379` + newline) give the integer in the URL, the host stays 127.0.0.1 even with a URL-special password, an unset port gives 6379, and a bad port neither breaks importing config nor the other credentials. My R23-0a LOW is closed.
2. **.gitignore: met.** `prod.env`, `*.env` (so `local.env`, `secrets.env`, nested names), `*.p12`, `*.pfx`, `id_rsa`, `id_ed25519` and `credentials.json` are ignored at any depth; `.env.example` (also nested) stays trackable; `id_rsa.pub`, `id_ed25519.pub`, `credentials.json.example`, `env.md`, `docs/environment.md`, `src/envelope.py` are not hidden. The token-hash rule is anchored: `/data/**/*token_hashes*` ignores `data/token_hashes.json` and any depth below data/ and leaves `api/token_hashes.py`, `tests/test_token_hashes.py`, `docs/token_hashes.md`, `datax/` and `mydata/` trackable. No file tracked in the repository is hidden by the rules.
3. **.env.example: met.** A "must be changed from change-me" line for each of the three passwords, the `$` interpolation warning (single quotes or `$$`), no real-looking secret. (Each warning appears twice per password, a general line and a per-variable one: cosmetic.)

## Finding
**INFO, a token-hash file outside data/ is no longer ignored.** `API_TOKEN_HASHES_PATH` has no default and the rule is anchored at `/data/`, so a hash file at the repository root or under another folder is visible to `git add` (DEV-A noted it). Only the owner's choice of path prevents a commit; a guard in `_api_token_hashes_path` (refuse a path inside the repository and outside data/) would close it. Pinned.

## Mutants (scratch copy of f1d9b78 plus my file; each fails a named test)
Port check removed (25 fail), digit class widened to `\d` (3), token-hash rule widened back to `*token_hashes*` (7), `*.env` removed (4), `id_rsa` removed (2): all killed. DEV-A's four are in R23-0b-dev.md.

## Verdict
APPROVED at f1d9b78.
