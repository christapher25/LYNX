"""P-EXPORT TESTER: the signed-snapshot writer and verifier under attack. Synthetic forward log in tmp_path, the published TEST key, fake clock: no real log,
no network, nothing under data/. Strict xfail = open defect (remove the mark when fixed)."""
from __future__ import annotations

import base64
import builtins
import hashlib
import importlib
import json
import os
import threading
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from api import snapshot as S
from vanta import snapshot_export as X

V = importlib.import_module("tests.test_snapshot_v2")
web, log, export, parse, get, tree_hash = V.web, V.log, V.export, V.parse, V.get, V.tree_hash
FIXTURES, TEST_KEY_ID, TEST_KEYS_FILE, signed_bytes, signing_key = V.FIXTURES, V.TEST_KEY_ID, V.TEST_KEYS_FILE, V.signed_bytes, V.test_key
DEFECT = lambda why: pytest.mark.xfail(strict=True, reason=why)
OK = "no valid snapshot"


def _pub(key):
    return key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def _keys_file(tmp_path, entries):
    p = tmp_path / "trusted.json"
    p.write_text(json.dumps({"keys": [{"key_id": k, "alg": "Ed25519", "public_key_b64": base64.b64encode(b).decode()} for k, b in entries]}))
    return p


def _payload():
    return json.loads((FIXTURES / "normal_week.json").read_text())["payload"]


# ---- (3) the writer never writes to the forward log -----------------------------------------------------------------------------------------------
def test_the_writer_opens_nothing_under_the_log_folder_for_writing_and_changes_no_mtime(log, tmp_path, monkeypatch):
    root = Path(log.root).resolve()
    before = {p: p.stat().st_mtime_ns for p in root.rglob("*")}
    h0 = tree_hash(root)
    writes = []
    real_open, real_os_open = builtins.open, os.open

    def spy_open(f, mode="r", *a, **k):
        if isinstance(f, (str, os.PathLike)) and any(c in mode for c in "wax+") and str(Path(f).resolve()).startswith(str(root)):
            writes.append(("open", str(f), mode))
        return real_open(f, mode, *a, **k)

    def spy_os_open(path, flags, *a, **k):
        if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND) and str(Path(path).resolve()).startswith(str(root)):
            writes.append(("os.open", str(path), flags))
        return real_os_open(path, flags, *a, **k)
    monkeypatch.setattr(builtins, "open", spy_open)
    monkeypatch.setattr(os, "open", spy_os_open)
    export(log, tmp_path / "out" / "latest.json")
    monkeypatch.undo()
    assert writes == []
    assert tree_hash(root) == h0 and {p: p.stat().st_mtime_ns for p in root.rglob("*")} == before
    assert not list(root.rglob("*.lock")) and not list(root.rglob("*.tmp"))


def test_a_log_folder_that_does_not_exist_is_refused_and_is_not_created(tmp_path):
    from vanta import forward_log as fl
    lg = fl.ForwardLog(tmp_path / "nolog", clock=V.Clock(), commit="x")
    with pytest.raises(Exception):
        X.export_snapshot(lg, V.T, tmp_path / "o.json", signing_key(), TEST_KEY_ID, allow_test_keys=True)
    assert not (tmp_path / "nolog").exists() and not (tmp_path / "o.json").exists()


def test_a_week_with_no_decision_and_a_missed_week_write_nothing(log, tmp_path):
    for week in ("2027-01-15", "2020-01-03"):
        with pytest.raises(X.ExportRefused):
            X.export_snapshot(log, week, tmp_path / "o.json", signing_key(), TEST_KEY_ID, allow_test_keys=True)
    assert not (tmp_path / "o.json").exists()


# ---- (1)/(2) TEST key policy --------------------------------------------------------------------------------------------------------------------
def test_the_default_app_and_the_default_parser_never_accept_a_test_key(web):
    assert S.ALLOW_TEST_KEYS is False
    import inspect, api.main as m
    assert inspect.signature(m.create_app).parameters["allow_test_keys"].default is None
    for allow in (False, None):
        assert get(web(allow=allow)).status_code == 503


def test_no_production_module_sets_the_test_key_switch_or_imports_the_fixture():
    root = Path(__file__).resolve().parents[1]
    for folder in ("api", "vanta", "scripts", "prism", "llm", "kg", "constituents"):
        for f in (root / folder).rglob("*.py"):
            text = f.read_text(encoding="utf-8")
            assert "trust_test_key" not in text and "ALLOW_TEST_KEYS =" not in text.replace("ALLOW_TEST_KEYS = False", ""), f
            assert "import conftest" not in text and "from tests.conftest" not in text and "from conftest" not in text, f


def test_the_trust_fixture_is_not_autouse_outside_tests_api():
    text = (Path(__file__).resolve().parent / "conftest.py").read_text(encoding="utf-8")
    block = text[text.index("def trust_test_key") - 40:text.index("def trust_test_key")]
    assert "autouse" not in block


def test_the_switch_is_false_again_after_a_test_that_used_the_fixture(trust_test_key):
    assert S.ALLOW_TEST_KEYS is True                       # inside: monkeypatched
    # the restore is checked by the next test in the module (function scope): see below


def test_the_switch_is_false_in_a_test_that_does_not_ask_for_the_fixture():
    assert S.ALLOW_TEST_KEYS is False


def test_the_published_test_public_key_is_never_trusted_under_a_production_name(tmp_path, web):
    kf = _keys_file(tmp_path, [("prod-ed25519-2027-01", _pub(signing_key()))])
    raw = signed_bytes(_payload(), key_id="prod-ed25519-2027-01")
    assert get(web(raw, keys_path=kf, allow=False)).status_code == 503


def test_a_test_prefix_in_other_cases_or_with_padding_is_just_an_unknown_key_unless_trusted(tmp_path, web):
    for kid in ("test-ed25519", "Test-x", " TEST-x", "TEST", "TEST_x"):
        kf = _keys_file(tmp_path, [("prod-1", _pub(Ed25519PrivateKey.generate()))])
        assert get(web(signed_bytes(_payload(), key_id=kid), keys_path=kf, allow=False)).status_code == 503


def test_the_writer_refuses_a_test_key_outside_tests_and_an_empty_or_whitespace_key_id(log, tmp_path):
    for kid in ("TEST-x", "", "TEST-ed25519-2026-12"):
        with pytest.raises(X.ExportRefused):
            X.export_snapshot(log, V.T, tmp_path / "o.json", signing_key(), kid, allow_test_keys=False)
    assert not (tmp_path / "o.json").exists()


# ---- (4) verify first, one 503, never partial -----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("route", ["/v1/lite/summary", "/v1/pro/signals"])
def test_a_tampered_file_gives_the_same_503_on_every_signal_route_and_leaks_no_symbol(web, route):
    raw = bytearray((FIXTURES / "normal_week.json").read_bytes())
    raw[raw.index(b"percentile") + 14] ^= 0x01
    c = web(bytes(raw))
    r = c.get(route, headers={"Authorization": f"Bearer {V.TOKEN}"})
    assert r.status_code == 503 and r.json() == {"detail": OK}


def test_a_validly_signed_but_invalid_payload_is_503_not_a_partial_answer(web):
    p = _payload()
    p["signals"] = p["signals"][:3] + [{**p["signals"][3], "rank": 0}]
    r = get(web(signed_bytes(p)))
    assert r.status_code == 503 and r.json() == {"detail": OK}


def test_a_bad_signature_and_an_invalid_payload_together_report_the_signature_first():
    doc = json.loads((FIXTURES / "normal_week.json").read_text())
    doc["payload"]["schema_version"] = 7
    with pytest.raises(S.SnapshotRefused, match="signature"):
        parse(json.dumps(doc))


def test_a_key_removed_from_the_trusted_file_stops_serving_on_the_next_request_without_restart(tmp_path, web):
    kf = _keys_file(tmp_path, [(TEST_KEY_ID, _pub(signing_key()))])
    c = web(keys_path=kf)
    assert get(c).status_code == 200
    kf.write_text(json.dumps({"keys": []}))
    assert get(c).status_code == 503


def test_a_snapshot_file_replaced_by_garbage_after_serving_is_503_then_served_again_when_restored(web):
    c = web()
    assert get(c).status_code == 200
    good = web.path.read_bytes()
    web.path.write_bytes(b"\x00garbage")
    assert get(c).status_code == 503
    web.path.write_bytes(good)
    assert get(c).status_code == 200


def test_duplicate_json_keys_cannot_make_the_signed_and_the_validated_payload_differ():
    raw = json.dumps(json.loads((FIXTURES / "normal_week.json").read_text()))
    forged = raw.replace('"payload":', '"payload": {"schema_version": 2}, "payload":', 1)
    assert forged != raw
    try:
        s = parse(forged)
    except S.SnapshotRefused:
        return
    assert s.schema_version == 2 and len(s.signals) == len(parse(raw).signals)       # whatever was verified is what was validated


def test_a_huge_nesting_or_an_enormous_number_is_refused_not_crashing():
    for raw in ("[" * 5000, '{"payload": ' + "[" * 5000, '{"payload": {"a": 1e999}, "signature": {"alg":"Ed25519","key_id":"x","sig":"y"}}'):
        with pytest.raises(S.SnapshotRefused):
            S.parse_snapshot(raw, {}, True)


# ---- (5) atomic write -----------------------------------------------------------------------------------------------------------------------------
def test_a_failing_fsync_leaves_the_old_file_and_no_temp_file(log, tmp_path, monkeypatch):
    out = tmp_path / "latest.json"
    export(log, out)
    old = out.read_bytes()
    monkeypatch.setattr(os, "fsync", lambda fd: (_ for _ in ()).throw(OSError("disk")))
    with pytest.raises(OSError):
        export(log, out, arm="b")
    assert out.read_bytes() == old and not list(tmp_path.glob("*.tmp"))


def test_a_refused_export_leaves_the_old_file_byte_identical(log, tmp_path):
    out = tmp_path / "latest.json"
    export(log, out)
    old = out.read_bytes()
    for kw in (dict(data_through="2027-01-01"), dict(arm="zzz"), dict(run=99)):
        with pytest.raises(X.ExportRefused):
            export(log, out, **kw)
    assert out.read_bytes() == old and not list(tmp_path.glob("*.tmp"))


def test_the_target_being_a_directory_is_an_error_and_leaves_no_temp(log, tmp_path):
    (tmp_path / "isdir").mkdir()
    with pytest.raises(OSError):
        export(log, tmp_path / "isdir")
    assert not list(tmp_path.rglob("*.tmp"))


def test_a_reader_polling_during_repeated_writes_only_ever_sees_a_whole_valid_file(log, tmp_path):
    out = tmp_path / "latest.json"
    export(log, out)
    stop, bad, errs = threading.Event(), [], []

    def reader():
        while not stop.is_set():
            try:
                data = out.read_bytes()
            except FileNotFoundError:
                bad.append("missing")
                continue
            except PermissionError:
                continue                                   # Windows: the rename moment; the API treats an unreadable file as 503 and retries next request
            try:
                parse(data)
            except Exception as e:                         # noqa: BLE001
                bad.append(repr(e)[:80])
    t = threading.Thread(target=reader)
    t.start()
    try:
        for _ in range(25):
            try:
                export(log, out)
            except PermissionError as e:
                errs.append(e)
    finally:
        stop.set()
        t.join()
    assert bad == []


# ---- writer content --------------------------------------------------------------------------------------------------------------------------------
def test_a_published_column_of_strings_is_refused_not_cast_to_true():
    f = V.frame()
    f["published"] = f["published"].map(lambda b: "True" if b else "False")
    with pytest.raises(X.ExportRefused):
        X.build_payload(f, V.T, model_version="m")


def test_unicode_symbols_and_tiny_or_repeating_percentiles_survive_signing_and_verification(log, tmp_path):
    f = V.frame()
    f.loc[f["symbol"] == "S11", "symbol"] = "ÅB-नमस्ते"
    f.loc[f["symbol"] == "S10", "percentile"] = 1e-9
    f.loc[f["symbol"] == "S9", "percentile"] = 1 / 3
    lg = V._log_with(tmp_path, f)
    out = tmp_path / "u.json"
    export(lg, out)
    s = parse(out.read_bytes())
    assert any(r.symbol.startswith("ÅB") for r in s.signals) and any(r.percentile == 1e-9 for r in s.signals)


def test_every_published_row_is_kept_even_when_far_below_the_cap_and_ranks_are_dense_per_horizon(log, tmp_path):
    out = tmp_path / "o.json"
    export(log, out)
    s = parse(out.read_bytes())
    for h in {r.horizon for r in s.signals}:
        ranks = sorted(r.rank for r in s.signals if r.horizon == h)
        assert ranks == list(range(1, len(ranks) + 1))
    assert {r.symbol for r in s.signals if r.published} >= {"S10", "S11"}


def test_the_generated_at_must_carry_a_time_zone_and_is_written_as_given(log, tmp_path):
    with pytest.raises(X.ExportRefused):
        X.export_snapshot(log, V.T, tmp_path / "o.json", signing_key(), TEST_KEY_ID, allow_test_keys=True, generated_at=datetime(2027, 1, 9, 4, 30))
    assert not (tmp_path / "o.json").exists()


def test_the_signing_key_with_crlf_or_spaces_loads_and_a_short_or_garbled_one_refuses_without_echo(tmp_path):
    seed = base64.b64encode(b"\x07" * 32)
    for name, content, ok in (("a", seed + b"\r\n", True), ("b", b"  " + seed + b"\n", True), ("c", seed[:-4], False), ("d", b"not base64 !!", False), ("e", b"", False)):
        p = tmp_path / name
        p.write_bytes(content)
        if ok:
            assert X.load_signing_key(p)
        else:
            with pytest.raises(X.ExportRefused) as e:
                X.load_signing_key(p)
            assert content.decode(errors="ignore").strip() not in str(e.value) or not content.strip()


def test_the_cli_refuses_with_exit_2_and_writes_nothing_when_the_key_file_is_missing_or_the_key_id_is_unset(log, tmp_path, monkeypatch):
    import config
    from scripts import export_snapshot as cli
    monkeypatch.delenv("SNAPSHOT_SIGNING_KEY_FILE", raising=False)          # config reads it from the environment; setattr would leave a real attribute behind
    monkeypatch.delenv("SNAPSHOT_KEY_ID", raising=False)          # config reads it from the environment; setattr would leave a real attribute behind
    assert cli.main(["--decision-date", "2027-01-08", "--out", str(tmp_path / "o.json")], log=log) == 2
    assert not (tmp_path / "o.json").exists()


def test_a_date_inside_a_decided_week_that_is_not_the_decision_date_writes_nothing(log, tmp_path):
    for day in ("2027-01-06", "2027-01-07", "2027-01-09", "2027-01-11"):        # Wed, Thu, the Saturday after, the next session
        with pytest.raises(X.ExportRefused):
            X.export_snapshot(log, day, tmp_path / "o.json", signing_key(), TEST_KEY_ID, allow_test_keys=True)
    assert not (tmp_path / "o.json").exists()


def test_a_published_row_below_the_cap_is_kept_and_ranked_after_the_rows_above_it():
    f = V.frame()
    f["published"] = f["symbol"] == "S0"                                          # the lowest percentile is the only published name
    p = X.build_payload(f, V.T, model_version="m", cap=2, q=0.3)
    for h in (20, 60):
        rows = [(r["symbol"], r["rank"], r["published"]) for r in p["signals"] if r["horizon"] == h]
        assert rows == [("S11", 1, False), ("S10", 2, False), ("S0", 3, True)]


def test_a_lone_surrogate_in_a_payload_string_is_refused_not_a_crash():
    doc = json.loads((FIXTURES / "normal_week.json").read_text())
    doc["payload"]["model_version"] = "\ud800"
    with pytest.raises(S.SnapshotRefused):
        parse(json.dumps(doc))


# ---- round 1 (afcafdc): F1, F2, F3 --------------------------------------------------------------------------------------------------------------
def test_the_writer_and_health_refuse_the_published_seed_under_a_production_key_id(log, tmp_path, web):
    with pytest.raises(X.ExportRefused, match="TEST public key"):
        X.export_snapshot(log, V.T, tmp_path / "o.json", signing_key(), "prod-ed25519-2027-01", allow_test_keys=False)
    assert not (tmp_path / "o.json").exists()
    kf = _keys_file(tmp_path, [("prod-ed25519-2027-01", _pub(signing_key()))])
    c = web(signed_bytes(_payload(), key_id="prod-ed25519-2027-01"), keys_path=kf, allow=False)
    assert c.get("/health").json()["snapshot"] == "absent"


@pytest.mark.parametrize("cast", [lambda s: s.astype(int), lambda s: s.astype(float), lambda s: s.astype(object), lambda s: s.map({True: "False", False: ""})])
def test_published_of_any_non_boolean_dtype_is_refused(cast):
    f = V.frame()
    f["published"] = cast(f["published"])
    with pytest.raises(X.ExportRefused, match="boolean"):
        X.build_payload(f, V.T, model_version="m")


def _nan_frame(symbols, published=()):
    f = V.frame()
    f["published"] = f["symbol"].isin(published)
    f.loc[f["symbol"].isin(symbols), "percentile"] = float("nan")
    return f


def test_unscored_rows_leave_before_the_cap_and_ranks_stay_dense():
    p = X.build_payload(_nan_frame({"S11", "S10"}), V.T, model_version="m", cap=2, q=0.3)
    for h in (20, 60):
        assert [(r["symbol"], r["rank"]) for r in p["signals"] if r["horizon"] == h] == [("S9", 1), ("S8", 2)]


def test_an_unscored_unpublished_name_survives_a_log_round_trip_and_is_only_left_out(tmp_path):
    lg = V._log_with(tmp_path, _nan_frame({"S3"}, published={"S11"}))
    out = tmp_path / "o.json"
    export(lg, out)
    s = parse(out.read_bytes())
    assert s.signals and not any(r.symbol == "S3" for r in s.signals)


def test_the_left_out_symbols_are_logged_as_a_warning():
    from loguru import logger
    seen = []
    sink = logger.add(lambda m: seen.append(m), level="WARNING")
    try:
        X.build_payload(_nan_frame({"S3", "S4"}), V.T, model_version="m")
    finally:
        logger.remove(sink)
    assert len(seen) == 2 and all("2 unscored" in m and "S3, S4" in m for m in seen)           # one per horizon


def test_one_horizon_wholly_unscored_refuses_even_when_the_other_is_fine():
    f = V.frame()
    f["published"] = False
    f.loc[f["horizon"] == 60, "percentile"] = float("nan")
    with pytest.raises(X.ExportRefused, match="every candidate is unscored at horizon 60"):
        X.build_payload(f, V.T, model_version="m")


def test_a_published_unscored_row_refuses_the_whole_export(tmp_path):
    out = tmp_path / "o.json"
    with pytest.raises(X.ExportRefused, match="published signal has a NaN"):
        export(V._log_with(tmp_path, _nan_frame({"S3"}, published={"S3"})), out)
    assert not out.exists()


@pytest.mark.parametrize("bad", [float("inf"), float("-inf"), -0.1, 1.01])
def test_an_infinite_or_out_of_range_percentile_is_not_treated_as_unscored(bad):
    f = V.frame()
    f.loc[f["symbol"] == "S3", "percentile"] = bad
    with pytest.raises(X.ExportRefused, match="outside"):
        X.build_payload(f, V.T, model_version="m")


def test_a_percentile_column_of_text_is_refused_not_read_as_unscored():
    f = V.frame()
    f["percentile"] = f["percentile"].astype(str)
    with pytest.raises(X.ExportRefused, match="not numeric"):
        X.build_payload(f, V.T, model_version="m")


def test_an_unscored_name_never_takes_a_free_place_under_the_cap():
    p = X.build_payload(_nan_frame({"S11", "S10"}), V.T, model_version="m", cap=50, q=0.3)
    for h in (20, 60):
        rows = [r for r in p["signals"] if r["horizon"] == h]
        assert len(rows) == 10 and not {"S11", "S10"} & {r["symbol"] for r in rows} and all(0 < r["percentile"] <= 1 for r in rows)
