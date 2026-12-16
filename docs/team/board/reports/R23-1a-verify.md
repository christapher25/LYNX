CHANGES REQUIRED (findings 1 and 2 of R23-1a-test.md; everything else conforms with LOW items)

# R23-1a verify (TESTER, lean mode, 2026-12-10)
Head **190d49e** on row23/data-crypto, against tasks/R23-1a.md, docs/security/SECURITY_STANDARD.md (DATA-1 to DATA-6, DATA-9) and LEAD's two security reviews.

## Allowed paths
api/privacy/** (register, crypto, records, scrubber, CLI), config.py (three key-path pointers, no default), docs/security/PERSONAL_DATA.md and KEY_RECOVERY.md, tests/**. requirements untouched (`cryptography` 51.0.1 was pinned earlier by the owner's OK). No key, database, route or .env.

## Items
1. **DATA-1 register: met.** Exactly three launch fields with purpose and retention, the doc and the code pinned to each other.
2. **DATA-2 field encryption: met.** AES-256-GCM, fresh random 96-bit nonce, the field name and key id as associated data (a value moved to another field or key id fails), plaintext absent from the stored form, tampering and malformed values are `DecryptionError`.
3. **DATA-3 rotation: met.** Idempotent rotate, old values readable until rotated, retire only when no value uses the key and it is not active; ids never reused. Hardening (LOW): `active` and `highest` of the store are unvalidated.
4. **DATA-4 blind index: met.** HMAC-SHA256 with a separate key that never rotates; trim and lowercase.
5. **DATA-9 custody: partly.** Master key from a file or env var named in config, never in the repo (this checkout; LOW: another worktree is not recognised), scrypt plus AES-GCM backup with bounds on restore (LOW: 1 GiB upper bound, `1e400` raises `OverflowError`), passphrase from env only, CLI refuses cheap backups. **Gap:** the key store is not part of the backup or the drill (MEDIUM).
6. **DATA-6 scrubber: partly.** One loguru patcher covering every sink, the message, formatted arguments, exceptions and str/dict/list/tuple extras; the registered fields as key=value, JSON and quoted values. **Gaps:** a URL-encoded email and non-ASCII addresses (MEDIUM), an unquoted multi-word device label (LOW), objects, sets and exceptions in extra (LOW).
7. **DATA-5: met.** Token hashes unchanged; no password field in any model.
- **Tests first, mutants: met** (DEV-A's 43 tests and mutants; mine add 89 tests and 11 mutants, all killed).

## Leakage and rule check
No key material in the repository, the tests or the doc; tests use temp keys only; the scrubber and the vault never print the master key. Nothing is written inside the repository by the tests (my own inside-repo test uses a unique name and a refusal leaves nothing).

## Verdict
CHANGES REQUIRED for the key-store backup (doc and, ideally, a command and a drill step) and the URL-encoded email. Both are small. If LEAD prefers to track them as R23-1b preconditions, the verdict becomes APPROVED with the LOWs.
