# R23-1b security review (LEAD)

Head SHA: 50ec920 (row23/user-store; tests first in f38ad09)
Result: **CHANGES** (2 HIGH, 2 MEDIUM, 2 LOW, 1 INFO).

What is good: the design as confirmed, the pins (sqlalchemy 2.1.10 MIT; typing_extensions 4.16.0 PSF-2.0, already in the lockfile; pip-audit clean), canonical-UUID user kids bound into the wrap AAD, a byte-identical re-save of old stores, `make_engine` withholding the URL, a config value with no default that names only the variable, and the MAY-SKIP entry.

## Method
- Scratch clone at 50ec920. Probe `scratchpad/r231b_probe.py` runs on temp files and SQLite only.
- The opt-in Postgres test was run by LEAD with `LYNX_PG_INTEGRATION=1` and the URL read from `.env`, never printed.

## HIGH 1: two Vault handles lose each other's user keys (silent crypto-shred of live users)
- **The flaw:** `Vault` loads the key store once at `open()`, and every `_save()` writes its whole in-memory document. The API process and the purge process each hold a handle.
- **Probe:** handle A creates user A's key, then a handle opened earlier saves. User A's key is gone from disk (`False`). That user's data can never be read again, with no error.
- **Fix:**
  - Every mutation (`create_user_key`, `delete_user_key`, `new_key_version`, `retire`) runs under an exclusive lock file next to the store (an O_EXCL lock file with a timeout, or msvcrt/fcntl).
  - Inside the lock, re-read the document from disk, apply only this one change, and save atomically.
  - `encrypt_for` and `decrypt_for` reload once when the user key is missing in memory.
- **Tests:** two handles each create a key and both keys survive; a handle that deletes one key keeps the other handle's new key. Mutant: no reload under the lock.

## HIGH 2: purge shreds the key of a user whose creation is still in flight
- **The flaw:** `create_user` creates the Vault key BEFORE its INSERT commits. `purge` treats every key without an `app_user` row as an orphan.
- **Probe:** a key created and not yet committed is shredded by a concurrent purge (`False`). The account then commits with values nobody can read.
- **Fix:** shred an orphan key only when `account_event` holds a `deleted` event for that id. That proves the deletion committed, and `delete_user` writes the event in the same transaction as the row delete. A key left by a failed create whose own cleanup also failed stays. It encrypts nothing, so it is harmless.
- **Tests:** an in-flight key survives purge; a key whose `deleted` event exists is shredded. Mutant: the current rule ("no row").

## MEDIUM 3: SQLAlchemy error text carries bound parameters (blind index, ciphertexts)
- **Probe:** a unique violation's `str(exc)` contains the email blind index (`True`). The new 500 handler logs the exception, so a linkable identifier for a person would reach the log.
- **Fix:** `create_engine(parsed, hide_parameters=True)` in `make_engine`.
- **Test:** a unique violation's text lacks the blind index and the ciphertext. Mutant: `hide_parameters` off.

## MEDIUM 4: the Postgres integration test cannot run
- **Result:** with the opt-in set, it fails at once with `ModuleNotFoundError: No module named 'psycopg'`.
- **Cause:** the test builds `admin = create_engine(os.environ["DATABASE_URL"])` itself, so it misses the psycopg2 rewrite in `make_engine`. It failed before connecting; no `r231b%` schema was left behind (checked).
- **Fix:** build the admin engine with `U.make_engine(os.environ["DATABASE_URL"])` (it also gets `hide_parameters`). LEAD re-runs it.

## LOW 5: one failed key shred aborts the whole purge
`KeyShredFailed` from `delete_user` inside `purge` propagates, so the remaining accounts and the log purge do not run. Fix: catch it, count it in the result (`shred_failed`), and continue; the orphan step then retries it. Test it.

## LOW 6: the log purge deletes any old file with ".log" anywhere in its name
- **Probe:** `notes.logic.py` was deleted.
- **Fix:** match the name with `\.log(\.\d+)?$`, so `x.log` and rotated `x.log.1` are deleted and nothing else.
- **Test:** `notes.logic.py` and `catalog.json` survive.

## INFO 7: the 500 handler relies on a scrubber that is not installed yet
The handler's docstring says the scrubber patch cleans the logged exception, but the scrubber is installed for every sink only in R23-2. Carry it to R23-2: the scrubber must be installed before any route handles personal data. Reword the docstring to "once R23-2 installs the scrubber". No other change needed now.

## Order
DEV-A finishes R24-5 first (small; it unblocks the trial-run rerun), then R23-1b round 2 on the same branch. Then LEAD re-checks and runs the Postgres test, and TESTER reviews.

## Security round 2, head cd23577: CHANGES (1 MEDIUM). All 7 round-1 findings are fixed.
- Round-1 probe re-run at cd23577:
  - two handles keep each other's user keys (True);
  - an in-flight create's key survives purge (True);
  - the log purge leaves `notes.logic.py` and `catalog.json`.
  - (My probe's own engine bypasses `make_engine`, so its parameter line is not a test of the fix; DEV-A's mutant test covers hide_parameters.)
- **The Postgres integration test now PASSES against the local server**, with LYNX_PG_INTEGRATION=1 and the URL from .env, never printed: 1 passed in 3.2 s. Afterwards no `r231b%` schema is left, and there are no user-store tables in `public`.
- Lock: O_EXCL lock file, re-read under the lock, one change, atomic replace; stale break after 60 s. Sound. DEV-A's residual is accepted: two waiters breaking the same stale lock at once could delete a fresh lock (needs a crash plus two concurrent waiters).

### MEDIUM 8: a long-running handle keeps using the version keys it loaded
- Probe `scratchpad/r231b_probe2.py`: an API handle opened before a rotation;
  - (A) cannot read a value under the new key k2 ("unknown or retired"), so `retained()` in the API fails after a rotation until a restart;
  - (B) still encrypts new payment references under k1;
  - (C) after `retire k1` (whose DB check saw only k2 values), the value the stale handle wrote under k1 is unreadable for good. That is an accounting record lost.
- **Fix:**
  - `encrypt()` checks whether the key store file changed since this handle loaded it (stat: mtime_ns and size) and reloads if so, so it always encrypts under the active key on disk;
  - `decrypt()` with an unknown kid reloads once, as `_user_key` already does;
  - `docs/security/KEY_RECOVERY.md` (allowed for this one line) says `retire` runs with the API stopped. This closes the remaining milliseconds between retire's check and an in-flight encrypt.
- **Tests:** probe A, B and C as tests; all three pass after the fix. Mutants: no reload in encrypt; no reload on an unknown kid.

## Security round 3, head bb0b680: CLEAR
- MEDIUM 8 is fixed. `scratchpad/r231b_probe2.py` at bb0b680:
  - (A) a stale handle reads the k2 value: True;
  - (B) it encrypts under k2: True;
  - (C) its value survives the retire of k1: True.
- The round-1 probe still holds: no lost update, the in-flight key survives, the log purge matches names exactly. The R23-1b tests at bb0b680 give 102 passed.
- `encrypt` does one stat per call and reloads only on a changed stamp; there is a test that 50 encrypts on an unchanged store do not reload. `decrypt` reloads once on an unknown kid, then refuses. The stamp is taken before the read, so a change that lands in between is caught at the next check.
- KEY_RECOVERY.md step 7 says `retire` runs with the API stopped. The residual (a value written between the admin's DB check and the retire) is accepted under that rule.
- INFO: a stored value with an unknown kid costs one file read per decrypt. Stored values come only from our own DB, so this is not an attack surface.
- The Postgres integration test was not re-run (Docker Desktop closed by the owner). Round 3 touches only the Vault, not the DB path; the round-2 PASS at cd23577 stands.
