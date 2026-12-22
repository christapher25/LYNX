"""P-EXPORT: the signed schema_version 2 snapshot (docs/contracts/SNAPSHOT_CONTRACT.md): verification before validation in the API, the writer from a
decided forward-log week, the CLI. Synthetic data and tmp dirs only; the TEST key (seed 0x01) only."""
import base64
import copy
import hashlib
import json
import os
import shutil
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from loguru import logger
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).parent))
import api.main as api_main  # noqa: E402
import config  # noqa: E402
from api import snapshot as S  # noqa: E402
from api.disclaimer import DISCLAIMER  # noqa: E402
from scripts import export_snapshot as cli  # noqa: E402
from snapshot_v2_support import FIXTURES, TEST_KEY_ID, TEST_KEYS_FILE, signed_bytes, signed_doc, test_key  # noqa: E402
from vanta import forward_log as fl  # noqa: E402
from vanta import snapshot_export as X  # noqa: E402

KEYS = S.load_trusted_keys(TEST_KEYS_FILE)
NAMES = ["normal_week", "zero_publish_week", "stale_data"]
IST = fl.IST
TOKEN = "pro-token-0123456789abcdefghijklmnopqrstuvw"


def fixture(name):
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def parse(raw, keys=KEYS, allow=True):
    return S.parse_snapshot(raw, keys, allow)


# ------------------------------------------------------------------------------------------------ the committed fixtures
@pytest.mark.parametrize("name", NAMES)
def test_each_fixture_verifies_and_validates(name):
    s = parse((FIXTURES / f"{name}.json").read_bytes())
    assert s.schema_version == 2 and s.data_through == s.decision_date and s.disclaimer == DISCLAIMER


def test_fixture_facts_match_the_contract():
    n, z = parse((FIXTURES / "normal_week.json").read_bytes()), parse((FIXTURES / "zero_publish_week.json").read_bytes())
    assert str(n.decision_date) == "2027-01-08" and sum(r.published for r in n.signals if r.horizon == 20) == 2 and sum(r.published for r in n.signals if r.horizon == 60) == 1
    assert len(z.signals) == len(n.signals) and not any(r.published for r in z.signals)


@pytest.mark.parametrize("name", NAMES)
def test_one_changed_byte_in_the_payload_fails(name):
    d = fixture(name)
    d["payload"]["model_version"] = d["payload"]["model_version"] + "x"
    with pytest.raises(S.SnapshotRefused, match="signature"):
        parse(json.dumps(d).encode())


def test_every_single_payload_field_is_covered_by_the_signature():
    d = fixture("normal_week")
    for k in d["payload"]:
        t = copy.deepcopy(d)
        v = t["payload"][k]
        t["payload"][k] = (v + 1) if isinstance(v, int) else (v + "x" if isinstance(v, str) else v)
        if t["payload"][k] == v:
            continue
        with pytest.raises(S.SnapshotRefused):
            parse(json.dumps(t).encode())


def test_a_swapped_key_id_fails():
    d = fixture("normal_week")
    d["signature"]["key_id"] = "prod-ed25519-2027-01"
    with pytest.raises(S.SnapshotRefused, match="unknown key_id"):
        parse(json.dumps(d).encode())
    other = Ed25519PrivateKey.generate().public_key()
    keys = {**KEYS, "prod-1": other.public_bytes_raw()}
    d["signature"]["key_id"] = "prod-1"
    with pytest.raises(S.SnapshotRefused, match="signature"):
        parse(json.dumps(d).encode(), keys)


def test_a_test_key_is_refused_outside_test_mode():
    raw = (FIXTURES / "normal_week.json").read_bytes()
    with pytest.raises(S.SnapshotRefused, match="TEST-"):
        parse(raw, allow=False)
    assert S.ALLOW_TEST_KEYS is False or os.environ.get("PYTEST_CURRENT_TEST")      # the module default is off; only conftest turns it on for tests/api


def test_the_published_test_public_key_is_the_one_in_the_fixture():
    assert S.TEST_PUBLIC_KEY == KEYS[TEST_KEY_ID] == test_key().public_key().public_bytes_raw()


def test_the_test_public_key_under_another_id_is_refused_outside_test_mode():
    payload = fixture("normal_week")["payload"]
    keys = {"prod-ed25519-2027-01": test_key().public_key().public_bytes_raw()}
    raw = signed_bytes(payload, key_id="prod-ed25519-2027-01")
    with pytest.raises(S.SnapshotRefused, match="TEST"):
        parse(raw, keys, allow=False)
    assert parse(raw, keys, allow=True).schema_version == 2


def test_a_disclaimer_that_differs_by_one_character_fails():
    p = fixture("normal_week")["payload"]
    for bad in (DISCLAIMER[:-1], DISCLAIMER + ".", DISCLAIMER.replace("Not", "not", 1), DISCLAIMER + " ", ""):
        with pytest.raises(S.SnapshotRefused, match="disclaimer"):
            parse(signed_bytes({**p, "disclaimer": bad}))


@pytest.mark.parametrize("where", ["payload", "gate", "row", "signature"])
def test_an_extra_field_at_any_level_fails(where):
    d = fixture("normal_week")
    if where == "signature":
        d["signature"]["extra"] = "x"
        raw = json.dumps(d).encode()
    else:
        {"payload": lambda: d["payload"].update(extra=1), "gate": lambda: d["payload"]["gate"].update(extra=1),
         "row": lambda: d["payload"]["signals"][0].update(stop=95.0)}[where]()
        raw = signed_bytes(d["payload"])
    with pytest.raises(S.SnapshotRefused):
        parse(raw)
    d2 = fixture("normal_week")
    d2["extra"] = 1
    with pytest.raises(S.SnapshotRefused):
        parse(json.dumps(d2).encode())


def test_data_through_not_equal_to_decision_date_fails():
    p = fixture("normal_week")["payload"]
    with pytest.raises(S.SnapshotRefused, match="data_through"):
        parse(signed_bytes({**p, "data_through": "2027-01-07"}))


@pytest.mark.parametrize("mut", [lambda d: d.update(schema_version=1), lambda d: d.pop("data_through"), lambda d: d.pop("disclaimer"),
                                 lambda d: d.update(generated_at_utc="2027-01-09T04:30:00")])
def test_v1_shapes_and_missing_or_naive_fields_fail(mut):
    p = fixture("normal_week")["payload"]
    mut(p)
    with pytest.raises(S.SnapshotRefused):
        parse(signed_bytes(p))


def test_an_unsigned_or_wrongly_shaped_file_fails():
    p = fixture("normal_week")["payload"]
    for raw in (json.dumps(p).encode(), json.dumps({"payload": p}).encode(), b"[]", b"not json", b'{"payload": 1, "signature": {}}',
                json.dumps({"payload": p, "signature": {"alg": "RS256", "key_id": TEST_KEY_ID, "sig": "AA=="}}).encode(),
                json.dumps({"payload": p, "signature": {"alg": "Ed25519", "key_id": TEST_KEY_ID, "sig": "not base64!!"}}).encode(),
                json.dumps({"payload": p, "signature": {"alg": "Ed25519", "key_id": TEST_KEY_ID, "sig": base64.b64encode(b"x" * 63).decode()}}).encode()):
        with pytest.raises(S.SnapshotRefused):
            parse(raw)


def test_signature_is_checked_before_validation_so_an_unsigned_bad_payload_reports_the_signature():
    p = fixture("normal_week")["payload"]
    p["disclaimer"] = "tampered"
    d = {"payload": p, "signature": fixture("normal_week")["signature"]}
    with pytest.raises(S.SnapshotRefused, match="signature"):
        parse(json.dumps(d).encode())                                       # validation alone would have said "disclaimer"


def test_canonical_bytes_are_sorted_compact_utf8_and_refuse_nan():
    assert S.canonical_bytes({"b": 1, "a": [1.5, "é"]}) == '{"a":[1.5,"é"],"b":1}'.encode("utf-8")
    with pytest.raises(ValueError):
        S.canonical_bytes({"a": float("nan")})


def test_trusted_keys_file_shapes(tmp_path):
    k = KEYS[TEST_KEY_ID]
    b64 = base64.b64encode(k).decode()
    many = tmp_path / "k.json"
    many.write_text(json.dumps({"keys": [{"key_id": "a", "alg": "Ed25519", "public_key_b64": b64}, {"key_id": "b", "alg": "RSA", "public_key_b64": b64}]}))
    assert set(S.load_trusted_keys(many)) == {"a"}
    for bad in (None, tmp_path / "missing.json"):
        assert S.load_trusted_keys(bad) == {}
    many.write_text("{ not json")
    assert S.load_trusted_keys(many) == {}


# ------------------------------------------------------------------------------------------------ the API serves v2
@pytest.fixture
def web(tmp_path, monkeypatch):
    tok = tmp_path / "tokens.json"
    tok.write_text(json.dumps({hashlib.sha256(TOKEN.encode()).hexdigest(): "pro"}))
    snap = tmp_path / "latest.json"

    def make(raw=None, name="normal_week", today=date(2027, 1, 9), keys_path=TEST_KEYS_FILE, allow=True):
        if raw is None:
            shutil.copy(FIXTURES / f"{name}.json", snap)
        else:
            snap.write_bytes(raw)
        monkeypatch.setattr(api_main, "_today", lambda: today)
        return TestClient(api_main.create_app(snapshot_path=snap, token_hashes_path=tok, allowed_origins=[], trusted_keys_path=keys_path, allow_test_keys=allow))
    make.path = snap
    return make


def get(c):
    return c.get("/v1/pro/signals", headers={"Authorization": f"Bearer {TOKEN}"})


def test_the_api_serves_each_fixture_with_the_stale_flag_from_a_fixed_clock(web):
    r = get(web())
    assert r.status_code == 200 and r.json()["stale"] is False and len(r.json()["signals"]) == 3 and r.json()["decision_date"] == "2027-01-08"
    assert all(s["disclaimer"] == DISCLAIMER for s in r.json()["signals"])
    z = get(web(name="zero_publish_week"))
    assert z.status_code == 200 and z.json()["signals"] == []                              # valid file, nothing published: not a 503
    st = get(web(name="stale_data", today=date(2027, 1, 4)))
    assert st.status_code == 200 and st.json()["stale"] is True
    assert get(web(name="stale_data", today=date(2027, 1, 3))).json()["stale"] is False    # 10 days is not yet stale


def test_a_flipped_byte_an_unknown_key_and_a_test_key_in_production_all_give_503(web):
    raw = bytearray((FIXTURES / "normal_week.json").read_bytes())
    raw[raw.index(b"m4-b1") + 3] ^= 0x01
    for r in (get(web(bytes(raw))), get(web(allow=False)), get(web(keys_path=None)), get(web(keys_path=Path("missing.json")))):
        assert r.status_code == 503 and r.json() == {"detail": "no valid snapshot"}


def test_a_v1_file_or_an_unsigned_file_is_never_served(web):
    d = json.loads((Path(__file__).parent / "api" / "fixtures" / "snapshot_ok.json").read_text())["payload"]
    v1 = {k: v for k, v in d.items() if k not in ("data_through", "disclaimer")}
    v1["schema_version"] = 1
    for raw in (json.dumps(v1).encode(), json.dumps(d).encode(), signed_bytes(v1)):
        r = get(web(raw))
        assert r.status_code == 503 and "AAA" not in r.text


def test_health_says_present_only_for_a_verified_file(web):
    assert web().get("/health").json()["snapshot"] == "present"
    assert web(b"{}").get("/health").json()["snapshot"] == "absent"


# ------------------------------------------------------------------------------------------------ the writer
SYMS = [f"S{i}" for i in range(12)]
T = pd.Timestamp("2027-01-08")
NEXT = pd.Timestamp("2027-01-11")


class Clock:
    def __call__(self):
        return datetime(2027, 1, 9, 12, 0, tzinfo=IST)


def frame(week=T, pct=None):
    rows = []
    for h in fl.HORIZONS:
        for r in fl.RUNS:
            for arm in fl.ARMS:
                for i, s in enumerate(SYMS):
                    p = (i + 1) / 12 if pct is None else pct(h, r, arm, i)
                    rows.append(dict(decision_date=week, symbol=s, horizon=h, run=r, arm=arm, score=float(i), percentile=p, p_value=0.1, published=(i >= 10 and arm != "c"),
                                     abstained=False, age_only_fallback=False, state_missing=False, n_calibration=100, effective_n=50.0))
    return pd.DataFrame(rows)


@pytest.fixture
def log(tmp_path):
    lg = fl.ForwardLog(tmp_path / "forward", clock=Clock(), commit="c0ffee")
    lg.append_decision(T, frame(), NEXT, model_hash="m" * 64, calibration_hash="c" * 64)
    return lg


def tree_hash(root):
    h = hashlib.sha256()
    for p in sorted(Path(root).rglob("*")):
        h.update(str(p.relative_to(root)).encode())
        if p.is_file():
            h.update(p.read_bytes())
    return h.hexdigest()


def export(log, out, **kw):
    kw.setdefault("allow_test_keys", True)
    return X.export_snapshot(log, T, out, test_key(), TEST_KEY_ID, generated_at=datetime(2027, 1, 9, 4, 30, tzinfo=timezone.utc), **kw)


def test_export_then_the_api_round_trips_byte_for_byte(log, tmp_path, web):
    out = tmp_path / "out" / "latest.json"
    export(log, out)
    raw = out.read_bytes()
    doc = json.loads(raw)
    s = parse(raw)
    assert S.canonical_bytes(doc["payload"]) == S.canonical_bytes(json.loads(S.canonical_bytes(doc["payload"])))          # floats and text survive a round trip
    assert [r["percentile"] for r in doc["payload"]["signals"]] == [r.percentile for r in s.signals]
    r = get(web(raw))
    assert r.status_code == 200
    served = {(x["symbol"], x["horizon"]): x for x in r.json()["signals"]}
    want = {(x.symbol, x.horizon): x for x in s.signals if x.published}
    assert set(served) == set(want) and all(served[k]["percentile"] == want[k].percentile and served[k]["rank"] == want[k].rank for k in want)
    assert export_twice_equal(log, tmp_path)


def export_twice_equal(log, tmp_path):
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    export(log, a)
    export(log, b)
    return a.read_bytes() == b.read_bytes()                                   # deterministic: Ed25519 signatures are


def test_rows_ranks_rules_and_selection(log, tmp_path):
    s = parse(export(log, tmp_path / "s.json").read_bytes())
    assert s.gate.arm == "a" and s.horizons == [20, 60] and s.model_version == "forward-" + "m" * 8 and s.source == "forward_log"
    for h in (20, 60):
        rows = sorted((r for r in s.signals if r.horizon == h), key=lambda r: r.rank)
        assert [r.rank for r in rows] == list(range(1, len(rows) + 1))
        assert all(a.percentile >= b.percentile for a, b in zip(rows, rows[1:]))
        assert all(r.entry_rule == "next session open" and r.exit_rule == f"close of session {h} after entry" for r in rows)
        assert len(rows) == 10 and [r.symbol for r in rows[:2]] == ["S11", "S10"] and sum(r.published for r in rows) == 2     # top cap=10; both published rows are in it


def test_published_rows_below_the_cap_are_still_included(tmp_path):
    lg = fl.ForwardLog(tmp_path / "f", clock=Clock(), commit="c0ffee")
    f = frame()
    f.loc[(f.symbol == "S0") & (f.arm == "a"), "published"] = True              # the lowest-percentile symbol is published
    lg.append_decision(T, f, NEXT, model_hash="m" * 64, calibration_hash="c" * 64)
    s = parse(export(lg, tmp_path / "s.json").read_bytes())
    assert sum(r.horizon == 20 for r in s.signals) == 11 and any(r.symbol == "S0" and r.published and r.rank == 11 for r in s.signals if r.horizon == 20)


def test_the_writer_does_not_touch_the_forward_log(log, tmp_path):
    before = tree_hash(log.root)
    export(log, tmp_path / "s.json")
    assert tree_hash(log.root) == before


def test_refusals_write_nothing(log, tmp_path):
    out = tmp_path / "s.json"
    with pytest.raises(X.ExportRefused, match="data_through"):
        export(log, out, data_through="2027-01-07")
    with pytest.raises(X.ExportRefused, match="no decision"):
        X.export_snapshot(log, pd.Timestamp("2027-01-15"), out, test_key(), TEST_KEY_ID, allow_test_keys=True)
    with pytest.raises(X.ExportRefused, match="TEST-"):
        export(log, out, allow_test_keys=False)
    with pytest.raises(X.ExportRefused):
        X.export_snapshot(log, T, out, test_key(), "", allow_test_keys=True)
    with pytest.raises(X.ExportRefused, match="no rows"):
        export(log, out, arm="zzz")
    assert not out.exists() and not list(tmp_path.glob("*.tmp"))


def _log_with(tmp_path, f):
    lg = fl.ForwardLog(tmp_path / "f", clock=Clock(), commit="c0ffee")
    lg.append_decision(T, f, NEXT, model_hash="m" * 64, calibration_hash="c" * 64)
    return lg


def nan_at(*cells):
    return lambda h, r, a, i: np.nan if (h, r, a, i) in cells else (i + 1) / 12


def test_an_unscored_unpublished_candidate_is_left_out_before_ranking_and_logged(tmp_path):
    out = tmp_path / "s.json"
    seen = []
    sink = logger.add(lambda m: seen.append(str(m)), level="WARNING")
    try:
        export(_log_with(tmp_path, frame(pct=nan_at((20, 0, "a", 9)))), out)
    finally:
        logger.remove(sink)
    rows = sorted((r for r in parse(out.read_bytes()).signals if r.horizon == 20), key=lambda r: r.rank)
    assert [r.symbol for r in rows] == ["S11", "S10", "S8", "S7", "S6", "S5", "S4", "S3", "S2", "S1"]      # left out before rank and cap: S1 moves up
    assert [r.rank for r in rows] == list(range(1, 11))
    assert any("horizon 20" in m and "1 " in m and "S9" in m for m in seen)


def test_an_unscored_published_candidate_refuses_with_nothing_written(tmp_path):
    out = tmp_path / "s.json"
    with pytest.raises(X.ExportRefused, match="published"):
        export(_log_with(tmp_path, frame(pct=nan_at((20, 0, "a", 11)))), out)
    assert not out.exists()


def test_a_horizon_with_every_candidate_unscored_refuses(tmp_path):
    f = frame()
    f.loc[f["horizon"] == 60, ["percentile", "published"]] = [np.nan, False]
    with pytest.raises(X.ExportRefused, match="unscored"):
        X.build_payload(f, T, model_version="m")


@pytest.mark.parametrize("bad", ["n/a", "0.5", None, np.inf, -0.1])
def test_bad_text_or_infinite_percentiles_refuse_and_are_never_called_unscored(bad):
    f = frame()
    f["percentile"] = f["percentile"].astype(object) if isinstance(bad, str) or bad is None else f["percentile"]
    f.loc[f["symbol"] == "S3", "percentile"] = bad
    with pytest.raises(X.ExportRefused, match="percentile"):
        X.build_payload(f, T, model_version="m")


@pytest.mark.parametrize("cast", [lambda b: "True" if b else "False", int, float])
def test_a_published_column_that_is_not_boolean_refuses(cast):
    f = frame()
    f["published"] = f["published"].map(cast)
    with pytest.raises(X.ExportRefused, match="boolean"):
        X.build_payload(f, T, model_version="m")


def test_a_percentile_outside_zero_one_refuses(tmp_path):
    with pytest.raises(X.ExportRefused):
        export(_log_with(tmp_path, frame(pct=lambda h, r, a, i: 1.5 if i == 0 else 0.5)), tmp_path / "s.json")


def test_a_duplicate_symbol_horizon_refuses(tmp_path):
    f = frame()
    dup = f[(f.arm == "a") & (f.run == 0) & (f.horizon == 20) & (f.symbol == "S3")]
    with pytest.raises(X.ExportRefused, match="duplicate"):
        export(_log_with(tmp_path, pd.concat([f, dup], ignore_index=True)), tmp_path / "s.json")


def test_a_missing_key_column_refuses(tmp_path):
    lg = _log_with(tmp_path, frame())
    real = lg.read_decision
    lg.read_decision = lambda w: real(w).drop(columns=["percentile"])
    with pytest.raises(X.ExportRefused, match="lacks columns"):
        export(lg, tmp_path / "s.json")


def test_a_crash_between_the_temp_write_and_the_rename_leaves_the_old_file_served(log, tmp_path, monkeypatch):
    out = tmp_path / "latest.json"
    export(log, out)
    old = out.read_bytes()
    monkeypatch.setattr(os, "replace", lambda *a, **k: (_ for _ in ()).throw(OSError("crash")))
    with pytest.raises(OSError):
        export(log, out, arm="b")
    assert out.read_bytes() == old and parse(old) and not list(tmp_path.glob("*.tmp"))


def test_the_writer_writes_a_temp_file_in_the_same_folder_then_renames(log, tmp_path, monkeypatch):
    seen = []
    real = os.replace
    monkeypatch.setattr(os, "replace", lambda a, b: (seen.append((Path(a), Path(b), Path(a).exists())), real(a, b))[1])
    out = tmp_path / "latest.json"
    export(log, out)
    (a, b, existed), = seen
    assert a.parent == b.parent == tmp_path and a != b and existed and b == out


def test_the_signing_key_file_is_read_without_leaking_and_bad_ones_refuse(tmp_path):
    good = tmp_path / "k"
    good.write_bytes(base64.b64encode(b"\x01" * 32))
    assert X.public_key_bytes(X.load_signing_key(good)) == KEYS[TEST_KEY_ID]
    bad = tmp_path / "bad"
    bad.write_bytes(b"super-secret-garbage!!")
    for p in (None, tmp_path / "missing", bad):
        with pytest.raises(X.ExportRefused) as e:
            X.load_signing_key(p)
        assert "super-secret" not in str(e.value)


def test_the_signing_key_path_must_be_outside_the_repository_and_has_no_default(monkeypatch, tmp_path):
    monkeypatch.delenv("SNAPSHOT_SIGNING_KEY_FILE", raising=False)
    assert config.SNAPSHOT_SIGNING_KEY_FILE is None and config.SNAPSHOT_TRUSTED_KEYS_PATH is None and config.SNAPSHOT_KEY_ID is None
    monkeypatch.setenv("SNAPSHOT_SIGNING_KEY_FILE", str(Path(config.PROJECT_ROOT) / "secrets" / "k"))
    with pytest.raises(RuntimeError, match="SNAPSHOT_SIGNING_KEY_FILE"):
        config.SNAPSHOT_SIGNING_KEY_FILE
    monkeypatch.setenv("SNAPSHOT_SIGNING_KEY_FILE", str(tmp_path / "k"))
    assert config.SNAPSHOT_SIGNING_KEY_FILE == tmp_path / "k"


# ------------------------------------------------------------------------------------------------ the CLI
def test_the_cli_exports_and_refuses_without_a_key(log, tmp_path, monkeypatch):
    keyfile = tmp_path / "key"
    keyfile.write_bytes(base64.b64encode(b"\x02" * 32))                          # synthetic, not the published TEST seed
    public = Ed25519PrivateKey.from_private_bytes(b"\x02" * 32).public_key().public_bytes_raw()
    out = tmp_path / "latest.json"
    for name, val in (("SNAPSHOT_SIGNING_KEY_FILE", None), ("SNAPSHOT_KEY_ID", None)):
        monkeypatch.delenv(name, raising=False)
    assert cli.main(["--decision-date", "2027-01-08", "--out", str(out)], log=log) == 2 and not out.exists()
    monkeypatch.setenv("SNAPSHOT_SIGNING_KEY_FILE", str(keyfile))
    assert cli.main(["--decision-date", "2027-01-08", "--out", str(out)], log=log) == 2 and not out.exists()      # no key id
    monkeypatch.setenv("SNAPSHOT_KEY_ID", "prod-ed25519-2027-01")
    assert cli.main(["--decision-date", "2027-01-08", "--out", str(out)], log=log) == 0
    with pytest.raises(S.SnapshotRefused, match="unknown key_id"):
        parse(out.read_bytes())                                               # a real key id that the test key file does not list
    assert parse(out.read_bytes(), {"prod-ed25519-2027-01": public}, allow=False).decision_date == date(2027, 1, 8)
    monkeypatch.setenv("SNAPSHOT_KEY_ID", TEST_KEY_ID)
    assert cli.main(["--decision-date", "2027-01-08", "--out", str(out)], log=log) == 2                              # TEST- key outside tests
    monkeypatch.setenv("SNAPSHOT_KEY_ID", "prod-ed25519-2027-01")
    keyfile.write_bytes(base64.b64encode(b"\x01" * 32))                                                             # the published TEST seed
    before = out.read_bytes()
    assert cli.main(["--decision-date", "2027-01-08", "--out", str(out)], log=log) == 2 and out.read_bytes() == before


def test_the_cli_source_has_no_print_and_the_module_no_decision_logic():
    for f in ("scripts/export_snapshot.py", "vanta/snapshot_export.py"):
        src = (Path(config.PROJECT_ROOT) / f).read_text(encoding="utf-8")
        assert "print(" not in src
    assert ".append_" not in (Path(config.PROJECT_ROOT) / "vanta" / "snapshot_export.py").read_text(encoding="utf-8")       # no forward-log write method is called
