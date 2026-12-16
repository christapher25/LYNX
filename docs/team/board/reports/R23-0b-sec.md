# R23-0b security review (LEAD)

Head SHA: aa7f576 (row23/dev-safety-2, from main)
Result: CLEAR (1 INFO).

- **config.py `_port_env`:** `[0-9]{1,5}` and 1..65535, otherwise RuntimeError naming the variable only, never the value. `1@evil.example` can no longer move the Redis host. Behaviour change: an EMPTY `REDIS_HOST_PORT=` now raises (it used to fall back to 6379). Nothing reads REDIS_URL today; the owner's .env should leave it unset or set a number.
- **.gitignore:** adds prod.env, *.p12, *.pfx, id_rsa, id_ed25519 and credentials.json. The token-hash rule is narrowed to `/data/**/*token_hashes*`, and plaintext token lists (`*tokens.json`, `*.token`) stay ignored everywhere. `*.env` is to be added (no tracked file matches it).
- **.env.example:** a change-me warning for each password, plus the `$` interpolation note.
- **The test edits** (three R23-0a tester KNOWN_GAP pins and two invariant sample paths) flip pins to the agreed fixes; TESTER is to confirm.
- **INFO:** API_TOKEN_HASHES_PATH has no default. If it were ever set inside the repo outside data/, the narrowed rule would not ignore it. A later item: config refuses a token-hash path inside the repo outside data/.

## f1d9b78: CLEAR
`*.env` added, and `!.env.example` still applies (".env.example" does not match "*.env" anyway). Tests: prod, local, secrets and nested .env names are ignored; .env.example is tracked.
