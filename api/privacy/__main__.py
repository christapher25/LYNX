"""python -m api.privacy <init|status|backup|restore|rotate|retire|verify> — master-key custody and rotation (docs/security/KEY_RECOVERY.md).
The backup passphrase comes from the environment variable LYNX_BACKUP_PASSPHRASE only (never an argument, so it is not left in shell history).
Output never contains a key or a value."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import config
from api.privacy import crypto, records

PASSPHRASE_ENV = "LYNX_BACKUP_PASSPHRASE"


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m api.privacy", description=__doc__)
    p.add_argument("--master-key-file", default=None, help="default config.MASTER_KEY_FILE; else the env var named by config.MASTER_KEY_ENV")
    p.add_argument("--key-store", default=None, help="default config.KEY_STORE_FILE")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("init", help="create a master key file and a key store with key k1 (a fresh store only)")
    sub.add_parser("status", help="open the key store with the live master key and list the key ids")
    s = sub.add_parser("backup", help="write the passphrase-encrypted master-key backup for offline storage")
    s.add_argument("--out", required=True)
    s.add_argument("--scrypt-n", type=int, default=crypto.SCRYPT_N)
    s = sub.add_parser("backup-store", help="copy the wrapped key store for offline storage (back it up after EVERY init or rotation)")
    s.add_argument("--out", required=True)
    s = sub.add_parser("restore-store", help="write a backed-up key store to a new file")
    s.add_argument("--backup", required=True)
    s.add_argument("--out", required=True)
    s = sub.add_parser("restore", help="read the backup into a fresh master key file")
    s.add_argument("--backup", required=True)
    s.add_argument("--out", required=True)
    s = sub.add_parser("rotate", help="add a new key version and re-encrypt every value to it; running it again changes nothing")
    s.add_argument("--records", required=True)
    s.add_argument("--new-key", action="store_true", help="first add a new key version (without it, values move to the current active key)")
    s = sub.add_parser("retire", help="drop a key version, only when no value uses it")
    s.add_argument("key_id")
    s.add_argument("--records", required=True)
    s = sub.add_parser("verify", help="read every value with the live key")
    s.add_argument("--records", required=True)
    return p


def main(argv=None) -> int:
    args = _parser().parse_args(argv)
    key_file = args.master_key_file or config.MASTER_KEY_FILE
    store = Path(args.key_store or config.KEY_STORE_FILE or "") if (args.key_store or config.KEY_STORE_FILE) else None
    try:
        if key_file and store is not None and Path(key_file).resolve().parent == store.resolve().parent:
            raise crypto.KeyCustodyError("the key store must not sit in the same folder as the master key file (one stolen folder would hold both)")
        if args.command in ("backup-store", "restore-store"):
            src = store if args.command == "backup-store" else Path(args.backup)
            if src is None or not Path(src).is_file():
                raise crypto.KeyCustodyError(f"{src} does not exist")
            out = Path(args.out)
            if crypto._inside_repo(out):
                raise crypto.KeyCustodyError(f"{out} is inside a git checkout; the key store copy must live outside git")
            data = Path(src).read_bytes()
            out.parent.mkdir(parents=True, exist_ok=True)
            with open(out, "xb") as fh:
                fh.write(data)
            print(f"key store {'backup written to' if args.command == 'backup-store' else 'restored to'} {out}")
            return 0
        if args.command == "restore":
            pw = os.environ.get(PASSPHRASE_ENV, "")
            key = crypto.restore_master_key(Path(args.backup).read_bytes(), pw)
            crypto.write_master_key_file(args.out, key)
            print(f"master key restored to {args.out}")
            return 0
        if store is None:
            raise crypto.KeyCustodyError("no key store path: use --key-store or config.KEY_STORE_FILE")
        if args.command == "init":
            if not key_file:
                raise crypto.KeyCustodyError("no master key file path: use --master-key-file or config.MASTER_KEY_FILE")
            key = crypto.generate_master_key()
            crypto.write_master_key_file(key_file, key)
            crypto.Vault.create(store, key)
            print(f"initialised: master key file {key_file}, key store {store}; now run backup")
            return 0
        vault = crypto.Vault.open(store, crypto.load_master_key(file=key_file, env=config.MASTER_KEY_ENV))
        if args.command == "status":
            print(f"key ids {vault.key_ids()}, active {vault.active_key_id}")
        elif args.command == "backup":
            pw = os.environ.get(PASSPHRASE_ENV, "")
            if args.scrypt_n < crypto.SCRYPT_N:
                raise crypto.KeyCustodyError(f"--scrypt-n {args.scrypt_n} is below the minimum {crypto.SCRYPT_N}")
            blob = crypto.backup_master_key(vault.master_key, pw, scrypt_n=args.scrypt_n)
            out = Path(args.out)
            out.parent.mkdir(parents=True, exist_ok=True)
            with open(out, "xb") as fh:
                fh.write(blob)
            print(f"encrypted backup written to {out}; store it off the laptop, apart from any database backup")
        elif args.command == "rotate":
            rec = records.EncryptedRecords(vault, args.records)
            if args.new_key:
                vault.new_key_version()
            n = rec.rotate()
            print(f"active key {vault.active_key_id}; {n} value(s) re-encrypted")
        elif args.command == "retire":
            rec = records.EncryptedRecords(vault, args.records)
            vault.retire(args.key_id, rec.stored_values())
            print(f"{args.key_id} retired")
        elif args.command == "verify":
            rec = records.EncryptedRecords(vault, args.records)
            for rid in rec.rows:
                rec.get(rid)
            print(f"{len(rec.rows)} record(s) read; every value decrypts")
        return 0
    except (crypto.KeyCustodyError, crypto.KeyInUse, crypto.DecryptionError, OSError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
