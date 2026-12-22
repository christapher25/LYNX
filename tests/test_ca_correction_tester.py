"""CA-COMBINED item 5 TESTER: what must never write, or never lose the originals. Synthetic files only."""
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
@pytest.mark.xfail(strict=True, reason="TESTER F1: any approved_by not starting with exactly 'NOT APPROVED' counts as approval, also null and empty")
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


@pytest.mark.xfail(strict=True, reason="TESTER F2: a backup cut off by a crash is kept on the rerun and the file is then changed: original lost")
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
