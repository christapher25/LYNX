# Master-key custody and recovery (DATA-9)

The master key wraps every data key; without it every personal value is unreadable. It lives in a file outside the repository (named by
`config.MASTER_KEY_FILE`) or in the environment variable named by `config.MASTER_KEY_ENV`. It is never in the database, the key store or git, and
`python -m api.privacy` never prints it. The wrapped data keys are in the key store (`config.KEY_STORE_FILE`); the values are in the database.

Keep three things apart: the database backup, the key store, and the **encrypted master-key backup**. The master-key backup goes off the laptop (a second
device or an offline medium kept elsewhere) and apart from any database backup, so no single loss or theft opens everything. The passphrase is kept
apart from the backup file. It is read only from the environment variable `LYNX_BACKUP_PASSPHRASE` (at least 12 characters), never from an argument.

## Steps

1. **Set up (once).** `python -m api.privacy init --master-key-file <path outside the repo> --key-store <path>` creates the master key file and the key
   store with key `k1`. It refuses a path inside the repository and never overwrites a file.
2. **Back up (right after step 1, and whenever the master key changes).** Set `LYNX_BACKUP_PASSPHRASE`, then
   `python -m api.privacy backup --out <file>`. The file is scrypt (N=2^17, r=8, p=1) plus AES-256-GCM, a fresh salt and nonce each time.
   Copy it off the laptop. Test that it opens (step 4) before trusting it.
3. **Check the live key.** `python -m api.privacy status` opens the key store with the live master key and lists the key ids.
4. **Recover after the laptop or the key is lost.** On a fresh machine with a fresh store: put the encrypted backup and the key store in place, set
   `LYNX_BACKUP_PASSPHRASE`, run `python -m api.privacy restore --backup <file> --out <new master key file>`, point `config.MASTER_KEY_FILE` at it, then
   `python -m api.privacy status`. A wrong passphrase or a damaged file is refused and nothing is written.
5. **Read every value.** `python -m api.privacy verify --records <records>` decrypts every value with the restored key. Recovery is complete only
   when this passes.
6. **Rotate (DATA-3).** `python -m api.privacy rotate --new-key --records <records>` adds a new key version and re-encrypts every value to it. Running
   `rotate` again changes nothing. Old values stay readable until rotated.
7. **Retire an old key.** `python -m api.privacy retire <key id> --records <records>` drops the old key, and only when no value uses it and it is not
   the active key.
   Run `retire` with the API stopped: a running API handle re-reads the key store when it changes, but a value it writes between the admin's check and the retire could still be lost.

## Drill (run before launch and after any change to this code)

Back up, rotate, remove the live key file, restore from the backup, read every value, retire the old key. `test_rotation_drill_restores_from_backup_and_reads_every_value`
runs exactly this with temporary keys. Run the same sequence once by hand with a copy of the real store before launch and record the date.

## What this cannot do

If both the live key and every copy of the backup (or its passphrase) are lost, the personal values cannot be recovered; users are asked to sign up
again. That is why step 2 and the drill matter.

## Where to keep the key file

`chmod 600` does nothing on Windows. Keep the master key file in a folder that only the owner's account can read (the default user profile folder is), and
never in OneDrive or any other synced folder: a synced copy leaves the laptop. The key store must sit in a different folder from the key file, and
neither may be inside the repository (the commands refuse such paths). The scrypt cost of a backup cannot be lowered from the command line, and a
restore refuses a backup whose cost is outside the accepted range.

## Back up the key store, too

The master key opens nothing without the key store (the wrapped data keys). A copy of the store made before a rotation cannot read values written
after it: it fails with "key kN is unknown or retired". So **back up the store after EVERY init and EVERY rotation**:

    python -m api.privacy backup-store --out <offline folder>/keystore.<date>.bak
    python -m api.privacy restore-store --backup <file> --out <new store path>

Both refuse a path inside any git checkout and never overwrite a file. The drill: back up the master key and the store, rotate, back up the store
again, delete the live master key and store, restore both from the newest backups, read every value, retire the old key
(`test_the_full_drill_with_a_store_backup_after_rotation`).

After `restore-store`, run `python -m api.privacy status`: it proves the restored copy opens with the live master key and lists the key ids. A copy
from before the last rotation lacks the newest key id; restore a newer backup before reading anything.
