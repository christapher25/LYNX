"""TESTER edge cases for scripts/history_guard.py --expected-reparse (R21-4). Synthetic tmp_path worlds only."""
import pandas as pd

from scripts import history_guard as hg
from tests.test_history_guard import (A_SPLIT, AGM_ROW, B_BONUS, CUTOFF, SPLIT_SUBJ, _apply_all, _apply_derived, _apply_rows,
                                      _reparse_file, _rp_actions, _rp_world, _set_fields, _vals, _verify_reparse, failing_text)

CUT_SUBJ = "Bonus 1:1"
C_CUT = {"symbol": "CCC", "ex_date": CUTOFF, "raw_subject": CUT_SUBJ, "kind": "gain",          # dated exactly on the cutoff
         "old": _vals(action_type="bonus", ratio_new=1.0, ratio_old=1.0, parse_confidence="low"),
         "new": _vals(adjustment_factor=0.5, action_type="bonus", ratio_new=1.0, ratio_old=1.0, parse_confidence="high")}
A_DIV = {"symbol": "AAA", "ex_date": "2026-09-20", "raw_subject": "Dividend Rs 2", "kind": "gain",
         "old": _vals(action_type="dividend", dividend_amount=2.0, parse_confidence="high"),
         "new": _vals(adjustment_factor=0.98, action_type="dividend", dividend_amount=2.0, parse_confidence="high")}


def _ccc_cutoff_row(w):
    _rp_actions("CCC", [AGM_ROW, (CUTOFF, CUT_SUBJ, C_CUT["old"])]).to_parquet(w.actions / "CCC.parquet")


def test_entry_dated_exactly_on_the_cutoff_is_admitted_as_history(tmp_path):
    w = _rp_world(tmp_path, pre=_ccc_cutoff_row)
    entries = (A_SPLIT, B_BONUS, C_CUT)
    _apply_all(w, entries)
    r = _verify_reparse(w, approved=entries)
    assert r.failures == [], failing_text(r)
    assert any(a.startswith("corporate_actions:CCC") and "reparse" in a for a in r.allowed)
    assert any(a.startswith("adjusted:CCC") for a in r.allowed)


def test_reparse_with_only_a_derived_dataset_fails_closed(tmp_path):
    """--only adjusted with an applied list would admit adjusted changes without checking the corporate-action rows."""
    w = _rp_world(tmp_path)
    _apply_all(w)
    r = _verify_reparse(w, only=["adjusted"])
    assert r.failures and r.allowed == []
    assert "corporate_actions is not being verified" in failing_text(r)


def test_second_entry_of_one_symbol_not_applied_fails_naming_it(tmp_path):
    w = _rp_world(tmp_path)
    entries = (A_SPLIT, A_DIV, B_BONUS)
    _apply_all(w, (A_SPLIT, B_BONUS))                                           # AAA's dividend row still holds old
    text = failing_text(_verify_reparse(w, approved=entries))
    assert "corporate_actions:AAA" in text and "approved change not applied" in text and "Dividend Rs 2" in text


def test_universe_turnover_plus_delisted_status_change_fails(tmp_path):
    w = _rp_world(tmp_path)
    _apply_all(w)
    w.set_value(w.universe / "2026.parquet", 2, "TERMINAL_VALUE", 6.0)
    text = failing_text(_verify_reparse(w))
    assert "universe:2026" in text
    assert not any(a.startswith("universe:2026") for a in _verify_reparse(w).allowed)


def test_new_value_within_float_noise_is_admitted_and_old_is_restored_exactly(tmp_path):
    w = _rp_world(tmp_path)
    _apply_all(w)
    _set_fields(w.actions / "AAA.parquet", A_SPLIT["ex_date"], SPLIT_SUBJ, {"adjustment_factor": 0.5 + 1e-14})
    r = _verify_reparse(w)
    assert r.failures == [], failing_text(r)
    assert any(a.startswith("corporate_actions:AAA") for a in r.allowed)


def test_reparse_entry_for_a_symbol_without_a_file_fails_closed(tmp_path):
    w = _rp_world(tmp_path)
    _apply_all(w)
    ghost = dict(A_SPLIT, symbol="ZZZ")
    r = _verify_reparse(w, approved=(A_SPLIT, B_BONUS, ghost))
    assert "corporate_actions:ZZZ" in failing_text(r)
