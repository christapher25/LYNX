"""TESTER edge cases for R20-15 (history guard: only NEW actions, B < ex_date <= L). Same production-code world as DEV-A's tests: SPLT's
split (ex 2026-10-05) is in the snapshot, BONS has an announced bonus (ex 2026-10-20), B = 2026-10-16. tmp dirs only; no real data."""
import importlib.util
import json
from pathlib import Path

import pandas as pd
import pytest

from scripts import history_guard as hg

ROOT = Path(__file__).resolve().parents[1]


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tests" / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


W = _load("r20_13_world_r15t", "test_R20-13_future_actions.py")
D = _load("r20_15_dev_t", "test_R20-15_guard_new_actions.py")
BONS_ANNOUNCED = D.BONS_ANNOUNCED
LATER = D.LATER


@pytest.fixture
def baseline(tmp_path):
    g = W.G(tmp_path)
    g.events["SPLT"].append(("2026-10-05", 0.2, "split"))
    g.build(W.ALL, extra_actions=BONS_ANNOUNCED)
    g.snapshot()
    return g


def _set_b(g, value):
    index = D._index(g)
    index["last_price_date"] = value
    D._write_index(g, index)


def _window_lines(rep):
    return [f for f in rep.failures if f.startswith("new-action rule")]


# ---------------------------------------------------------------------------------------------------------------- where B comes from
def test_the_index_key_wins_over_a_matching_correction_file(baseline, monkeypatch, tmp_path):
    """The index has last_price_date 2026-10-16 and a correction file with the same created and cutoff says 2026-10-01. The file is only
    for indexes WITHOUT the key: if it were used, SPLT's 2026-10-05 split would count as new and a wrong ADJ_CLOSE would be admitted."""
    index = D._index(baseline)
    corr = tmp_path / "corr.json"
    corr.write_text(json.dumps({"created": index["created"], "cutoff": index["cutoff"], "last_price_date": "2026-10-01"}),
                    encoding="utf-8")
    monkeypatch.setattr(hg, "BASELINE_CORRECTION", corr)
    assert hg.snapshot_price_date(index)[0] == pd.Timestamp("2026-10-16")
    D._wrong_adj(baseline, "SPLT")
    rep = baseline.verify()
    assert any(f.startswith("adjusted:SPLT") for f in rep.failures), rep.failures
    assert D._no_new_allowance(rep)


@pytest.mark.parametrize("value", [20261016, ["2026-10-16"], {"d": "2026-10-16"}, "", True, 1.5])
def test_a_non_string_or_empty_B_is_wrong_fails_always_and_does_not_crash(baseline, value):
    _set_b(baseline, value)
    rep = baseline.verify()
    assert len(_window_lines(rep)) == 1 and "wrong" in _window_lines(rep)[0], rep.failures
    assert D._no_new_allowance(rep)


def test_B_with_a_time_of_day_is_its_calendar_day(baseline):
    """'2026-10-16T23:59:59' is B = 2026-10-16: no failure line, SPLT's split is not new."""
    _set_b(baseline, "2026-10-16T23:59:59")
    rep = baseline.verify()
    assert rep.failures == [], rep.failures
    D._wrong_adj(baseline, "SPLT")
    assert any(f.startswith("adjusted:SPLT") for f in baseline.verify().failures)


@pytest.mark.xfail(strict=True, raises=TypeError, reason="R20-15 TESTER finding (LOW): new_action_window compares a tz-aware B with the "
                   "naive cutoff and raises TypeError instead of the item-4 failure line")
def test_B_with_a_timezone_fails_closed_with_one_line_not_a_crash(baseline):
    """A hand-edited index (or correction file) with an offset must give the failure line, not a TypeError from comparing an aware B
    with the naive cutoff and L."""
    _set_b(baseline, "2026-10-16T00:00:00+05:30")
    rep = baseline.verify()
    assert len(_window_lines(rep)) == 1, rep.failures
    assert D._no_new_allowance(rep)


# ---------------------------------------------------------------------------------------------------------------- B == L and L < ex
def test_verify_on_the_snapshot_day_B_equals_L_counts_nothing_as_new(baseline):
    """Snapshot and verify on the same data: the window (B, L] is empty, no failure line, and a wrong ADJ_CLOSE of SPLT fails."""
    assert hg.new_action_window(D._index(baseline), baseline.sources())[0] == (pd.Timestamp("2026-10-16"),) * 2
    D._wrong_adj(baseline, "SPLT")
    rep = baseline.verify()
    assert not _window_lines(rep)
    assert any(f.startswith("adjusted:SPLT") for f in rep.failures), rep.failures


def test_a_newer_BE_only_bhavcopy_file_does_not_move_L(baseline):
    """L is the newest EQ date (as adjust_prices uses). A 2026-10-20 file with only BE rows must not reach BONS's bonus."""
    pd.DataFrame([{"SYMBOL": "BONS", "SERIES": "BE", "DATE": pd.Timestamp("2026-10-20"), "OPEN": 1.0, "HIGH": 1.0, "LOW": 1.0,
                   "CLOSE": 1.0, "LAST": 1.0, "PREV_CLOSE": 1.0, "VOLUME": 5}]).to_parquet(baseline.bhav / "2026-10-20.parquet")
    D._wrong_adj(baseline, "BONS")
    rep = baseline.verify()
    assert any(f.startswith("adjusted:BONS") for f in rep.failures), rep.failures
    assert D._no_new_allowance(rep)


# ---------------------------------------------------------------------------------------------------------------- full verify, odd ex-dates
def test_a_new_split_whose_ex_date_has_a_time_of_day_is_admitted_and_reproduced(baseline):
    """SPLT's second split really happened on 2026-10-23; the action file stores it as 2026-10-23 09:15. Reached and NEW as a calendar
    day, both in new_action_symbols and in DerivedChecker (a) and (f). L is the ex-date itself (2026-10-23), so 09:15 > L as a timestamp."""
    baseline.events["SPLT"].append(("2026-10-23", 0.5, "split"))
    baseline.build(pd.bdate_range("2026-08-03", "2026-10-23"), extra_actions=BONS_ANNOUNCED)
    path = baseline.actions / "SPLT.parquet"
    acts = pd.read_parquet(path)
    acts.loc[pd.to_datetime(acts["ex_date"]) == pd.Timestamp("2026-10-23"), "ex_date"] = pd.Timestamp("2026-10-23 09:15")
    acts.to_parquet(path)
    D._readjust(baseline)
    rep = baseline.verify()
    assert rep.failures == [], rep.failures
    assert any(l.startswith("features_fno:SPLT") for l in D._derived_allowed(rep, "SPLT")), rep.allowed


def test_a_NaT_factor_action_beside_a_new_split_does_not_block_or_count(tmp_path):
    """SPLT's file also holds an action with a factor but no ex-date (already in the snapshot). It is never new, never in (c), never
    reached: the real new split is still admitted and reproduced."""
    g = W.G(tmp_path)
    g.events["SPLT"].append(("2026-10-05", 0.2, "split"))
    undated = {**BONS_ANNOUNCED, "SPLT": [(pd.NaT, 0.5, "split")]}
    g.build(W.ALL, extra_actions=undated)
    g.snapshot()
    g.events["SPLT"].append(("2026-10-23", 0.5, "split"))
    g.build(LATER, extra_actions=undated)
    baseline = g
    rep = baseline.verify()
    assert rep.failures == [], rep.failures
    assert any(l.startswith("features_fno:SPLT") for l in D._derived_allowed(rep, "SPLT")), rep.allowed


def test_a_late_published_action_is_not_hidden_by_a_genuinely_new_one_of_the_same_stock(tmp_path):
    """Item 5 together with a new action: OTHR really split on 2026-10-12 (<= B) but NSE published it after the snapshot, and OTHR then
    has a genuine new split on 2026-10-23. OTHR is a new-action symbol, so its ADJ_* differences are admitted unreproduced (the reported
    gap), but the derived rule's (c) rebuild with every action <= B no longer equals the snapshot: the run still fails."""
    g = W.G(tmp_path)
    g.events["OTHR"].append(("2026-10-12", 0.5, "split"))
    g.build(W.ALL)
    g.events["OTHR"] = []
    g.write_actions()
    D._readjust(g)
    g.snapshot()
    g.events["OTHR"] = [("2026-10-12", 0.5, "split"), ("2026-10-23", 0.5, "split")]
    g.build(LATER)
    rep = g.verify()
    bad = [f for f in rep.failures if f.startswith(("features_delivery:OTHR", "features_fno:OTHR"))]
    assert bad and all("(c)" in f for f in bad), rep.failures


def test_an_unreached_non_split_factor_action_beside_a_new_split_does_not_block_it(baseline):
    """SPLT has a genuine new split (2026-10-23, reached) and an announced 'rights' action with a factor dated after L. Only NEW actions
    go into (a)'s split-or-bonus check, so the announced rights issue does not block the split's reproduced allowance."""
    baseline.events["SPLT"].append(("2026-10-23", 0.5, "split"))
    baseline.build(LATER, extra_actions={**BONS_ANNOUNCED, "SPLT": [("2026-11-20", 0.9, "rights")]})
    rep = baseline.verify()
    assert rep.failures == [], rep.failures
    lines = D._derived_allowed(rep, "SPLT")
    assert any(l.startswith("features_fno:SPLT") for l in lines) and not any("rights" in l for l in lines), rep.allowed
