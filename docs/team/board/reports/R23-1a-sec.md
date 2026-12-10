# R23-1a security review (LEAD)

Head SHA: ae36407 (tests first d5a90fc; base 615c11e)
Result: CLEAR with 2 LOW, to be fixed in a small round 2 before TESTER's review (TESTER is busy with R25-1 round 3 and R24-2 round 2), plus 3 INFO.

## Checked, fine
- **Library.** Only `cryptography` (51.0.1, pinned in 47f2391). No other crypto library, and requirements are untouched.
- **DATA-2 field encryption.**
  - AES-256-GCM, with a fresh `os.urandom(12)` nonce for every value.
  - The stored form is `v1.<kid>.<nonce>.<ct>`. The associated data is `lynx-field:<field>|<kid>`, so moving a value to another field or relabelling its key ID fails the tag.
  - Only registered fields can be encrypted or decrypted.
  - Failures raise `DecryptionError` without echoing the value.
  - Base64url has no '.', so the format splits unambiguously.
- **Envelope.**
  - Each key version and the blind-index key is a random 256-bit key, wrapped by the master key with AES-GCM, a random nonce, and `lynx-wrap:<name>` as associated data.
  - The key store holds only wrapped keys and is saved atomically (tmp + os.replace).
  - A wrong master key gives `KeyCustodyError`.
- **DATA-3 rotation.**
  - `new_key_version` never reuses a key ID (`highest`).
  - `rotate` re-encrypts only values not under the active key: a second run gives 0. A failure mid-way saves nothing.
  - `retire` refuses the active key, or any key that a supplied value still uses.
- **DATA-4 blind index.** HMAC-SHA256 with a separate index key that never rotates with the data keys. The email is trimmed and lowercased. Lookup is by index only, with nothing decrypted.
- **DATA-9 custody.**
  - The master key comes from a file path or an env var named in config.py. A path inside the repo is refused for read and write, and the file is never overwritten.
  - The backup is scrypt (2^17, 8, 1) then AES-256-GCM, with a fixed associated-data label. The passphrase is at least 12 characters and comes from an env var only, never argv.
  - The backup file is opened with "xb".
- **DATA-6 scrubber.**
  - One loguru patcher, so it applies to every sink, existing or later.
  - It scrubs the message, formats and scrubs exception text into the message (exception set to None), and scrubs the extra dict, including nested dicts and lists via repr.
  - It covers emails, bearer tokens, 64-hex, Luhn card runs, phones, payment references, and the registered fields as key=value or JSON.
- **DATA-5.** Token hashes are unchanged, and a test checks that no password field exists.
- **config.py** adds only `MASTER_KEY_FILE`, `MASTER_KEY_ENV` and `KEY_STORE_FILE`, all pointers and none with a default. No key is in the repo; tests use tmp_path keys.

## LOW-1: restore trusts the scrypt cost from the backup file, and the CLI can make a weak backup
- `restore_master_key` derives with the `n`, `r` and `p` read from the blob. A damaged or hostile file with a huge n exhausts memory; one with n=2 is accepted.
- The CLI's `backup --scrypt-n` lets a real backup be made below the OWASP minimum.

Fix:
- In the CLI, refuse `--scrypt-n` below `SCRYPT_N`. Keep the function argument for tests only.
- On restore, require `SCRYPT_N <= n <= 2**20`, `r == 8` and `1 <= p <= 4`. Otherwise raise KeyCustodyError, before any derivation.

Tests: a backup made with n=2**10 from the CLI is refused; a blob with n=2**30 is refused fast; a blob with r=1 is refused.

## LOW-2: the key store and the record file may sit inside the repository
`Vault.create/open` and `EncryptedRecords` accept a path inside the repo. Wrapped keys plus a later master-key leak means everything is readable. The data path for real records will be the database (R23-1b), but this store exists now.

Fix: refuse a key store path inside the repo (same `_inside_repo` check), and refuse a key store in the same directory as the master-key file. The records path is test and CLI only: refuse inside the repo too.

Tests: one each.

## INFO
1. On Windows `os.chmod(0o600)` does nothing. KEY_RECOVERY.md should say to keep the key file in a folder only the owner's account can read (the default user profile is), and never in a synced folder (OneDrive).
2. `retire` is only as safe as the value list it is given. R23-1b must pass the database's complete set (one query over every encrypted column), never a page. Write this into R23-1b's brief.
3. The phone pattern also redacts any 10-digit number (epoch seconds, some IDs). Over-redaction in logs is the safe direction. Accepted.

## Round 2 (190d49e): CLEAR
- LOW-1 fixed: `restore_master_key` parses n, r and p and refuses anything outside `SCRYPT_N <= n <= 2**20`, `r == 8`, `1 <= p <= 4` BEFORE deriving. The CLI `backup` refuses `--scrypt-n` below SCRYPT_N.
- LOW-2 fixed: `Vault.create/open` and `EncryptedRecords` refuse paths inside the repo. The CLI refuses a key store in the same folder as the master-key file, for every command.
- INFO-1 done: KEY_RECOVERY.md covers the Windows chmod no-op, an owner-only folder, and no synced folders.
- INFO-2 stays for the R23-1b brief: retire needs the database's complete value set.

## TESTER round-2 findings (190d49e): accepted as CHANGES, round 3
LEAD's review missed both MEDIUMs:
- **The key store has no backup.** The wrapped data keys exist only there, so losing it loses every value, even with the master key and its backup.
- **Encoded emails pass the scrubber** (`%40`, `&#64;`, Unicode).

Round 3 adds:
- `backup-store` and `restore-store`, with a drill covering both and a stale-copy test;
- encoded and Unicode email scrubbing;
- all LOWs: unquoted values with spaces; any extra type; non-finite cost; restore limited to n in [2^17, 2^18] and p == 1; `active` validated and no key overwrite; "inside any git checkout";
- the cheap INFOs: NFC for the passphrase and the email; JWT, Basic auth and password= scrubbing; install() refuses an existing patcher.

## Round 3 (e74dbe4): CLEAR (2 INFO)
- **MEDIUM-1:** `backup-store` and `restore-store` copy the wrapped store with "xb" and refuse a target inside any git checkout. KEY_RECOVERY.md requires a store backup after every init and rotation. The drill covers both files, and a stale store fails with a DecryptionError naming k2.
- **MEDIUM-2:** the scrubber handles `%40`, `&#64;`, `&#x40;`, `&commat;`, Unicode local parts and IDN domains, and quoted local parts. LEAD probed a scratch checkout at e74dbe4 with 10 sample lines: every personal item was redacted, and prices, dates and symbols were kept (a 10-digit epoch is over-redacted, as already accepted).
- **LOWs:**
  - `_whole()` rejects non-finite, fractional, bool or str cost values, with OverflowError caught. Restore requires n in [2^17, 2^18], r == 8 and p == 1, before deriving.
  - `active` must be among the keys, and `new_key_version` refuses an existing id.
  - "Inside any git checkout" means any parent holding `.git`.
  - A registered value is redacted to `,`, `;`, `}`, `&` or end of line.
  - Any extra type is scrubbed via repr.
- **INFOs done:** NFC on the passphrase (backup and restore) and on the email; JWT, Basic auth and password/passwd/secret scrubbing; install() refuses a foreign patcher.
- **INFO-A:** install() and uninstall() read `logger._core.patcher`, a private loguru attribute. A loguru upgrade could break the foreign-patcher check silently. Pin a test that fails if the attribute disappears (the existing tests likely do; TESTER to confirm).
- **INFO-B:** `restore-store` copies bytes without proving they are a key store. Running `status` against it afterwards is the check, and KEY_RECOVERY.md should say so (one line).

## Round 3 part 2 (6277362): CLEAR
- tester/R23-1a (5967409) is merged in, with no rebase. DEV-A adjusted 13 pinned KNOWN_GAP/INFO tests to the agreed fixes and lists them in its report; TESTER is to confirm each.
- `decrypt` accepts only the canonical unpadded base64 of the nonce and ciphertext. A changed spare trailing bit decoded to the same bytes, which made TESTER's every-byte test flaky (about 1 in 4). The check raises inside the try, giving DecryptionError.
- install() raises when loguru lacks `_core.patcher` (INFO-A closed). KEY_RECOVERY.md: run `status` after `restore-store` (INFO-B closed).

## TESTER round-3 finding (6277362): MEDIUM accepted, round 4
The scrubber regexes are quadratic in the text length (100k digits took 66 s; `%40` x 8000 took 6.3 s). The patcher runs on every log record, so attacker-sized text stalls logging: a denial of service. LEAD missed it.
Round 4: scrub at most 8000 characters per message, exception text and extra value; drop the rest as "[TRUNCATED n chars]" (never logged unscrubbed); bound the quantifiers. TESTER's 4 strict xfails (0.5 s budget) become the pass condition.

## Round 4 (0279ce2): CLEAR with 1 LOW (fixed before TESTER)
- An 8000-char cap per message, exception and extra value; the rest is dropped as "[TRUNCATED n chars]", and the cut backs up to a separator. Quantifiers are bounded.
- LEAD timing probe at 0279ce2: 100k digits 8.2 ms; "a"x100k+"@" 7.8 ms; "%40"x33k 13.6 ms; 1M word chars 7.5 ms; "a.-"x33k+email 6.9 ms (each about 8023 chars out). An email straddling the cut was dropped, with no leak.
- LOW: "Bearer " + 200k chars output about 3,900 chars of the same token unredacted (the token quantifier is {1,4096} inside the 8000 cap). Fix: bound the token, JWT and Basic runs at SCRUB_MAX.

## Round 4 LOW fix (ea18f9b): CLEAR
The JWT, Basic and Bearer run bounds equal SCRUB_MAX. LEAD re-probe: "Bearer " + 200k gives 41 chars out ("Bearer [REDACTED][TRUNCATED 192007 chars]"), 0.4 ms; 100k digits 7.6 ms; %40 x 33k 12.7 ms. DEV-A also fixed a flaky round-1 log test (a timestamp containing 4111).

## TESTER round 4: APPROVED (d5bb5cf), 3 LOW, MERGED 887a637
LOW 1: a local part over 64 chars keeps its head. LOW 2: a fragment of an address survives at the cut when no separator is found. LOW 3: the tail of a long traceback (the real error line) is lost. Merged because nothing installs the scrubber yet. R23-1c fixes all three and must merge before R23-2 installs it.
