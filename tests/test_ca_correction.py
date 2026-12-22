"""CA-COMBINED item 5: the correction file and its apply step. Synthetic files only; nothing real is read or written."""
import json

import pandas as pd
import pytest

from scripts import ca_correction as K
from scripts.history_guard import Report, _remove_expected
from scripts.propose_corp_action_reparse import PARSED_FIELDS, default_reparse

OK = "OWNER APPROVED 2026-12-23 all lines"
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
    K.approve(doc, OK)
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
    K.approve(doc, OK)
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


def test_a_backup_is_checked_by_hash_listed_and_never_replaced(tmp_path, monkeypatch):
    actions, backup = tmp_path / "actions", tmp_path / "backup"
    actions.mkdir()
    _store(actions, "HALF", [("2016-09-08", COMBINED, 0.5)])
    doc = K.build([("D-11 #1", "HALF", "2016-09-08", 0.1)], actions, rows_before=lambda s, d: 5, manual={}, additions=[])
    K.approve(doc, OK)
    original = (actions / "HALF.parquet").read_bytes()

    def cut_off(src, dst):                                      # the copy dies half way
        from pathlib import Path
        Path(dst).write_bytes(Path(src).read_bytes()[:20])
    monkeypatch.setattr(K.shutil, "copy2", cut_off)
    got = K.apply(doc, actions, backup, dry_run=False)
    assert got["failed"] == 1 and (actions / "HALF.parquet").read_bytes() == original and not (backup / "HALF.parquet").exists()
    monkeypatch.undo()

    assert K.apply(doc, actions, backup, dry_run=False)["failed"] == 0
    assert (backup / "HALF.parquet").read_bytes() == original
    assert (backup / "originals.sha256").read_text().split() == [K.R._sha256(backup / "HALF.parquet"), "HALF.parquet"]

    (backup / "HALF.parquet").write_bytes(original[:20])         # a damaged backup: refuse, leave both as they are
    changed = (actions / "HALF.parquet").read_bytes()
    got = K.apply(doc, actions, backup, dry_run=False)
    assert got["failed"] == 1 and "backup" in got["failures"][0]
    assert (actions / "HALF.parquet").read_bytes() == changed and (backup / "HALF.parquet").read_bytes() == original[:20]


def test_a_later_nse_row_for_an_added_consolidation_is_not_applied_on_top(tmp_path, monkeypatch):
    from datetime import date

    from data import ingest_corporate_actions as ing
    from data.corporate_action_parser import adjustment_factor, parse_subject
    _store(tmp_path, "CCAVENUE", [("2020-01-01", "Dividend - Rs 2 Per Share", None)])
    K._add_row(tmp_path / "CCAVENUE.parquet", K.ADDITIONS[0], dry_run=False)
    stored = pd.read_parquet(tmp_path / "CCAVENUE.parquet")
    nse = "Consolidation Of Equity Shares From Re 1 Per Share To Rs 10 Per Share"
    parsed = parse_subject(nse)
    fetched = stored.iloc[[-1]].assign(raw_subject=nse, action_type=parsed.action_type.value, adjustment_factor=adjustment_factor(parsed))
    monkeypatch.setattr(ing, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(ing, "_worker_session", lambda: None)
    monkeypatch.setattr(ing, "ingest_symbol", lambda *a, **k: fetched.copy())
    got = ing.refresh_symbol("CCAVENUE", date(2026, 10, 1), 2026)
    assert got["status"] == "ok" and got["added"] == []
    assert pd.read_parquet(tmp_path / "CCAVENUE.parquet")["adjustment_factor"].dropna().tolist() == [10.0]


@pytest.mark.parametrize("record", [None, "", False, "  NOT APPROVED", "not approved yet", "owner", "OWNER APPROVED", "OWNER APPROVED 2026-12-23",
                                    "OWNER APPROVED 2026-13-40 all", "owner approved 2026-12-23 all"])
def test_apply_runs_only_with_a_positive_approval_record(tmp_path, record):
    _store(tmp_path, "HALF", [("2016-09-08", COMBINED, 0.5)])
    doc = K.build([("D-11 #1", "HALF", "2016-09-08", 0.1)], tmp_path, rows_before=lambda s, d: 5, manual={}, additions=[])
    doc["approved_by"], doc["approved_rows_sha256"] = record, K.rows_sha256(doc)
    with pytest.raises(K.Refused, match="approval"):
        K.apply(doc, tmp_path, tmp_path / "backup", dry_run=False)
    assert _factors(tmp_path, "HALF") == [0.5] and not (tmp_path / "backup").exists()


def test_rows_changed_after_the_approval_are_refused(tmp_path):
    _store(tmp_path, "HALF", [("2016-09-08", COMBINED, 0.5)])
    doc = K.build([("D-11 #1", "HALF", "2016-09-08", 0.1)], tmp_path, rows_before=lambda s, d: 5, manual={}, additions=[])
    K.approve(doc, OK)
    doc["approved"][0]["new"]["adjustment_factor"] = 0.01
    with pytest.raises(K.Refused, match="changed after"):
        K.apply(doc, tmp_path, tmp_path / "backup", dry_run=False)
    del doc["approved_rows_sha256"]
    with pytest.raises(K.Refused, match="changed after"):
        K.apply(doc, tmp_path, tmp_path / "backup", dry_run=False)
    assert _factors(tmp_path, "HALF") == [0.5]
    with pytest.raises(K.Refused, match="approval"):
        K.approve(doc, "yes")


def test_a_skip_that_matches_no_line_refuses_and_the_lines_left_out_are_returned():
    held = pd.DataFrame([{"section": "A", "symbol": "AAA", "stated_factor": 0.1, "ex_date": "2024-01-02", "measured_on": "2024-01-02"}])
    combined = pd.DataFrame([{"group": "A", "symbol": "BBB", "ex_date": "2016-09-08", "stated_factor": 0.1}])
    add = [{"symbol": "CCAVENUE", "ex_date": "2026-10-19"}]
    lines, additions, left_out = K.select(held, combined, ["AAA:2024-01-02", "CCAVENUE:2026-10-19"], add)
    assert [x[1] for x in lines] == ["BBB"] and additions == [] and left_out == ["AAA:2024-01-02", "CCAVENUE:2026-10-19"]
    for typo in (["aaa:2024-01-02"], ["AAA:2024-01-03"], ["AAA:2024-01-02", "ZZZ"]):
        with pytest.raises(K.Refused, match="matches no line"):
            K.select(held, combined, typo, add)


@pytest.mark.parametrize("approved", [False, True])
def test_the_older_apply_commands_refuse_our_files_approved_or_not(tmp_path, approved):
    from scripts import apply_corp_action_correction as C
    from scripts import apply_corp_action_reparse as R
    from scripts.history_guard import load_expected, load_reparse
    act = tmp_path / "act"
    act.mkdir()
    _store(act, "HALF", [("2016-09-08", COMBINED, 0.5)])
    before = (act / "HALF.parquet").read_bytes()
    add = [{"symbol": "HALF", "ex_date": "2016-10-03", "action_type": "split", "adjustment_factor": 10.0, "raw_subject": "added"}]
    doc = K.build([("D-11 #1", "HALF", "2016-09-08", 0.1)], act, rows_before=lambda s, d: 5, manual={}, additions=add)
    if approved:
        K.approve(doc, OK)
    path, extra = tmp_path / "ca_correction.json", tmp_path / "ca_additions_expected.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    extra.write_text(json.dumps(K.additions_expected(doc)), encoding="utf-8")
    for flags in ([], ["--dry-run"]):
        assert R.main(["apply", "--approved", str(path), "--summary", str(tmp_path / "s.json"), *flags], actions_dir=act) == 2
        for f in (path, extra):
            assert C.main(["--approved", str(f), *flags]) == 2
    assert (act / "HALF.parquet").read_bytes() == before and sorted(x.name for x in act.iterdir()) == ["HALF.parquet"]
    assert not (tmp_path / "s.json").exists()
    # the guard still reads both
    assert len(load_reparse(path)["entries"]) == len(doc["approved"]) and len(load_expected(extra)["actions"]) == 1
    # each refusal stands on its own: the row 21 loader also refuses our rows under its own approval words, and a file without them
    for wrong in ({**doc, "approved_by": R.APPROVED_BY}, {**doc, "approved_by": "owner", "approved": [{**e, "kind": "x"} for e in doc["approved"]]}):
        path.write_text(json.dumps(wrong), encoding="utf-8")
        with pytest.raises(R.Refused, match="ca-combined|approved_by"):
            R.load_approved(path)
    late = {**K.additions_expected(doc), "history_cutoff": "2016-12-31"}
    extra.write_text(json.dumps(late), encoding="utf-8")
    with pytest.raises(C.ApprovedListError, match="ca-combined"):
        C.load_approved(extra)
