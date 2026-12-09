"""R23-1a round 2 (LEAD's security review): scrypt cost bounds, key store and records paths, and the Windows note in KEY_RECOVERY.md."""
import base64
import json
import time
import uuid
from pathlib import Path

import pytest

import config
from api.privacy import __main__ as cli
from api.privacy import crypto, records

ROOT = Path(__file__).resolve().parents[1]
PW = "a long passphrase for the test"


def blob_with(**over):
    d = json.loads(crypto.backup_master_key(bytes(32), PW, scrypt_n=2 ** 10))
    d.update(over)
    return json.dumps(d).encode()


# ---------------------------------------------------------------------------------------------------------------- LOW-1
def test_the_cli_refuses_a_backup_below_the_real_scrypt_cost_and_writes_nothing(tmp_path, monkeypatch):
    keyfile, store, out = tmp_path / "keys" / "m.key", tmp_path / "store" / "ks.json", tmp_path / "off" / "b"
    monkeypatch.setenv("LYNX_BACKUP_PASSPHRASE", PW)
    base = ["--master-key-file", str(keyfile), "--key-store", str(store)]
    assert cli.main([*base, "init"]) == 0
    assert cli.main([*base, "backup", "--out", str(out), "--scrypt-n", str(2 ** 10)]) != 0 and not out.exists()
    assert cli.main([*base, "backup", "--out", str(out), "--scrypt-n", str(crypto.SCRYPT_N - 1)]) != 0 and not out.exists()
    assert cli.main([*base, "backup", "--out", str(out)]) == 0 and out.exists()                  # the default cost is fine


def test_the_function_still_accepts_a_cheap_cost_for_tests():
    assert crypto.backup_master_key(bytes(32), PW, scrypt_n=2 ** 10)


@pytest.mark.parametrize("over", [dict(n=2 ** 30), dict(n=2 ** 21), dict(n=2 ** 16), dict(n=2), dict(r=1), dict(r=16), dict(p=0), dict(p=5), dict(p=-1)])
def test_restore_refuses_out_of_range_scrypt_parameters_before_deriving(over):
    t0 = time.time()
    with pytest.raises(crypto.KeyCustodyError):
        crypto.restore_master_key(blob_with(**over), PW)
    assert time.time() - t0 < 1.0                                           # refused up front: no derivation, no memory spent


def test_restore_accepts_the_bounds_that_the_real_backup_uses():
    blob = crypto.backup_master_key(bytes(range(32)), PW)
    assert crypto.restore_master_key(blob, PW) == bytes(range(32))
    d = json.loads(blob)
    assert (d["n"], d["r"], d["p"]) == (crypto.SCRYPT_N, 8, 1)


# ---------------------------------------------------------------------------------------------------------------- LOW-2
def inside_repo(name):
    return ROOT / "tests" / f"_round2_never_written_{uuid.uuid4().hex[:8]}" / name


def test_a_key_store_inside_the_repo_is_refused_for_create_and_open_and_nothing_is_written():
    p = inside_repo("keystore.json")
    with pytest.raises(crypto.KeyCustodyError):
        crypto.Vault.create(p, bytes(32))
    assert not p.exists() and not p.parent.exists()
    with pytest.raises(crypto.KeyCustodyError):
        crypto.Vault.open(p, bytes(32))


def test_the_cli_refuses_a_key_store_beside_the_master_key_file(tmp_path, monkeypatch):
    d = tmp_path / "same"
    assert cli.main(["--master-key-file", str(d / "m.key"), "--key-store", str(d / "ks.json"), "init"]) != 0
    assert not (d / "ks.json").exists()
    assert cli.main(["--master-key-file", str(tmp_path / "k" / "m.key"), "--key-store", str(tmp_path / "s" / "ks.json"), "init"]) == 0


def test_the_same_directory_check_also_covers_every_other_command(tmp_path, monkeypatch):
    d = tmp_path / "same"
    d.mkdir()
    (d / "m.key").write_text(base64.b64encode(bytes(32)).decode())
    (d / "ks.json").write_text("{}")
    assert cli.main(["--master-key-file", str(d / "m.key"), "--key-store", str(d / "ks.json"), "status"]) != 0


def test_a_records_path_inside_the_repo_is_refused_and_nothing_is_written(tmp_path):
    v = crypto.Vault.create(tmp_path / "s" / "ks.json", bytes(32))
    p = inside_repo("rows.json")
    with pytest.raises(crypto.KeyCustodyError):
        records.EncryptedRecords(v, p)
    assert not p.parent.exists()
    assert records.EncryptedRecords(v, tmp_path / "rows.json").rows == {}
    assert records.EncryptedRecords(v).rows == {}                            # no path: in memory, fine


# ---------------------------------------------------------------------------------------------------------------- INFO-1
def test_key_recovery_says_chmod_does_nothing_on_windows_and_warns_about_synced_folders():
    text = (ROOT / "docs" / "security" / "KEY_RECOVERY.md").read_text(encoding="utf-8")
    assert "chmod 600" in text and "Windows" in text and "OneDrive" in text and "synced" in text
