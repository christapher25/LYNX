"""APP-1: the snapshot contract (api/snapshot.py). The API computes nothing: it validates one file and serves it. A file that does not
match the contract exactly is not served (None), never partly served."""
import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

from api import snapshot as snap
from snapshot_v2_support import TEST_KEYS_FILE, signed_bytes

FIX = Path(__file__).parent / "fixtures"
REPO = Path(__file__).resolve().parents[2]
BAD = sorted(p.name for p in FIX.glob("snapshot_bad_*.json"))


KEYS = snap.load_trusted_keys(TEST_KEYS_FILE)


def ok_dict():
    """The PAYLOAD of the signed fixture; write() signs whatever it is given with the TEST key, so a violation reaches validation, not the signature check."""
    return json.loads((FIX / "snapshot_ok.json").read_text(encoding="utf-8"))["payload"]


def write(tmp_path, obj):
    p = tmp_path / "s.json"
    p.write_bytes(signed_bytes(obj))
    return p


def load(path):
    return snap.load_snapshot(path, KEYS, allow_test_keys=True)


def test_ok_fixture_loads():
    s = load(FIX / "snapshot_ok.json")
    assert s is not None and s.schema_version == 2 and len(s.signals) == 5
    assert {r.horizon for r in s.signals} == {20, 60}


@pytest.mark.parametrize("name", BAD)
def test_every_bad_fixture_is_refused(name):
    assert load(FIX / name) is None


def test_bad_fixture_list_covers_the_brief():
    assert set(BAD) >= {"snapshot_bad_truncated.json", "snapshot_bad_extra_field.json", "snapshot_bad_stop.json",
                        "snapshot_bad_target.json", "snapshot_bad_percentile.json", "snapshot_bad_own_disclaimer.json"}


def test_absent_file_is_none(tmp_path):
    assert load(tmp_path / "missing.json") is None


def test_none_path_is_none():
    assert load(None) is None


def test_no_stop_or_target_field_exists_in_the_contract():
    fields = set(snap.SignalRow.model_fields) | set(snap.Snapshot.model_fields)
    assert not {"stop", "target", "stop_loss", "take_profit"} & fields
    assert "disclaimer" not in snap.SignalRow.model_fields                          # a row never carries its own disclaimer (the payload has one)


@pytest.mark.parametrize("mutate", [
    lambda d: d.update(schema_version=1),
    lambda d: d["signals"][0].update(percentile=-0.01),
    lambda d: d["signals"][0].update(published="yes"),
    lambda d: d["signals"][0].update(rank=0),
    lambda d: d["signals"][0].update(entry_rule="at market"),
    lambda d: d["signals"][0].update(exit_rule="close of session 60 after entry"),     # horizon 20 row
    lambda d: d["signals"][0].update(horizon=5),                                         # not in horizons
    lambda d: d["signals"].append(copy.deepcopy(d["signals"][0])),                       # duplicate (symbol, horizon)
    lambda d: d["signals"][0].update(symbol=""),
    lambda d: d.update(generated_at_utc="2026-09-26T03:00:00"),                          # no time zone
    lambda d: d["gate"].update(q=1.5),
    lambda d: d["gate"].update(extra=1),
    lambda d: d.pop("model_version"),
    lambda d: d["signals"][1].update(rank=1),                                            # duplicate rank in a horizon
    lambda d: d["signals"][1].update(percentile=0.999),                                  # rank 2 above rank 1
])
def test_contract_violations_are_refused(tmp_path, mutate):
    d = ok_dict()
    mutate(d)
    assert load(write(tmp_path, d)) is None


def test_empty_signal_list_is_a_valid_snapshot(tmp_path):
    d = ok_dict()
    d["signals"] = []
    s = load(write(tmp_path, d))
    assert s is not None and s.signals == []


KEYFILE = "tests/fixtures/snapshots/TEST_PUBLIC_KEY.json"
TESTFLAG = "--allow-test-keys"


def _cli(*args):
    return subprocess.run([sys.executable, "-m", "api.snapshot", *args], cwd=REPO, capture_output=True, text=True)


def test_cli_validates_the_ok_fixture():
    r = _cli("validate", "tests/api/fixtures/snapshot_ok.json", KEYFILE, TESTFLAG)
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.parametrize("name", BAD)
def test_cli_rejects_each_bad_fixture(name):
    assert _cli("validate", f"tests/api/fixtures/{name}", KEYFILE, TESTFLAG).returncode == 1


def test_cli_missing_file_exits_1():
    assert _cli("validate", "tests/api/fixtures/nope.json", KEYFILE, TESTFLAG).returncode == 1


# ---- APP-2 item 8 -------------------------------------------------------------------------------------------------
DEEP = {"list": b"[" * 100000 + b"]" * 100000, "dict": ('{"a":' * 50000 + "1" + "}" * 50000).encode()}


@pytest.mark.parametrize("kind", sorted(DEEP))
def test_deeply_nested_snapshot_is_refused(tmp_path, kind):
    p = tmp_path / "s.json"
    p.write_bytes(DEEP[kind])
    assert load(p) is None


def test_a_recursion_error_while_parsing_is_refused(tmp_path, monkeypatch):
    p = tmp_path / "s.json"
    p.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(snap, "parse_snapshot", lambda *a, **k: (_ for _ in ()).throw(RecursionError("deep")))
    assert load(p) is None


def test_a_nan_can_neither_be_signed_nor_served(tmp_path):
    with pytest.raises(ValueError):
        write(tmp_path, {**ok_dict(), "signals": [{**ok_dict()["signals"][0], "percentile": float("nan")}]})
    raw = (FIX / "snapshot_ok.json").read_text(encoding="utf-8").replace('"percentile": 0.99', '"percentile": NaN', 1)
    p = tmp_path / "nan.json"
    p.write_text(raw, encoding="utf-8")
    assert load(p) is None
