CHANGES at 866c4be (R23-2a): one order-dependent test of DEV-A's fails after another test file; key custody and the job bootstrap passed everything I tried. LOW findings pinned.

# R23-2a test and verify report (TESTER, 2026-12-10)
Head **866c4be** on row23/scrubber-on. Tester branch **tester/R23-2a** (that head + tests/test_R23-2a_tester.py, 97 tests), nothing pushed. Temp folders, temp git repos and subprocess jobs only; no real key store, no database, no data/.

## CHANGES 1 (test, order-dependent): `test_the_api_process_has_the_patcher_installed_and_installing_twice_is_a_no_op`
It does `import api.main` and then asserts the patcher is installed, but the install is in `create_app()` (run at the first import only). When `api.main` was already imported by an earlier test and an earlier test then called `uninstall()`, the import does nothing and the assert fails (`None is S._patch`).
Repro: `pytest tests/test_R23_1a_privacy.py tests/test_R23_2a_unified_scrubber.py` gives 1 failed, 93 passed (alone the file passes). Several files call `uninstall()` (R23_1a_privacy, R23_1a_round3, R23-1c x3, R23-1b_userstore), and they sort before it, so a full run in file order is exposed too. Fix: call `api_main.create_app()` first in that test (it is idempotent), then assert.

## Key custody (priority 1): no break found
- Stamp is `(size, blake2b-16 of the content)`; unreadable file gives None (then a reload with retries); a missing file gives None.
- One read serves document and stamp (a mutant with a second read is killed by my test that feeds different bytes on the second read); `_save` stamps the payload it wrote and a second handle agrees after one refresh.
- The real Windows race: three handles, 12 rounds of rotate by one, retire by another, with the mtime pinned by `os.utime` and the size unchanged: every handle's next `encrypt` uses the key that is on disk. A stale handle that still held k1 follows to k2.
- 12 threads creating user keys through 12 separate handles: none lost; 8 concurrent rotates: ids k2..k9 unique, `highest` 9; 5 creates and 5 deletes of different users at once: exactly the 5 kept remain.
- A reader meeting a replace (three PermissionErrors) gets a good reload; a permanently unreadable store fails closed (KeyCustodyError) and never encrypts under the cached key; a deleted store raises; garbage raises and the handle recovers when the file is restored; a whitespace-only change just reloads.
- **LOW (carried from R23-1b, still open): `encrypt_for` / `decrypt_for` / `has_user_key` use the cached user key without checking the stamp.** The API handle can still encrypt a value for a user whose key another process (the purge job) already deleted (pinned `test_KNOWN_GAP_encrypt_for_uses_a_user_key...`; it flips when `_user_key` refreshes). The fix is `self._refresh_if_changed()` in `_user_key`.
- **INFO, cost:** the stamp now reads the whole file on every encrypt. Measured: 1,000 users 0.9 ms, 10,000 users 3.3 ms, 100,000 users 28 ms (file 12 MB; a reload is 83 ms). Fine today; a hybrid (stat first, digest only when the mtime is within a second or two of now or the stat changed) would keep it O(1).

## Scrubber (priority 2)
Everything in my 28-shape "must scrub" set passes (URL credentials incl. glued scheme, empty user, `+srv`, Bearer/Basic, name=value, JSON, quoted with spaces, DSN, amqp/smtp, header dicts, DATABASE_URL). 17 ordinary lines are untouched. Gaps still open (LOW, pinned as KNOWN_GAP tests, none new in the rules DEV-A touched):
- `x-api-key` and `api-key` (hyphen), `Cookie:` / `Set-Cookie:` values, `passphrase=`, `password%3D...` (URL-encoded), `//u:pw@h` (no scheme), `--password X`, `-pX`, `curl -u user:pw` (command lines);
- `Authorization: Token|ApiKey|Digest <value>`: only Bearer and Basic are handled; the value after another scheme word leaks;
- a quoted password with an escaped or doubled quote inside (`"a \" secret"`, `'it''s secret'`): the rest after the quote leaks;
- a PEM private-key block with no keyword in front.
Over-redaction (INFO, pinned): `token_count=12`, `tokens: 1200`, `secrets_found=0`, `password_changed_at=...`, and any `key=` at a word start (`key=value pair`) have their value redacted. Harmless but it hides counters in logs.

## run_job bootstrap (priority 3): fine, one gap
Exit code is the job's own (0, 3, SystemExit 1, an exception gives 1, a bad argument gives 2); `sys.argv`, `__name__ == "__main__"`, `__file__` and sys.path[0] as for a plain run; a module keeps its program name (`python -m json.tool`); missing module or script gives 1. The status file says `installed`; a blocked scrubber import gives `NOT installed: ImportError`, the job runs, stderr says so; an unwritable status path does not stop the job; `_await_scrubber_status` gives the report, `unknown` when the job ends without one or the file is empty, and times out; `status` prints `log scrubber NOT installed ...` / `unknown ...` and nothing when installed.
- **LOW (pinned): an uncaught exception's traceback and `sys.exit("text")` go to the job's stderr log unscrubbed** (Python's own printer, not a loguru sink): `raise ValueError("https://u:pw@h/x")` appears whole in the error log. Fix idea: have the bootstrap set `sys.excepthook` to print the scrubbed traceback, and scrub the `SystemExit` text.
- INFO: `data_refresh` starts its ingesters as plain `python -m` grandchildren (not through the bootstrap); their own file logs are not scrubbed (the wrapper's relay of their output is).

## Git verdict cache and REDIS_URL (priority 4): fine
Temp repos: committed and staged files are tracked, untracked or `git rm --cached` are not; spaces, `ü`, and a file named `-x.json` work (the `--` matters: a mutant without it is killed); a path outside the repo, a non-repo and a missing or timing-out git all give False. 50 reads of one path make one git call; a second path gets its own; a failing git is cached as False too (INFO: a transient failure disables the check for the life of the process; a file tracked after the first read is noticed only after a restart; both pinned). The REDIS_URL test passes with REDIS_PASSWORD set in the environment and a real `.env` present.

## Suites (3 passes)
test_R23-2a_tester (97) + DEV-A's two R23-2a files + R23-1b userstore/vault/tester + R23-1c tester: 473 passed, 2 skipped, each pass.

## Mutants (scratch copy of 866c4be + my file; each killed by a named test)
Stamp back to (mtime, size); doc and stamp from two reads; no refresh in `encrypt`; `_save` not updating the stamp; `_mutate` without the reload; no git cache; no `--` before the path; bootstrap without `sys.argv`; bootstrap swallowing SystemExit; empty status file accepted; status line silent; a failed scrubber import blocking the job: all killed.

## Verdict
CHANGES at 866c4be: fix the one order-dependent test (call `create_app()` in it). Everything else is LOW or INFO and does not block; the user-key refresh (LOW) is a one-line fix worth making now since it is key custody.

---
# Round 3 (head 6e709e4): APPROVED at 6e709e4
Tester branch **tester/R23-2a3** (6e709e4 + more of my tests; the file tests/test_R23-2a_tester.py holds 208 tests). Subprocess jobs, temp folders, no real key store.
- **CHANGES 1 fixed:** my round-2 combined repro (`pytest tests/test_R23_1a_privacy.py tests/test_R23_2a_unified_scrubber.py`) passes; the whole related set passes in file order (749 passed, 2 skipped, each of 3 passes).
- **Patcher identity:** a second copy of the module (loaded by file path) installs a patcher the original accepts and takes over; `uninstall` removes either copy's patcher; a foreign patcher (no marker) makes `install` raise "already configured" and `uninstall` leaves it alone; the marker is on `_patch` only.
- **`_user_key` stamp:** my two KNOWN_GAPs are now real tests: after the purge handle deletes a key, the API handle's `encrypt_for` raises, `has_user_key` is False; a key created elsewhere is seen at once; with nothing changed there is no reload (20 encrypts, 0 reloads).
- **excepthooks:** 14 jobs compared with a plain `python script.py`: exit codes identical for `sys.exit(None, 0, 3, 255, -1, True, "", 3.5, "text")`, a raise, a chained exception, an uncaught exception in a thread, KeyboardInterrupt (the Windows Ctrl+C code 3221225786) and a syntax error; no secret reaches stderr in any of them (the plain runs do show it, so the test is not empty); a scrubbed traceback keeps its frames and exception type.
- **New shapes (35 must-scrub, 28 must-stay):** x-api-key / X-Api-Key / api-key / apikey, Cookie and Set-Cookie (whole value), passphrase, `%3D` for password/token/secret, `--password/--token/--db-password/--api-key/--apikey/--client-secret` with quoted values and `=`, `curl -u` / `--user` quoted or not, Authorization with Token / ApiKey / Digest / Negotiate / bare / quoted / dict form, PEM of PRIVATE / RSA / EC / ENCRYPTED, a JSON-escaped PEM (`\n`): all scrubbed by `scrub` and `scrub_exception`. Left alone: `--tokens-file`, `--token-count`, `--password-file`, `--secret-key-file`, `ls -u`, `psql -U`, cookie/authorization/api-key in ordinary prose, certificates and public keys, `curl -s`, `user:alice logged in`.
- **PEM and the cut points:** a private key at 12 offsets around 4,000 and 8,000 characters (before, on and after the cut) never leaks in either scrub; a key whose body runs through the start of the exception tail window (BEGIN out of view, 4 sizes) never leaks (the mutant without the tail rule is killed by my new test; the first version of my tests missed it).
- **Timing:** 11 hostile 100k inputs (`-----BEGIN ` x 9000, `authorization: ` x 7000, `cookie:` x 14000, `--password ` x 9000, `-u a:` x 20000, ...) through both scrubs: worst well under 0.25 s in total per input (limit I set: 250 ms for both calls).
## Still open (LOW or INFO, pinned)
- A PGP private key block (`-----BEGIN PGP PRIVATE KEY BLOCK-----`) and the signature in an AWS SigV4 `Authorization` header leak.
- A private key body longer than 8,000 characters (a 16k-bit RSA key, or a truncated dump with no END) is not matched.
- `sys.exit(<exception object or tuple>)`, direct `print(..., file=sys.stderr)`, `warnings.warn` and an exception in `__del__` still reach stderr unscrubbed (not a loguru sink, not a traceback).
- Over-redaction: `--token-file=/tmp/t`, `apikey_rotation_days=90`, `sort -u a:b`, `du -u x:y`, plus the counters from round 1.
## Mutants (scratch copy of 6e709e4 + my file; each killed by a named test)
Marker ignored; foreign patcher accepted; uninstall removing a foreign patcher; `_user_key` without refresh; no sys.excepthook; no threading hook; exit text unscrubbed; int exit codes changed; traceback unscrubbed; PEM rule off; PEM without the end-of-text alternative; PEM tail rule off; Cookie, Authorization, CLI flag, curl -u rules off; `passphrase` and `api-key` removed. (The `%3D` mutant in `_SECRET_KV` survives: `_NAMED_SECRET` covers it, a redundant rule.)
APPROVED at 6e709e4.
