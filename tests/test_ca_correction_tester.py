"""CA-COMBINED item 5 TESTER: what must never write, or never lose the originals. Synthetic files only."""
import json
import shutil
from pathlib import Path

import pandas as pd
import pytest

from scripts import ca_correction as K
from scripts.history_guard import Report, _remove_expected
from tests.test_ca_correction import COMBINED, _factors, _store


def _approve(doc):
    """The owner's yes: the approval record where the module has one (after F1), else the old free text."""
    if hasattr(K, "approve"):
        K.approve(doc, "OWNER APPROVED 2026-12-22 synthetic test")
    else:
        doc["approved_by"] = "owner"


def _doc(tmp_path, names=("AAA",)):
    act = tmp_path / "act"
    act.mkdir()
    for s in names:
        _store(act, s, [("2016-09-08", COMBINED, 0.5)])
    return act, K.build([(f"L {s}", s, "2016-09-08", 0.1) for s in names], act, rows_before=lambda s, d: 9, manual={}, additions=[])


@pytest.mark.parametrize("value", [None, "", "  NOT APPROVED", "not approved yet", False])
def test_a_missing_or_empty_approval_writes_nothing(tmp_path, value):
    act, doc = _doc(tmp_path)
    doc["approved_by"] = value
    with pytest.raises(K.Refused):
        K.apply(doc, act, tmp_path / "bk", False)
    assert _factors(act, "AAA") == [0.5]


def test_a_dry_run_and_an_unapproved_file_write_nothing(tmp_path):
    act, doc = _doc(tmp_path)
    before = (act / "AAA.parquet").read_bytes()
    assert K.apply(doc, act, tmp_path / "bk", True)["changed"] == 1
    with pytest.raises(K.Refused):
        K.apply(doc, act, tmp_path / "bk", False)
    assert (act / "AAA.parquet").read_bytes() == before and not (tmp_path / "bk").exists()


def test_a_row_that_no_longer_holds_the_old_value_is_left_alone_and_a_second_run_changes_nothing(tmp_path):
    act, doc = _doc(tmp_path, ("AAA", "BBB"))
    _store(act, "BBB", [("2016-09-08", COMBINED, 0.25)])
    _approve(doc)
    first = K.apply(doc, act, tmp_path / "bk", False)
    assert first["failed"] == 1 and first["changed"] == 1 and _factors(act, "BBB") == [0.25]
    again = K.apply(doc, act, tmp_path / "bk", False)
    assert again["changed"] == 0 and again["already"] == 1 and _factors(act, "AAA") == pytest.approx([0.1])
    assert pd.read_parquet(tmp_path / "bk" / "AAA.parquet")["adjustment_factor"].tolist() == [0.5]     # the original stays the original


def test_a_crash_during_the_backup_never_loses_the_original(tmp_path, monkeypatch):
    act, doc = _doc(tmp_path)
    _approve(doc)
    real = shutil.copy2

    def half(src, dst):
        Path(dst).write_bytes(Path(src).read_bytes()[:100])
        raise KeyboardInterrupt

    monkeypatch.setattr(K.shutil, "copy2", half)
    with pytest.raises(KeyboardInterrupt):
        K.apply(doc, act, tmp_path / "bk", False)
    monkeypatch.setattr(K.shutil, "copy2", real)
    K.apply(doc, act, tmp_path / "bk", False)
    assert pd.read_parquet(tmp_path / "bk" / "AAA.parquet")["adjustment_factor"].tolist() == [0.5]


@pytest.mark.parametrize("ex, factor, ok", [("2026-10-19", 10.0, True), ("2026-10-19", 5.0, False), ("2026-10-20", 10.0, False)])
def test_the_guard_accepts_a_later_addition_only_with_that_date_and_factor(tmp_path, ex, factor, ok):
    path = tmp_path / "AAA.parquet"
    pd.DataFrame([{"ex_date": pd.Timestamp("2016-09-08"), "action_type": "split", "adjustment_factor": 0.5, "raw_subject": "a"},
                  {"ex_date": pd.Timestamp("2026-10-19"), "action_type": "split", "adjustment_factor": 10.0, "raw_subject": "b"}]).to_parquet(path, index=False)
    entry = {"symbol": "AAA", "ex_date": pd.Timestamp(ex), "action_type": "split", "adjustment_factor": factor}
    report = Report()
    unit = _remove_expected(path, pd.Timestamp("2026-01-01"), [entry], report)
    assert (not report.failures) == ok and (unit is not None) == ok


def test_the_guard_still_sees_a_changed_history_row_beside_an_accepted_addition(tmp_path):
    path = tmp_path / "AAA.parquet"
    rows = [{"ex_date": pd.Timestamp("2016-09-08"), "action_type": "split", "adjustment_factor": 0.5, "raw_subject": "a"},
            {"ex_date": pd.Timestamp("2026-10-19"), "action_type": "split", "adjustment_factor": 10.0, "raw_subject": "b"}]
    entry = [{"symbol": "AAA", "ex_date": pd.Timestamp("2026-10-19"), "action_type": "split", "adjustment_factor": 10.0}]
    pd.DataFrame(rows).to_parquet(path, index=False)
    before = _remove_expected(path, pd.Timestamp("2026-01-01"), entry, Report())
    rows[0]["adjustment_factor"] = 0.4
    pd.DataFrame(rows).to_parquet(path, index=False)
    assert _remove_expected(path, pd.Timestamp("2026-01-01"), entry, Report()) != before


# ---- 7aa6303: the approval record, the backup, the skip ------------------------------------------------------------------------------
RECORD = "OWNER APPROVED 2026-12-22 synthetic test"


def _change(doc, what):
    row = doc["approved"][0]
    if what == "new factor":
        row["new"]["adjustment_factor"] = 0.01
    elif what == "old factor":
        row["old"]["adjustment_factor"] = 0.25
    elif what == "row removed":
        doc["approved"].pop()
    elif what == "row added":
        doc["added"].append({"symbol": "AAA", "ex_date": "2027-01-01", "adjustment_factor": 0.1})
    elif what == "cutoff":
        doc["history_cutoff"] = "2000-01-01"
    elif what == "no hash":
        del doc["approved_rows_sha256"]
    elif what == "no record":
        del doc["approved_by"]


@pytest.mark.parametrize("what", ["new factor", "old factor", "row removed", "row added", "cutoff", "no hash", "no record"])
def test_a_file_changed_after_the_approval_writes_nothing(tmp_path, what):
    act, doc = _doc(tmp_path, ("AAA", "BBB"))
    K.approve(doc, RECORD)
    _change(doc, what)
    with pytest.raises(K.Refused):
        K.apply(doc, act, tmp_path / "bk", False)
    assert _factors(act, "AAA") == [0.5] and _factors(act, "BBB") == [0.5] and not (tmp_path / "bk").exists()


@pytest.mark.parametrize("record", ["owner approved 2026-12-22 yes", "OWNER APPROVED", "OWNER APPROVED 2026-12-22", "OWNER APPROVED 2026-12-22   ",
                                    "OWNER APPROVED 2026-13-01 yes", "OWNER APPROVED 22-12-2026 yes", "NOT OWNER APPROVED 2026-12-22 yes",
                                    "OWNER APPROVED 2026-12-22\nyes", True, 1, ["OWNER APPROVED 2026-12-22 yes"]])
def test_an_odd_approval_text_is_not_an_approval(tmp_path, record):
    act, doc = _doc(tmp_path)
    with pytest.raises(K.Refused):
        K.approve(doc, record)
    doc["approved_by"], doc["approved_rows_sha256"] = record, K.rows_sha256(doc)        # written by hand, past approve()
    with pytest.raises(K.Refused):
        K.apply(doc, act, tmp_path / "bk", False)
    assert _factors(act, "AAA") == [0.5]


def test_the_approval_survives_the_file_round_trip_the_commands_make(tmp_path):
    act, doc = _doc(tmp_path)
    again = json.loads(json.dumps(K.approve(json.loads(json.dumps(doc, indent=1)), RECORD), indent=1))
    assert K.apply(again, act, tmp_path / "bk", False)["changed"] == 1


@pytest.mark.parametrize("damage", [lambda b: b[:100], lambda b: b"", lambda b: b + b"x"])
def test_a_damaged_backup_stops_that_symbol_and_is_not_replaced(tmp_path, damage):
    act, doc = _doc(tmp_path, ("AAA", "BBB"))
    _approve(doc)
    K.apply(doc, act, tmp_path / "bk", False)
    _store(act, "AAA", [("2016-09-08", COMBINED, 0.5)])
    broken = damage((tmp_path / "bk" / "AAA.parquet").read_bytes())
    (tmp_path / "bk" / "AAA.parquet").write_bytes(broken)
    result = K.apply(doc, act, tmp_path / "bk", False)
    assert result["failed"] == 1 and result["already"] == 1 and _factors(act, "AAA") == [0.5]
    assert (tmp_path / "bk" / "AAA.parquet").read_bytes() == broken


@pytest.mark.parametrize("where", ["before the rename", "after the rename"])
def test_a_crash_inside_the_backup_step_loses_nothing(tmp_path, monkeypatch, where):
    act, doc = _doc(tmp_path)
    _approve(doc)
    real = K.os.replace

    def stop(src, dst):
        if where == "after the rename":
            real(src, dst)
        raise KeyboardInterrupt

    monkeypatch.setattr(K.os, "replace", stop)
    with pytest.raises(KeyboardInterrupt):
        K.apply(doc, act, tmp_path / "bk", False)
    assert _factors(act, "AAA") == [0.5]
    monkeypatch.setattr(K.os, "replace", real)
    assert K.apply(doc, act, tmp_path / "bk", False)["changed"] == 1
    assert pd.read_parquet(tmp_path / "bk" / "AAA.parquet")["adjustment_factor"].tolist() == [0.5]
    assert "AAA.parquet" in (tmp_path / "bk" / "originals.sha256").read_text()


@pytest.mark.parametrize("skip", ["aaa:2020-01-01", "AAA:2020-01-02", "AAA", ""])
def test_a_skip_that_matches_no_line_is_refused_and_a_matching_one_leaves_it_out(skip):
    held = pd.DataFrame([{"section": "A", "symbol": "AAA", "stated_factor": 0.5, "ex_date": "2020-01-01", "measured_on": "2020-01-01"}])
    none = pd.DataFrame(columns=["symbol", "group", "ex_date", "stated_factor"])
    with pytest.raises(K.Refused):
        K.select(held, none, [skip], [])
    assert K.select(held, none, ["AAA:2020-01-01"], [])[0] == []


def test_a_broken_backup_that_no_list_knows_is_not_trusted(tmp_path):
    act, doc = _doc(tmp_path)
    _approve(doc)
    (tmp_path / "bk").mkdir()
    (tmp_path / "bk" / "AAA.parquet").write_bytes((act / "AAA.parquet").read_bytes()[:100])
    assert K.apply(doc, act, tmp_path / "bk", False)["failed"] == 1 and _factors(act, "AAA") == [0.5]


def test_a_readable_backup_that_differs_from_its_listed_hash_is_not_trusted(tmp_path):
    act, doc = _doc(tmp_path)
    _approve(doc)
    K.apply(doc, act, tmp_path / "bk", False)
    _store(act, "AAA", [("2016-09-08", COMBINED, 0.5)])
    _store(tmp_path / "bk", "AAA", [("2016-09-08", COMBINED, 0.3)])
    assert K.apply(doc, act, tmp_path / "bk", False)["failed"] == 1 and _factors(act, "AAA") == [0.5]
