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
