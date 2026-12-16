# R23-1a (SEC-DATA part 1) - DEV-A report
Branch row23/data-crypto, tests first d5a90fc (tests/test_R23_1a_privacy.py, 26 tests), code ae36407 (on main 615c11e). Nothing pushed. The hook suite (887 passed) ran on the code commit.

## What is built
- `api/privacy/register.py` (DATA-1): the register of the three launch personal fields (email, payment_reference, device_label), each with purpose, retention and who may read it; `PERSONAL_FIELDS`.
- `api/privacy/crypto.py` (DATA-2, 3, 4, 9): AES-256-GCM per value, a fresh random 96-bit nonce, associated data `lynx-field:<field>|<key id>` (so a value cannot be moved to another field or key id); per-version data keys wrapped by a master key; a separate blind-index key (HMAC-SHA256 of the normalised email) that never rotates with the data keys; master key from LYNX_MASTER_KEY or a key file (config: MASTER_KEY_FILE, MASTER_KEY_ENV, KEY_STORE_FILE), an scrypt + AES-GCM encrypted backup, restore, and a rotation drill.
- `api/privacy/records.py`: a small record store used by the tests and the CLI; `rotate()` re-encrypts every value not under the active key and returns the count (0 on a second run); retire refuses while any value still uses the key.
- `api/privacy/scrubber.py` (DATA-6): a loguru patcher that redacts emails, phones, bearer tokens, 64-hex token hashes, card numbers (Luhn), payment ids (pay_/order_/rzp_/txn_/cust_...), registered field names in extra, and exception text; installed for every sink, before or after.
- `api/privacy/__main__.py`: init, backup, restore, rotate, drill.
- docs/security/PERSONAL_DATA.md and KEY_RECOVERY.md.
- config.py: only the three key-path settings. requirements untouched (cryptography is already pinned).

## Mutants (restored with git checkout after each; all killed)
| Mutant | Killed by |
|---|---|
| fixed all-zero nonce | test_nonce_never_repeats, test_tampered_ciphertext_is_refused |
| no associated data | 4 tests, including the field/key-id binding test |
| scrubber skips the extra dict | test_log_scrubber_redacts_personal_data |
| scrubber skips exception text | test_log_scrubber_redacts_personal_data |
| blind index keyed by the data key | test_blind_index_key_differs_from_data_key, test_lookup_by_email_uses_blind_index |
| rotation skips the last row | 3 tests (rotation, drill, CLI cycle) |
After restoring: 26 passed.

## Disclosed
- The first test run failed on a missing .gitignore (R23-0a was unmerged then); it is on main now and the `*.key` test passes.
- The scrubber first missed `pay_Q123abc` in free text; I added the payment-id pattern before committing.
- Branch switches with uncommitted work: I parked the code in the scratchpad and restored it, byte for byte, before the commit.
- The master-key backup passphrase is never stored; losing both the key file and the passphrase makes the data unrecoverable by design (KEY_RECOVERY.md).
- Not done here (R23-2..6): wiring the vault into the API's real tables, retention jobs, deletion requests.

## Round 2 (LEAD's security review) - head 190d49e on row23/data-crypto (tests first 13e3e45)
- LOW-1: `restore_master_key` requires SCRYPT_N <= n <= 2**20, r == 8, 1 <= p <= 4 before any derivation (KeyCustodyError otherwise; a bad file is refused in well under a second). The CLI `backup` refuses `--scrypt-n` below SCRYPT_N; the function argument stays for tests.
- LOW-2: `Vault.create` and `Vault.open` refuse a key store inside the repo; `EncryptedRecords` refuses a records path inside the repo; the CLI refuses a key store in the same folder as the master key file (all commands).
- INFO-1: KEY_RECOVERY.md says chmod 600 does nothing on Windows, to keep the key file in an owner-only folder and never in OneDrive or a synced folder, and lists the new refusals.
- Mutants, all killed (one each): CLI allows a low cost (1 test); restore range unchecked (several); store in repo allowed (1); same folder allowed (2); records in repo allowed (1). Restored: 43 passed across the two R23-1a test files.
- Disclosed: existing tests adjusted: the CLI cycle test now uses separate folders and the default scrypt cost; the two restore tests back up at the real cost (restore now refuses cheap backups). 
- Stray files: the failing tests-first run and two mutant runs wrote into the repo through the paths the new tests probe, leaving untracked `tests/_round2_never_written/` and `tests/_round2_never_written_297da232/`. I cannot delete them (Remove-Item is denied for me); please delete both untracked folders. The test uses a unique folder name per run, and with the code in place nothing is written there.

## Round 3 (TESTER's findings, LEAD's list) - head see the message; tests first 70ee5c4, code fe5214a, tighter tests after
- MEDIUM-1: `backup-store --out` and `restore-store --backup --out` ("xb", refuse a path inside any git checkout); KEY_RECOVERY.md says to back up the store after EVERY init and rotation and describes the extended drill; tests: a stale store copy fails with DecryptionError naming the unknown key (k2), and the full drill (back up master + store, rotate, back up store, delete both, restore both, verify, retire).
- MEDIUM-2: scrubber also redacts %40 (any case), &#64; / &#x40; / &commat;, Unicode local parts and IDN domains (\w), quoted local parts.
- LOWs: unquoted registered values are redacted up to `,` `;` `}` `&` or end of line; extra values of any type go through repr; a non-finite, non-whole or huge n/r/p gives KeyCustodyError; restore accepts n in [2**17, 2**18] and p == 1 only (checked before deriving); Vault refuses an `active` key not in its store; new_key_version never overwrites an existing id; `_inside_repo` means any parent with a `.git` file or folder.
- INFOs done: NFC for the passphrase (backup and restore) and for the email before the blind index; bare JWTs, `Basic ...`, `password=`/`passwd=`/`secret=` scrubbed; `install()` refuses a foreign patcher (new `uninstall()` for tests; the log fixture uses it).
- Later items (recorded, not done): POSIX key-file mode check; non-Indian phone number formats.
- Mutants (13), all killed after tightening: store backup overwrites; store copy allowed in a checkout; `_inside_repo` only the repo root; p range widened (killed only after adding the timed test); active key unchecked; key overwrite allowed; no NFC for email; no %40 form; field value to the first space (killed only after checking every word); repr scrub only for containers; install replaces a foreign patcher; no JWT rule. One mutant (OverflowError not caught) is equivalent: `_whole` already refuses inf/nan before any int() conversion; the except clause is defensive.
- Disclosed: two slips in my new tests (a missing mkdir, an over-clever assert) and two weak tests found by the mutants, fixed in later commits; the log fixture in the older test file now calls scrubber.uninstall(); tester/R23-1a is not committed yet, so it was not merged.

## Round 3, second part (after LEAD's security review) - head 6277362
- Merged tester/R23-1a (5967409) into row23/data-crypto (no rebase). Pinned tests that conflicted with agreed round-3 changes were adjusted (each was a KNOWN_GAP or INFO pin of the old behaviour; now asserting the fix):
  1. active key naming no key: now KeyCustodyError on open.
  2. lowered `highest`: new_key_version refuses (KeyCustodyError); the existing value still decrypts.
  3. key store in another checkout of the repository: now inside a checkout (any parent with .git).
  4. restore range test: new table (n in [2^17, 2^18], p == 1; 2^20/p=4, 2^19 and p=2/4 refused before deriving).
  5. 1 GiB / p=4 cost: refused before any derivation (the fake Scrypt sees no call).
  6. infinite cost (1e400): KeyCustodyError instead of OverflowError.
  7. NFD passphrase: restores (NFC both sides).
  8. blind index: NFC/NFD forms now match (full-width letters still differ, as pinned).
  9. email shapes the scrubber missed (%40, Unicode, quoted, &#64;): now redacted.
  10. unquoted device label with spaces: redacted to the end of the value.
  11. JWT, Basic, password=: now redacted (the `token=` and non-Indian phone pins stay as open items).
  12. objects, sets and exceptions in extra: now scrubbed.
  13. the log fixture reset the patcher to a lambda; it now sets none (install() refuses a foreign patcher).
- LEAD's INFOs: KEY_RECOVERY.md says to run `status` after `restore-store`; install() raises if loguru has no `_core.patcher` attribute (tests: the attribute exists; a fake logger without it makes install fail loudly).
- New finding fixed: the tester's every-byte test failed rarely (about 1 run in 4 here): changing only the spare trailing bits of an unpadded base64 character decodes to the same bytes, so a "changed" value decrypted. decrypt now accepts only the canonical encoding (test + mutant).
- Mutants: canonical check off (killed); loguru guard off (killed). 184 tests pass across the four R23-1a files, 3 runs in a row.
- Still open: `token=` pairs and non-Indian phone formats (pinned as known gaps); POSIX key-file mode.

## Round 4 (TESTER MEDIUM: quadratic scrubber) - head 0279ce2
- Merged tester/R23-1a d73446e (fast-forward).
- `scrub()` scrubs at most SCRUB_MAX = 8000 characters of each message, each exception text and each extra value (non-str extras through their repr). The rest is DROPPED and replaced by "[TRUNCATED n chars]". The cut backs up to the last separator within 300 characters so a secret straddling position 8000 leaves no half secret.
- Bounded quantifiers: email local part {1,64} (quoted too), domain {1,253}; JWT segments {..,4096}; Basic {6,4096}; Bearer {1,4096}. Card and phone were already bounded. `password=`/registered-field values stay unbounded on purpose (one pass, anchored on the key; bounding would leave a tail).
- TESTER's four strict xfails (0.5 s budget) pass with the markers removed (renamed `test_scrubbing_a_long_message_takes_a_bounded_time`).
- New tests: secret after the cap never appears; no half secret at the cut; short text untouched; marker count; exception text and extras capped; each pattern under 0.5 s on 100,000 characters.
- Mutants, all killed: no cap (3); unbounded email local part (2); rest appended instead of dropped (4); no cut-back (1).
- Residual (INFO): a local part longer than 64 characters (not a valid address) or a Bearer/JWT token longer than 4096 has its head unscrubbed within one match window; a token that long is not a real one. 200 tests pass over the four R23-1a files.

## Round 4 LOW (LEAD)
- JWT, Basic and Bearer run bounds are SCRUB_MAX (any token inside the cap is redacted whole); test with 5500-character tokens for all three; mutant (bound back to 4096) killed (3 tests). Also fixed a flake in my own round-1 log test: a timestamp can contain "4111", so that check now matches whole numbers only (203 tests pass twice in a row).
