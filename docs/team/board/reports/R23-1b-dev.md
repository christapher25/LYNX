# R23-1b dev report (DEV-A): the user store, consent, export, deletion and the purge job

Branch row23/user-store from main c6a5fce. STATUS: built and tested in the working tree; NOT YET COMMITTED (free RAM stayed under the 3.5 GB gate while the rehearsal runs). Head SHA to follow.

## What was built
- `api/privacy/userstore.py` (new): SQLAlchemy 2.x declarative models `app_user`, `consent_record`, `account_event`, `accounting_record`; `UserStore` (create_user, find_by_email, record_consent, withdraw_consent, export_user, request_deletion, delete_user, retained, stored_values, key_ids_in_use, rotate, purge); `create_tables`; `make_engine`; CLI `create-tables --url-from-config` and `purge --log-dir DIR`.
- `api/privacy/crypto.py`: a data key per user in the Vault. `create_user_key`, `delete_user_key`, `has_user_key`, `encrypt_for`, `decrypt_for`. Stored value format unchanged (`v1.<kid>.<nonce>.<ct>`, user values carry kid `u<uuid hex>`, aad = field + kid). The key-store document gains an OPTIONAL `users` map (user id -> key wrapped by the MASTER key), written only when non-empty. User keys are not in `_data_keys`, so key_ids, rotate, retire and verify are unaffected. A re-save of an unchanged store is now byte-identical (already-wrapped keys are kept, not re-wrapped).
- `api/privacy/register.py`: `unregistered_personal_columns(metadata)`, the SQLAlchemy twin of the pydantic check.
- `api/main.py`: an `Exception` handler returns `{"detail": "internal error"}` with `Cache-Control: no-store`; the detail goes to the log with `logger.opt(exception=exc)`, which the scrubber patch cleans.
- `config.py`: `ACCOUNTING_RETENTION_YEARS` (no default; unset or blank is None, never 0; junk raises and names the variable only; 1 to 50) and `LYNX_ENV` (default development), both lazy.
- `requirements/serve.txt` and `lockfile.txt`: `sqlalchemy==2.1.10` and `typing_extensions==4.16.0`. No other package, no Alembic, no second driver.
- `docs/security/PERSONAL_DATA.md`: a paragraph naming `accounting_record` and `ACCOUNTING_RETENTION_YEARS` (the register table row is untouched, because a test pins it against register.py).

## Design points confirmed by LEAD
1. Per-user key wrapped by the master key, optional `users` map. 2. `accounting_record` (user id, kind, value, retained_until, created_at; no email, blind index or device label); the payment reference is re-encrypted under the current version key and rotate() and key_ids_in_use() include it; retention unset leaves retained_until NULL and purge never deletes those rows but reports the count; after deletion export_user raises "not found".

## Choices to review
- `delete_user`: the database transaction commits first, then the user key is removed from the Vault. A failure before the commit keeps the user and the key (tested). A failure removing the key after the commit leaves a readable old dump; it raises instead of hiding it.
- Purge: accounts at 30 days or more after the request (the first request counts; asking again does not restart the clock); log files directly in the directory with `.log` in the name, older than 90 days (strictly), links skipped, never inside this repository's data/. The exact 90-day boundary is not tested because the brief does not fix it.
- export does not write an audit event (a test requires export to change nothing).
- SQLAlchemy 2.1 maps a plain `postgresql://` URL to psycopg 3. `make_engine` rewrites it to `postgresql+psycopg2` so the existing driver is used and no second driver is needed.
- The blind index keeps working for lookup (one index key). After a deletion no row remains, so the index is not in the database; an old dump plus the Vault could still confirm a guessed email (HMAC), but not read anything.
- The existing `tests/test_R23_1a_privacy.py::test_every_personal_field_is_registered` was not edited: the new check is `test_every_personal_field_is_registered_includes_the_user_store_models` and `test_every_personal_column_is_registered_and_a_stray_one_is_found` in test_R23-1b_userstore.py. The brief said "extend `test_no_raw_sql_string_formatting`"; it did not exist, so it is created in test_R23-1b_static.py (an AST scan of api/ plus hostile and safe samples).

## Dependency audit
- SQLAlchemy 2.1.10 is the newest non-pre-release on PyPI (`pip index versions` lists 2.1.10 first). Its only requirement is typing-extensions (no greenlet).
- `pip-audit` (run from a scratch venv, `--no-deps`, on `sqlalchemy==2.1.10` and `typing_extensions==4.16.0`): **No known vulnerabilities found.**
- Licences: SQLAlchemy 2.1.10 MIT; typing_extensions 4.16.0 PSF-2.0 (psycopg2-binary 2.9.12 LGPL with exceptions and cryptography 51.0.1 Apache-2.0 OR BSD-3-Clause were already in).
- SQLAlchemy was installed into the shared venv (it was not there) with `pip install sqlalchemy==2.1.10`.

## Tests (all on SQLite in memory, temp key stores, temp folders)
- tests/test_R23-1b_vault_userkeys.py (14), test_R23-1b_userstore.py (about 45), test_R23-1b_static.py (17), test_R23-1b_postgres.py (1, skipped without DATABASE_URL). Run so far: the first three plus the R23-1a suites, 265 passed. I did not run the Postgres test: DATABASE_URL is set in this shell's environment, and LEAD runs that test. It creates `r231b_test_<12 hex>` and drops only that schema with `DropSchema`. Its skip must be added to the CI allowance list (not done here: that file is outside my allowed paths; LEAD or the owner adds it).
- Not run: the full suite and tests/invariants (RAM hold). The pre-commit hook runs the invariant suite.

## Mutants (each restored; the named test fails)
| # | mutant | killed by |
|---|---|---|
| M1 | deletion leaves the user key in the Vault | crypto-shred test, retention-unset deletion test (3 fail) |
| M2 | export skips the device label | test_export_contains_every_registered_field |
| M3 | purge at 29 days | test_deleted_account_purged_within_30_days |
| M4 | retention default 0 | test_accounting_retention_unset_refuses, config test (2 fail) |
| M5 | 500 body carries str(exc) | test_500_body_is_generic |
| M6 | f-string query | test_no_raw_sql_string_formatting (3 fail) |
| M7 | email copied into accounting_record | test_delete_leaves_no_personal_row, accounting columns test (7 fail) |
| M8 | rotate skips accounting records | test_rotate_then_retire_the_old_key_with_an_accounting_record_present |
| M9 | empty users map written | byte-identical store test and two more |
| M10 | production purge runs with retention unset | test_accounting_retention_unset_refuses |
| M11 | NULL-retention row deleted | test_a_null_retention_row_is_never_deleted_and_is_counted |

## Process notes
- Tests were written first but could not be committed first: free RAM stayed under 3.5 GB (1.9 to 3.3 GB). When RAM allows I will commit the test files first, then the code, so the history shows the order.
- Nothing was run against a real database, key store or log. The databases' credentials were never read or printed.

## Round 1 changes (LEAD)
1. Skip allowance: `tests/invariants/ci_expected_skips.txt` has `tests/test_R23-1b_postgres.py::test_the_user_store_round_trips_on_postgres_in_a_temporary_schema | MAY-SKIP: needs LYNX_PG_INTEGRATION=1 and DATABASE_URL`. This replaces note 4 above.
2. The Postgres test is opt-in: it runs only with `LYNX_PG_INTEGRATION=1` AND `DATABASE_URL`. I did not run it; the DATABASE_URL in my shell is probably stale (passwords changed at 08:36) and `.env` is the only source.
3. Delete order: the database commit comes first, then the key removal. If removing the key fails, `delete_user` logs the user id only and raises `KeyShredFailed` (no cause chained, no driver text). `purge` also removes every key in the Vault's `users` map that has no `app_user` row and reports `orphan_keys`. Tests: failed removal (the log holds the id and nothing personal, the rows are gone, the key is left), purge shreds the orphan and leaves live keys, `Vault.user_ids()`. Mutant M12 (purge skips orphan keys) fails 1 test.
Known limit: orphan shredding could, in theory, remove the key of an account being created at that moment (create_user stores the key before the row). The purge is a manual or cron job, so I accepted this; say if it should be closed another way.
Totals now: 74 R23-1b tests pass (userstore, static, vault); 12 mutants killed.

## Head
row23/user-store head **50ec920** (tests first in f38ad09). Both commits passed the pre-commit invariant suite (889 passed). Targeted run after the commit: 100 passed, 1 skipped (the opt-in Postgres test). The STATUS line at the top (not committed) is superseded by this.

## Security round 2 (LEAD: 2 HIGH, 2 MEDIUM, 2 LOW, 1 INFO) - head cd23577 (tests first in 1f6d5f5)
1. HIGH 1 fixed. Every key-store change (create_user_key, delete_user_key, new_key_version, retire) takes an exclusive lock file next to the store (O_EXCL, 10 s timeout, a lock older than 60 s is a crashed process's and is broken), re-reads the file, applies ONE change to what is on disk, and saves atomically. `encrypt_for`, `decrypt_for` and `has_user_key` reload once on a missing user key; `user_ids()` always reads the file. Reads and the replace retry on Windows' transient PermissionError (found by the many-threads test). Tests: two handles each create a key and both survive; a handle that deletes one key keeps the other's new key; a stale handle's rotate/retire keeps another's user key and takes the next key id; reload on a missing key; 12 concurrent handles lose none; lock released, stale lock broken, live lock times out and is never removed.
2. HIGH 2 fixed. An orphan key is shredded only when `account_event` holds a `deleted` event for that id (written in the same transaction as the row delete).
3. MEDIUM 3 fixed. `hide_parameters=True` in make_engine; a unique violation's text has neither the blind index nor the ciphertext.
4. MEDIUM 4 fixed. The Postgres test builds its admin engine with `U.make_engine`. A static test pins that. Not run by me.
5. LOW 5 fixed. `KeyShredFailed` inside purge is caught and counted (`shred_failed`); the orphan step retries the key; the rest of the purge runs.
6. LOW 6 fixed. The log purge matches `\.log(\.\d+)?$` (x.log, x.log.1; not notes.logic.py, x.log.gz, x.logs).
7. INFO 7 fixed. The 500 handler's docstring says the detail is cleaned "once R23-2 installs the scrubber".
Mutants (each restored; all killed): R1 no reload under the lock (4 fail), R2 no lock (3), R3 no reload on a missing user key (1), R4 user_ids from memory (1), R5 the old "no row" orphan rule (2), R6 hide_parameters off (1), R7 failed shred aborts the purge (1), R8 any name containing .log (4).
Disclosed older-test change: `test_a_new_key_version_never_overwrites_an_existing_key` (R23-1a round 3) damaged the in-memory key counter; changes now start from the file, so the test damages `highest` on disk instead. Same intent, same assertion.
Pre-commit invariant suite passed on both commits (889 passed).

## Security round 2, MEDIUM 8 (long-running handle) - head bb0b680 (tests first in 47de04e)
- `Vault` keeps a stamp (mtime_ns, size) of the key-store file. `encrypt()` stats the file and reloads if it changed since this handle loaded or saved; `decrypt()` reloads once on an unknown key id before refusing. Other keys are untouched by the reload.
- Tests: A (handle opened before a rotation reads a k2 value; a really unknown id is still refused), B (it encrypts under the new active key), C (its value survives the admin's retire of k1), an unchanged store is not re-read in 50 encrypts, KEY_RECOVERY.md says retire runs with the API stopped.
- Mutants (restored, all killed): no reload in encrypt (2 fail), no reload on an unknown kid (1), reload on every encrypt (1).
- KEY_RECOVERY.md: one line under step 7. Invariant suite passed on both commits (889).
- Limit: a value written in the instant between the admin's DB check and its retire is still lost, hence the line "run retire with the API stopped".
