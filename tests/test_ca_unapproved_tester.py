"""CA-COMBINED TESTER: every program in scripts/ that writes corporate actions from an approval file refuses OUR unapproved files.
Synthetic files only."""
import json

import pytest

import config
from scripts import apply_corp_action_correction as correction
from scripts import apply_corp_action_reparse as reparse
from scripts import ca_correction as K
from tests.test_ca_correction import COMBINED, _store


@pytest.fixture
def built(tmp_path, monkeypatch):
    act = tmp_path / "act"
    act.mkdir()
    _store(act, "AAA", [("2016-09-08", COMBINED, 0.5)])
    doc = K.build([("L", "AAA", "2016-09-08", 0.1)], act, rows_before=lambda s, d: 9, manual={}, additions=[])
    path = tmp_path / "ca_correction.json"
    path.write_text(json.dumps(doc))
    monkeypatch.setattr(config, "CORPORATE_ACTIONS_DIR", act)
    monkeypatch.setattr(config, "LOG_DIR", tmp_path / "logs")
    return path, act, (act / "AAA.parquet").read_bytes()


def _code(main, *args, **kw):
    try:
        return main(*args, **kw)
    except SystemExit as exc:
        return exc.code


def test_the_new_apply_refuses_the_unapproved_file(built, tmp_path, monkeypatch):
    path, act, before = built
    from scripts import held_actions_evidence as H
    monkeypatch.setattr(H, "check_out_dir", lambda p: p)
    assert _code(K.main, ["apply", "--approved", str(path), "--backup-dir", str(tmp_path / "bk")]) != 0
    assert (act / "AAA.parquet").read_bytes() == before


def test_the_row_21_apply_refuses_the_unapproved_file(built, tmp_path):
    path, act, before = built
    rc = _code(reparse.main, ["apply", "--approved", str(path), "--summary", str(tmp_path / "summary.json")], actions_dir=act)
    assert (act / "AAA.parquet").read_bytes() == before and rc != 0


@pytest.mark.parametrize("name", ["ca_correction.json", "ca_additions_expected.json"])
def test_the_older_correction_apply_refuses_our_files(built, tmp_path, monkeypatch, name):
    path, act, before = built
    other = tmp_path / "ca_additions_expected.json"
    other.write_text(json.dumps({"history_cutoff": "2026-09-29", "actions": [
        {"symbol": "CCAVENUE", "ex_date": "2026-10-19", "action_type": "split", "adjustment_factor": 10.0}]}))
    monkeypatch.setattr(correction, "run", lambda *a, **k: pytest.fail("the file was accepted"))
    assert _code(correction.main, ["--approved", str(tmp_path / name)]) == 2
    assert (act / "AAA.parquet").read_bytes() == before
