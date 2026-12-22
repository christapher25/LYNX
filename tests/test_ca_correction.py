"""CA-COMBINED item 5: the correction file and its apply step. Synthetic files only; nothing real is read or written."""
import json

import pandas as pd
import pytest

from scripts import ca_correction as K
from scripts.history_guard import Report, _remove_expected
from scripts.propose_corp_action_reparse import PARSED_FIELDS, default_reparse

COMBINED = "Bonus 1:1/Face Value Split (Sub-Division) - From Rs 10/- Per Share To Rs 2/- Per Share"


def _store(path, symbol, rows):
    out = []
    for ex, subject, factor in rows:
        rec = {"symbol": symbol, "ex_date": pd.Timestamp(ex), "raw_subject": subject, "face_value": "10", "isin": "INE000A01018"}
        rec.update({f: default_reparse(subject, "10").fields.get(f) for f in PARSED_FIELDS})
        rec["adjustment_factor"] = factor
        out.append(rec)
    pd.DataFrame(out).to_parquet(path / f"{symbol}.parquet", index=False)


def _factors(path, symbol):
    return pd.read_parquet(path / f"{symbol}.parquet")["adjustment_factor"].tolist()


def _build(tmp_path, lines, **kw):
    return K.build(lines, tmp_path, rows_before=kw.get("rows_before", lambda s, d: 100), manual=kw.get("manual", {}), additions=kw.get("additions", []))


def test_a_half_factor_is_completed_a_non_equity_one_removed_and_the_old_values_are_recorded(tmp_path):
    _store(tmp_path, "HALF", [("2016-09-08", COMBINED, 0.5)])
    _store(tmp_path, "PREF", [("2025-08-25", "Scheme Of Arrangement - Bonus Ncrps 4:1", 0.2)])
    doc = _build(tmp_path, [("D-11 #1", "HALF", "2016-09-08", 0.1), ("D-11 #65", "PREF", "2025-08-25", 1.0)])
    got = {e["symbol"]: (e["old"]["adjustment_factor"], e["new"]["adjustment_factor"], e["line"]) for e in doc["approved"]}
    assert got == {"HALF": (0.5, pytest.approx(0.1), "D-11 #1"), "PREF": (0.2, None, "D-11 #65")}
    assert doc["approved_by"].startswith("NOT APPROVED")


def test_a_line_the_stored_rows_cannot_reach_refuses_the_whole_build(tmp_path):
    _store(tmp_path, "HALF", [("2016-09-08", COMBINED, 0.5)])
    with pytest.raises(K.Refused, match="HALF"):
        _build(tmp_path, [("D-11 #1", "HALF", "2016-09-08", 0.05)])
    with pytest.raises(K.Refused, match="no stored row"):
        _build(tmp_path, [("D-3 #1", "HALF", "2017-01-01", 0.5)])


def test_a_factor_on_a_symbol_with_no_prices_before_the_date_is_reported_as_no_effect(tmp_path):
    _store(tmp_path, "NEWNAME", [("2012-04-12", COMBINED, 0.5)])
    doc = _build(tmp_path, [("D-11 #2", "NEWNAME", "2012-04-12", 0.1)], rows_before=lambda s, d: 0)
    assert doc["approved"][0]["effect"] == "no effect: no price rows under NEWNAME before 2012-04-12"


def test_apply_keeps_the_originals_adds_the_missing_row_and_a_rerun_changes_nothing(tmp_path):
    actions = tmp_path / "actions"
    actions.mkdir()
    _store(actions, "HALF", [("2016-09-08", COMBINED, 0.5)])
    _store(actions, "CONS", [("2020-01-01", "Dividend - Rs 2 Per Share", None)])
    add = [{"symbol": "CONS", "ex_date": "2026-10-19", "raw_subject": "Consolidation Re 1 To Rs 10 (owner D-3)", "action_type": "split",
            "adjustment_factor": 10.0, "face_value_from": 1.0, "face_value_to": 10.0, "line": "D-3 #24"}]
    doc = K.build([("D-11 #1", "HALF", "2016-09-08", 0.1)], actions, rows_before=lambda s, d: 5, manual={}, additions=add)
    before = (actions / "HALF.parquet").read_bytes()

    dry = K.apply(doc, actions, tmp_path / "backup", dry_run=True)
    assert dry["failed"] == 0 and (actions / "HALF.parquet").read_bytes() == before and not (tmp_path / "backup").exists()

    with pytest.raises(K.Refused, match="approval"):
        K.apply(doc, actions, tmp_path / "backup", dry_run=False)
    doc["approved_by"] = "owner, test"
    first = K.apply(doc, actions, tmp_path / "backup", dry_run=False)
    assert first["failed"] == 0 and first["changed"] == 1 and first["added"] == 1
    assert _factors(actions, "HALF") == [pytest.approx(0.1)] and 10.0 in _factors(actions, "CONS")
    assert (tmp_path / "backup" / "HALF.parquet").read_bytes() == before
    after = (actions / "CONS.parquet").read_bytes()

    again = K.apply(doc, actions, tmp_path / "backup", dry_run=False)
    assert again["failed"] == 0 and again["changed"] == 0 and again["added"] == 0 and (actions / "CONS.parquet").read_bytes() == after
    assert (tmp_path / "backup" / "HALF.parquet").read_bytes() == before          # the backup of the original is never overwritten


def test_the_added_row_quotes_the_announcement_only_and_an_unapproved_file_is_refused_by_the_command(tmp_path, monkeypatch, capsys):
    assert all("approv" not in a["raw_subject"].lower() and "D-3" not in a["raw_subject"] for a in K.ADDITIONS)
    _store(tmp_path, "HALF", [("2016-09-08", COMBINED, 0.5)])
    doc = K.build([("D-11 #1", "HALF", "2016-09-08", 0.1)], tmp_path, rows_before=lambda s, d: 5, manual={}, additions=[])
    listed = tmp_path / "list.json"
    listed.write_text(json.dumps(doc), encoding="utf-8")
    import config
    monkeypatch.setattr(config, "CORPORATE_ACTIONS_DIR", tmp_path)
    assert K.main(["apply", "--approved", str(listed), "--backup-dir", str(tmp_path / "backup")]) == 2
    assert "approval" in capsys.readouterr().out and _factors(tmp_path, "HALF") == [0.5] and not (tmp_path / "backup").exists()


def test_apply_leaves_a_file_alone_when_its_old_value_is_not_what_was_listed(tmp_path):
    _store(tmp_path, "HALF", [("2016-09-08", COMBINED, 0.5)])
    doc = K.build([("D-11 #1", "HALF", "2016-09-08", 0.1)], tmp_path, rows_before=lambda s, d: 5, manual={}, additions=[])
    doc["approved_by"] = "owner, test"
    _store(tmp_path, "HALF", [("2016-09-08", COMBINED, 0.25)])
    got = K.apply(doc, tmp_path, tmp_path / "backup", dry_run=False)
    assert got["failed"] == 1 and _factors(tmp_path, "HALF") == [0.25]


def test_the_guard_accepts_an_expected_row_dated_after_its_cutoff_only_if_the_file_has_it(tmp_path):
    _store(tmp_path, "CONS", [("2020-01-01", "Dividend - Rs 2 Per Share", None), ("2026-10-19", "Consolidation", 10.0)])
    entry = {"symbol": "CONS", "ex_date": pd.Timestamp("2026-10-19"), "action_type": "unknown", "adjustment_factor": 10.0}
    report = Report()
    assert _remove_expected(tmp_path / "CONS.parquet", pd.Timestamp("2026-09-29"), [entry], report) is not None and not report.failures
    report = Report()
    missing = dict(entry, adjustment_factor=5.0)
    assert _remove_expected(tmp_path / "CONS.parquet", pd.Timestamp("2026-09-29"), [missing], report) is None
    assert "expected action not present" in report.failures[0]
