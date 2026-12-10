"""R23-1b: a data key per user, held in the R23-1a Vault (wrapped by the master key, never in the database). The stored VALUE format is unchanged
(v1.<key id>.<nonce>.<ciphertext>; user values carry the key id u<uuid hex>), existing key stores load as before, and the key store gains an
optional "users" map only when a user key exists. Temp keys and folders only."""
import base64
import json
import uuid

import pytest

from api.privacy import crypto


@pytest.fixture
def master():
    return crypto.generate_master_key()


@pytest.fixture
def vault(tmp_path, master):
    return crypto.Vault.create(tmp_path / "keys" / "keystore.json", master)


def uid():
    return str(uuid.uuid4())


def test_a_user_value_round_trips_and_keeps_the_v1_format(vault):
    u = uid()
    vault.create_user_key(u)
    stored = vault.encrypt_for(u, "email", "Asha@Example.com")
    parts = stored.split(".")
    assert len(parts) == 4 and parts[0] == "v1" and parts[1] == "u" + u.replace("-", "")
    assert vault.decrypt_for(u, "email", stored) == "Asha@Example.com"


def test_ordinary_values_are_unchanged_and_the_version_key_cannot_read_a_user_value(vault):
    plain = vault.encrypt("email", "a@b.com")
    assert plain.startswith("v1.k1.") and vault.decrypt("email", plain) == "a@b.com"
    u = uid()
    vault.create_user_key(u)
    with pytest.raises(crypto.DecryptionError):
        vault.decrypt("email", vault.encrypt_for(u, "email", "a@b.com"))


def test_user_keys_are_not_data_key_versions(vault):
    u = uid()
    vault.create_user_key(u)
    assert vault.key_ids() == ["k1"] and vault.active_key_id == "k1"
    assert vault.new_key_version() == "k2"                                          # rotation is unaffected
    assert vault.has_user_key(u)


def test_user_b_cannot_read_user_a(vault):
    a, b = uid(), uid()
    vault.create_user_key(a)
    vault.create_user_key(b)
    stored = vault.encrypt_for(a, "email", "a@b.com")
    with pytest.raises(crypto.DecryptionError):
        vault.decrypt_for(b, "email", stored)
    relabelled = ".".join([*stored.split(".")[:1], "u" + b.replace("-", ""), *stored.split(".")[2:]])
    with pytest.raises(crypto.DecryptionError):
        vault.decrypt_for(b, "email", relabelled)


def test_the_field_is_bound_and_unregistered_fields_are_refused(vault):
    u = uid()
    vault.create_user_key(u)
    stored = vault.encrypt_for(u, "email", "a@b.com")
    with pytest.raises(crypto.DecryptionError):
        vault.decrypt_for(u, "device_label", stored)
    with pytest.raises(crypto.UnregisteredField):
        vault.encrypt_for(u, "phone", "1")


def test_the_user_keys_persist_across_reopen_and_the_file_holds_them_only_wrapped(tmp_path, master):
    path = tmp_path / "keys" / "keystore.json"
    v = crypto.Vault.create(path, master)
    u = uid()
    v.create_user_key(u)
    stored = v.encrypt_for(u, "email", "a@b.com")
    raw_key = v._user_keys[u]
    text = path.read_text(encoding="utf-8")
    assert base64.b64encode(raw_key).decode() not in text and base64.urlsafe_b64encode(raw_key).decode().rstrip("=") not in text
    assert raw_key.hex() not in text
    again = crypto.Vault.open(path, master)
    assert again.decrypt_for(u, "email", stored) == "a@b.com"
    with pytest.raises(crypto.KeyCustodyError):
        crypto.Vault.open(path, crypto.generate_master_key())                      # another master key opens nothing


def test_deleting_a_user_key_makes_every_value_of_that_user_unreadable_even_from_a_backup_of_the_values(tmp_path, master):
    path = tmp_path / "keys" / "keystore.json"
    v = crypto.Vault.create(path, master)
    u = uid()
    v.create_user_key(u)
    dump = [v.encrypt_for(u, "email", "a@b.com"), v.encrypt_for(u, "device_label", "phone")]
    v.delete_user_key(u)
    assert not v.has_user_key(u)
    reopened = crypto.Vault.open(path, master)
    assert not reopened.has_user_key(u)
    for field, stored in zip(("email", "device_label"), dump):
        for vault in (v, reopened):
            with pytest.raises(crypto.DecryptionError):
                vault.decrypt_for(u, field, stored)
            with pytest.raises(crypto.DecryptionError):
                vault.decrypt(field, stored)
    assert "users" not in json.loads(path.read_text(encoding="utf-8"))               # the empty map is not written


def test_the_key_store_has_no_users_map_until_a_user_key_exists(vault):
    doc = json.loads(vault.path.read_text(encoding="utf-8"))
    assert set(doc) == {"v", "active", "highest", "keys", "index"}


def test_a_key_store_written_before_this_change_still_opens(tmp_path, master):
    path = tmp_path / "keys" / "keystore.json"
    v = crypto.Vault.create(path, master)
    stored = v.encrypt("email", "a@b.com")
    old_doc = json.loads(path.read_text(encoding="utf-8"))
    assert "users" not in old_doc
    reopened = crypto.Vault.open(path, master)
    assert reopened.decrypt("email", stored) == "a@b.com" and not reopened.has_user_key(uid())


def test_a_user_key_is_never_overwritten_and_a_missing_one_is_refused(vault):
    u = uid()
    vault.create_user_key(u)
    with pytest.raises(crypto.KeyCustodyError):
        vault.create_user_key(u)
    with pytest.raises(crypto.DecryptionError):
        vault.decrypt_for(uid(), "email", vault.encrypt_for(u, "email", "a@b.com"))
    with pytest.raises(crypto.KeyCustodyError):
        vault.encrypt_for(uid(), "email", "a@b.com")


def test_a_non_uuid_user_id_is_refused(vault):
    for bad in ("", "x", "../etc", "a.b", "k1", "u" * 32):
        with pytest.raises(crypto.KeyCustodyError):
            vault.create_user_key(bad)


def test_a_version_key_value_is_refused_by_decrypt_for_and_the_reverse(vault):
    u = uid()
    vault.create_user_key(u)
    plain = vault.encrypt("email", "a@b.com")                                         # v1.k1....
    with pytest.raises(crypto.DecryptionError):
        vault.decrypt_for(u, "email", plain)
    with pytest.raises(crypto.DecryptionError):
        vault.decrypt("email", vault.encrypt_for(u, "email", "a@b.com"))


def test_a_store_without_a_users_map_loads_and_saves_byte_identical(tmp_path, master):
    path = tmp_path / "keys" / "keystore.json"
    v = crypto.Vault.create(path, master)
    before = path.read_bytes()
    reopened = crypto.Vault.open(path, master)
    reopened._save()                                                                   # a re-save of an unchanged store
    assert path.read_bytes() == before                                                 # no empty users map, no re-wrap of unchanged keys
    assert reopened._data_keys == v._data_keys and reopened._index_key == v._index_key


def test_a_store_file_written_after_the_deletion_holds_no_trace_of_the_users_key(tmp_path, master):
    path = tmp_path / "keys" / "keystore.json"
    v = crypto.Vault.create(path, master)
    a, b = uid(), uid()
    v.create_user_key(a)
    v.create_user_key(b)
    wrapped_a = json.loads(path.read_text(encoding="utf-8"))["users"][a]
    raw_a = v._user_keys[a]
    v.delete_user_key(a)
    text = path.read_text(encoding="utf-8")
    assert a not in text and wrapped_a not in text and raw_a.hex() not in text and "u" + a.replace("-", "") not in text
    assert b in text                                                                    # the other user is untouched
    assert not (tmp_path / "keys" / "keystore.json.tmp").exists()                       # written atomically, no leftover temp file


# ---------------------------------------------------------------------------------------------------------------- two handles on one key store (security round 2, HIGH 1)
def _two_handles(tmp_path, master):
    path = tmp_path / "keys" / "keystore.json"
    first = crypto.Vault.create(path, master)
    return path, crypto.Vault.open(path, master), crypto.Vault.open(path, master)


def test_two_handles_each_create_a_key_and_both_survive(tmp_path, master):
    path, a, b = _two_handles(tmp_path, master)
    u1, u2 = uid(), uid()
    a.create_user_key(u1)
    b.create_user_key(u2)                                                              # b was opened before u1 existed
    fresh = crypto.Vault.open(path, master)
    assert fresh.has_user_key(u1) and fresh.has_user_key(u2)


def test_a_handle_that_deletes_one_key_keeps_the_other_handles_new_key(tmp_path, master):
    path = tmp_path / "keys" / "keystore.json"
    v = crypto.Vault.create(path, master)
    u0 = uid()
    v.create_user_key(u0)
    a, b = crypto.Vault.open(path, master), crypto.Vault.open(path, master)
    u1 = uid()
    a.create_user_key(u1)
    b.delete_user_key(u0)
    fresh = crypto.Vault.open(path, master)
    assert fresh.has_user_key(u1) and not fresh.has_user_key(u0)


def test_a_stale_handle_rotating_or_retiring_keeps_another_handles_user_key_and_key_version(tmp_path, master):
    path, a, b = _two_handles(tmp_path, master)
    u = uid()
    a.create_user_key(u)
    k2 = a.new_key_version()
    assert b.new_key_version() == "k3"                                                  # b saw k1 only, yet takes the next id, never reusing k2
    b.retire("k2", [])
    fresh = crypto.Vault.open(path, master)
    assert fresh.has_user_key(u) and fresh.key_ids() == ["k1", "k3"] and fresh.active_key_id == "k3" and k2 == "k2"


def test_a_missing_user_key_is_reloaded_once_before_it_is_refused(tmp_path, master):
    path, a, b = _two_handles(tmp_path, master)
    u = uid()
    a.create_user_key(u)
    stored = a.encrypt_for(u, "email", "a@b.com")
    assert b.decrypt_for(u, "email", stored) == "a@b.com"                               # b never saw the key in memory
    u2 = uid()
    a.create_user_key(u2)
    assert b.has_user_key(u2) and b.encrypt_for(u2, "device_label", "x")
    with pytest.raises(crypto.DecryptionError):
        b.decrypt_for(uid(), "email", stored)                                           # a genuinely unknown user is still refused


def test_user_ids_reads_the_file_not_the_memory(tmp_path, master):
    path, a, b = _two_handles(tmp_path, master)
    u = uid()
    a.create_user_key(u)
    assert b.user_ids() == [u]


def test_many_handles_creating_keys_at_once_lose_none(tmp_path, master):
    import threading
    path = tmp_path / "keys" / "keystore.json"
    crypto.Vault.create(path, master)
    ids = [uid() for _ in range(12)]
    errors = []

    def work(u):
        try:
            crypto.Vault.open(path, master).create_user_key(u)
        except Exception as exc:                                                        # pragma: no cover
            errors.append(exc)
    threads = [threading.Thread(target=work, args=(u,)) for u in ids]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors
    assert crypto.Vault.open(path, master).user_ids() == sorted(ids)


def test_the_lock_file_is_released_and_a_stale_one_is_broken(tmp_path, master):
    import os
    path = tmp_path / "keys" / "keystore.json"
    v = crypto.Vault.create(path, master)
    v.create_user_key(uid())
    lock = path.with_suffix(path.suffix + ".lock")
    assert not lock.exists()
    lock.write_text("pid", encoding="utf-8")
    old = lock.stat().st_mtime - 3600
    os.utime(lock, (old, old))
    v.create_user_key(uid())                                                            # a crashed process's lock does not block forever
    assert not lock.exists()


def test_a_live_lock_times_out_with_a_clear_error(tmp_path, master, monkeypatch):
    path = tmp_path / "keys" / "keystore.json"
    v = crypto.Vault.create(path, master)
    lock = path.with_suffix(path.suffix + ".lock")
    lock.write_text("pid", encoding="utf-8")
    monkeypatch.setattr(crypto, "LOCK_TIMEOUT", 0.2)
    with pytest.raises(crypto.KeyCustodyError, match="locked"):
        v.create_user_key(uid())
    assert lock.exists()                                                                # someone else's lock is never removed


# ---------------------------------------------------------------------------------------------------------------- a long-running handle and an admin rotation (security round 2, MEDIUM 8)
def _api_and_admin(tmp_path, master):
    path = tmp_path / "keys" / "keystore.json"
    crypto.Vault.create(path, master)
    return path, crypto.Vault.open(path, master), crypto.Vault.open(path, master)


def test_A_a_handle_opened_before_a_rotation_reads_a_value_under_the_new_key(tmp_path, master):
    path, api, admin = _api_and_admin(tmp_path, master)
    assert admin.new_key_version() == "k2"
    stored = admin.encrypt("email", "a@b.com")
    assert stored.startswith("v1.k2.")
    assert api.decrypt("email", stored) == "a@b.com"                                    # it reloads once on the unknown key id
    with pytest.raises(crypto.DecryptionError):
        api.decrypt("email", ".".join(["v1", "k9", *stored.split(".")[2:]]))             # a really unknown id is still refused


def test_B_a_handle_opened_before_a_rotation_encrypts_under_the_new_active_key(tmp_path, master):
    path, api, admin = _api_and_admin(tmp_path, master)
    admin.new_key_version()
    assert api.active_key_id == "k1"                                                    # what it loaded
    assert api.encrypt("email", "a@b.com").startswith("v1.k2.")                         # the key store changed: it reloads first
    assert api.active_key_id == "k2"


def test_C_a_value_written_by_the_long_running_handle_survives_the_retire_of_the_old_key(tmp_path, master):
    path, api, admin = _api_and_admin(tmp_path, master)
    admin.new_key_version()
    written = api.encrypt("email", "a@b.com")                                           # the API writes after the rotation
    admin.retire("k1", [written])                                                       # the admin's check sees the value and k1 is not in use
    assert api.decrypt("email", written) == "a@b.com"
    assert crypto.Vault.open(path, master).decrypt("email", written) == "a@b.com"


def test_an_unchanged_key_store_is_not_reread_on_every_encrypt(tmp_path, master, monkeypatch):
    path, api, admin = _api_and_admin(tmp_path, master)
    calls = []
    real = api._reload
    monkeypatch.setattr(api, "_reload", lambda: (calls.append(1), real())[1])
    for _ in range(50):
        api.encrypt("email", "a@b.com")
    assert calls == []


def test_the_key_recovery_note_says_retire_runs_with_the_api_stopped():
    from pathlib import Path
    text = (Path(__file__).resolve().parents[1] / "docs" / "security" / "KEY_RECOVERY.md").read_text(encoding="utf-8")
    assert "retire" in text and "API stopped" in text
