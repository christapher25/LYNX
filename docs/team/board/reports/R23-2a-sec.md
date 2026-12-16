# R23-2a security review (LEAD)

Head SHA: 460626e (row23/scrubber-on; tests first in 8c8ea07)
Result: **CHANGES** (1 MEDIUM, 2 LOW, 2 test items). The scrubber itself is CLEAR.

## Checklist (scratchpad r232a_probe.py)
- Timing, 20 hostile shapes of 100k characters (incl. an open quote, "://" runs, NUL): scrub worst 3.7 ms, scrub_exception worst 9.4 ms; limit 50 ms.
- Straddle at the 4000 / 8000 / 100000 cuts, 8 secret shapes (env, URL, email, Bearer, client_secret=, redis://:pw@, a quoted multi-word password, a glued scheme): **0 leaks in 2,094 lines**.
- Fail-closed: every pattern replaced by a raising object gives "[line withheld: scrub failed]" from both scrub and scrub_exception.
- Ordinary line readable; "see:bob@example.com" is redacted as one email.

## Findings
- MEDIUM: `config._git_tracks` spawns `git ls-files` (10 s timeout) on every authenticated request, because api/main.py reads config.API_TOKEN_HASHES_PATH per request. Cache it per resolved path, or check once at create_app.
- LOW: run_job's state "command" records the pre-bootstrap argv. Record the real one.
- LOW: when the scrubber install fails, the job runs (accepted, data freshness) but only stderr says so. Put it in the job state for `status`.
- Test: tests/test_R23_0a_tester.py [REDIS_URL] fails on MAIN since the owner's .env got REDIS_PASSWORD (env-dependent test, not in invariants or CI). Make it hermetic.
- Test: test_rotate_then_retire_with_a_retained_payment_reference is flaky. Find the cause, since it may be a key-store race.

## Good
- The bootstrap uses runpy with alter_sys and run_name __main__; the exit code comes from the job's own SystemExit. No job uses process pools (grep), so Windows spawn is not affected.
- The patcher install is idempotent; create_app installs it.
- run_data_refresh_daily.scrub delegates, with the standalone fallback kept.

## Security round 2, head 866c4be: CLEAR
- MEDIUM fixed: the git verdict is cached per (root, path) for the process, including a failing git. 100 reads give one call.
- LOWs fixed: the job state records the bootstrap argv, plus job_command and bootstrap: true. The scrubber status goes to the state and `status` ("NOT installed: ...").
- The REDIS_URL test is hermetic (load_dotenv patched).
- **A real race found by DEV-A from the flaky test, and fixed.** The Vault stamp was (mtime_ns, size). On Windows, about 15 ms mtime ticks plus a size-preserving rotate and retire (k1 and k2 have the same length) let a stale handle keep k1 active and go on encrypting under a retired key, giving undecryptable data. The stamp is now (size, blake2b-128 of the content). Document and stamp come from one read; _save stamps its own payload (ASCII JSON, no newline translation). A deterministic test pins the mtime with os.utime. Cost: one small read per encrypt/decrypt. A read refused during a replace gives a None stamp, then a reload with retries. Correct.
- My original round-3 review of R23-1b (stat stamp) missed the mtime-granularity case. Recorded.

## TESTER CHANGES at 866c4be; round 3 asked (LEAD)
- MUST: an order-dependent patcher-install test (call create_app() in the test).
- LOW fix now:
  - _user_key refreshes on a changed stamp (otherwise an API handle encrypts for a user the purge already shredded);
  - the bootstrap sets sys.excepthook through scrub_exception (an uncaught traceback and sys.exit("text") bypass loguru).
- Scrubber shapes added: x-api-key/api-key, Cookie/Set-Cookie, passphrase=, URL-encoded password%3D/token%3D, --password/--token flags, curl -u, Authorization with any scheme, PEM blocks. Re-run the checklist.
- Pinned residuals: -pX, an escaped quote inside a quoted password; token_count over-redaction accepted.
- INFO: the full-file stamp read costs about 3 ms at 10k users, 28 ms at 100k. Revisit at R27 (production).

## Security round 3, head 6e709e4: CLEAR
Checklist (scratchpad r232a_probe3.py) on the 8 new shape groups:
- Timing, 17 hostile 100k shapes (x-api-key runs, Cookie runs, an open PEM, many BEGINs, %3D, --password and curl -u runs, Digest, an open quote, NUL, mixed): scrub worst 10.1 ms, scrub_exception worst 23.1 ms.
- Straddle at the 4000 / 8000 / 100000 cuts for x-api-key, Cookie, passphrase, password%3D, --password, curl -u, Digest, PEM, env and email: **0 leaks in 2,850 lines**. Every uncut sample is redacted.
  - My first run reported 62 "leaks". All were MY probe artifact again: odd-offset padding glued the keyword to a word ("wCookie:"), the same mistake as in R23-1c. The probe was fixed (padding ends in whitespace) and re-run. Lesson repeated: the padding rule goes into the probe template.
- Fail-closed in both paths; ordinary lines (incl. "api-key rotation scheduled", "cookie policy ok") untouched.
- Also reviewed: _user_key refreshes the stamp; excepthook and threading.excepthook through scrub_exception (installed case only); patcher identity by marker, foreign patchers refused; order-dependent tests fixed.

## TESTER APPROVED 6e709e4 (tester/R23-2a3 b05c73c); merged 2b6e73b (LEAD)
Residuals accepted and pinned, carried to R27 (production) or a later scrubber row:
- PGP private-key blocks; the AWS SigV4 signature; PEM bodies over 8,000 characters;
- sys.exit(<exception or tuple>), direct print to stderr, warnings.warn and __del__ exceptions bypass the scrub;
- over-redaction (--token-file=, apikey_rotation_days=90, sort -u a:b);
- the -pX flag, escaped quotes inside a quoted password, scheme-less //u:pw@h.
The first job run after the merge is watched for the bootstrap (status shows the scrubber "installed").
