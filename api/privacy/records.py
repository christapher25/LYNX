"""A minimal encrypted record store (a dict of rows, optionally kept in a JSON file) so the crypto, the blind index and the rotation command can
be exercised without a database. R23-1b replaces the storage with the user store; the Vault calls stay the same. Rows hold only the stored
(ciphertext) form of each registered field plus the blind index of the email."""
from __future__ import annotations

import json
import os
from pathlib import Path

from api.privacy.crypto import KeyCustodyError, Vault, _inside_repo
from api.privacy.register import INDEXED_FIELDS, PERSONAL_FIELDS


class EncryptedRecords:
    def __init__(self, vault: Vault, path=None):
        self.vault = vault
        self.path = Path(path) if path else None
        if self.path is not None and _inside_repo(self.path):
            raise KeyCustodyError(f"{self.path} is inside the repository; the record file must live outside git")
        self.rows: dict[str, dict] = json.loads(self.path.read_text(encoding="utf-8")) if self.path and self.path.exists() else {}

    def _save(self) -> None:
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(self.path.suffix + ".tmp")
            tmp.write_text(json.dumps(self.rows, sort_keys=True), encoding="utf-8")
            os.replace(tmp, self.path)

    def put(self, rid: str, **fields: str) -> None:
        row = self.rows.setdefault(rid, {})
        for name, value in fields.items():
            row[name] = self.vault.encrypt(name, value)                    # UnregisteredField for anything else
            if name in INDEXED_FIELDS:
                row[f"{name}_idx"] = self.vault.blind_index(value)
        self._save()

    def get(self, rid: str) -> dict[str, str]:
        return {n: self.vault.decrypt(n, v) for n, v in self.rows[rid].items() if n in PERSONAL_FIELDS}

    def find_by_email(self, email: str) -> str | None:
        """By the blind index only: nothing is decrypted."""
        idx = self.vault.blind_index(email)
        for rid, row in self.rows.items():
            if row.get("email_idx") == idx:
                return rid
        return None

    def stored_values(self) -> list[str]:
        return [v for row in self.rows.values() for n, v in row.items() if n in PERSONAL_FIELDS]

    def key_ids_in_use(self) -> set[str]:
        return {Vault.key_id_of(v) for v in self.stored_values()}

    def rotate(self) -> int:
        """Re-encrypts every value not already under the active key; returns how many were rewritten (0 on a second run)."""
        active, n = self.vault.active_key_id, 0
        for row in self.rows.values():
            for name in [k for k in row if k in PERSONAL_FIELDS]:
                if Vault.key_id_of(row[name]) != active:
                    row[name] = self.vault.encrypt(name, self.vault.decrypt(name, row[name]))
                    n += 1
        if n:
            self._save()
        return n
