"""R20-14: data_refresh's built-in guard runs against the 2026-12-08 baseline: `scripts.history_guard verify --skip-db --expected-fills
<the 2026-12-08 file>`, no --expected-changes, no exemption (part 1, pinned).

Part 2 is an INVESTIGATION (report only, the guard is not changed): with a snapshot that already contains a reached post-cutoff split
(as the 2026-12-08 snapshot contains INTERARCH's and TECHM's), what does the new-action rule do (a) when nothing new happens, (b) when
the same stock gets another split, (c) when a stock whose split was announced but not reached at snapshot time (SPAL, KAPSTON, ex
2026-12-10) reaches it? Plus (d), a wrong change. Each test asserts TODAY's behaviour, so a later guard change shows up here. The world
is the R20-13 world built with the production code (adjust_prices.main, the delivery and F&O blocks, history_guard)."""
import importlib.util
import json
import sys
from pathlib import Path

import pandas as pd
import pytest

from scripts import history_guard as hg
from scripts import run_data_refresh as rdr

ROOT = Path(__file__).resolve().parents[1]
FILLS_1208 = "docs/agent-team/corrections/2026-12-08_guard_expected_fills.json"


# ---------------------------------------------------------------------------------------------------------------- part 1: the command
def test_the_guard_command_is_exactly_the_2026_12_08_baseline_command():
    steps = dict(rdr.downstream_commands(pd.Timestamp("2026-12-01").date()))
    assert steps[rdr.GUARD_STEP] == [sys.executable, "-m", "scripts.history_guard", "verify", "--skip-db", "--expected-fills", FILLS_1208]


def test_no_expected_changes_and_no_exemption_in_the_guard_command():
    cmd = dict(rdr.downstream_commands(pd.Timestamp("2026-12-01").date()))[rdr.GUARD_STEP]
    assert "--expected-changes" not in cmd and "--expected-reparse" not in cmd
    assert not any("exempt" in a or "skip-dataset" in a or a == "--only" for a in cmd)
    assert not hasattr(rdr, "GUARD_CORRECTIONS")


def test_the_fills_file_exists_and_loads_with_the_guards_own_loader():
    assert rdr.GUARD_FILLS == FILLS_1208
    fills = hg.load_fills(ROOT / FILLS_1208)
    assert fills["history_cutoff"] == "2026-09-29"
    assert [f["dataset"] for f in fills["fills"]] == ["features_flows"]
    assert [d.date().isoformat() for d in fills["fills"][0]["dates"]] == ["2026-09-28", "2026-09-29"]


# ---------------------------------------------------------------------------------------------------------------- part 2: investigation
def _r20_13():
    spec = importlib.util.spec_from_file_location("r20_13_world", ROOT / "tests" / "test_R20-13_future_actions.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


W = _r20_13()
LATER = pd.bdate_range("2026-08-03", "2026-10-30")            # the world after the snapshot: two more weeks of sessions
NEW_DERIVED = hg.NEW_DERIVED


@pytest.fixture
def baseline(tmp_path):
    """Snapshot taken AFTER a reached post-cutoff split (SPLT, ex 2026-10-05: like INTERARCH / TECHM in the 2026-12-08 baseline) and
    while BONS has an announced bonus ex 2026-10-20 that the market has not reached (like SPAL / KAPSTON, ex 2026-12-10)."""
    g = W.G(tmp_path)
    g.events["SPLT"].append(("2026-10-05", 0.2, "split"))
    g.build(W.ALL, extra_actions={"BONS": [("2026-10-20", 0.5, "bonus")]})
    g.snapshot()
    return g


def _rebuild(g, dates=LATER, extra=None):
    g.build(dates, extra_actions=extra)


def test_a_nothing_new_passes(baseline):
    rep = baseline.verify()
    assert rep.failures == [], rep.failures
    assert rep.kinds["new-action adjusted"] == 0 and rep.kinds[NEW_DERIVED] == 0


def test_a_more_sessions_and_nothing_new_passes(baseline):
    """Two more weeks of sessions, no new action reached (the BONS bonus is still announced only: its raw data has not moved)."""
    _rebuild(baseline, W.ALL, extra={"BONS": [("2026-10-20", 0.5, "bonus")]})
    rep = baseline.verify()
    assert rep.failures == [], rep.failures


def test_b_KNOWN_GAP_the_same_stock_gets_another_split_and_the_derived_rule_fails(baseline):
    """A legitimate second split of a stock already in the baseline with a post-cutoff split: the adjusted file is admitted, but the
    derived rule's check (c) rebuilds the history WITHOUT every post-cutoff action and compares it with a snapshot that already
    contains the first one, so the delivery and F&O units FAIL. A false alarm the owner would have to clear by hand."""
    baseline.events["SPLT"].append(("2026-10-23", 0.5, "split"))
    _rebuild(baseline, extra={"BONS": [("2026-10-20", 0.5, "bonus")]})
    rep = baseline.verify()
    assert rep.kinds["new-action adjusted"] >= 1
    bad = [f for f in rep.failures if f.startswith(("features_delivery:SPLT", "features_fno:SPLT"))]
    assert bad and all("(c) without the post-cutoff action(s)" in f for f in bad), rep.failures
    assert all(f.startswith(("features_delivery:SPLT", "features_fno:SPLT")) for f in rep.failures), rep.failures


def test_c_an_announced_action_reached_after_the_snapshot_is_admitted(baseline):
    """SPAL / KAPSTON case: BONS's announced bonus is reached after the snapshot (its raw data moves from 2026-10-20). BONS has no
    other post-cutoff action in the snapshot, so check (c) reproduces the snapshot and the change is admitted."""
    baseline.events["BONS"].append(("2026-10-20", 0.5, "bonus"))
    _rebuild(baseline)
    rep = baseline.verify()
    assert rep.failures == [], rep.failures
    assert rep.kinds["new-action adjusted"] >= 1 and rep.kinds[NEW_DERIVED] >= 1
    assert any(l.startswith(("features_delivery:BONS", "features_fno:BONS")) for l in rep.allowed if "reproduced" in l)


def test_d_KNOWN_GAP_a_wrong_adjusted_value_passes_for_any_symbol_with_a_post_cutoff_action(baseline):
    """Nothing new happens, but one ADJ_CLOSE in SPLT's history is wrong. SPLT keeps a post-cutoff action in its file for good, so the
    "new-action adjusted" rule admits ANY ADJ_* change of SPLT with no reproduction check. (LEAD's R20-13 LOW, now permanent for
    every symbol whose action is in the baseline.)"""
    path = baseline.adjusted / "SPLT.parquet"
    df = pd.read_parquet(path)
    i = df.index[pd.to_datetime(df["DATE"]) <= pd.Timestamp(W.CUTOFF)][10]
    df.loc[i, "ADJ_CLOSE"] = df.loc[i, "ADJ_CLOSE"] * 1.05
    df.to_parquet(path)
    rep = baseline.verify()
    assert rep.failures == [], rep.failures                                # the wrong value is NOT caught
    assert rep.kinds["new-action adjusted"] == 1


def test_d_control_the_same_wrong_value_fails_for_a_symbol_without_one(baseline):
    path = baseline.adjusted / "OTHR.parquet"
    df = pd.read_parquet(path)
    i = df.index[pd.to_datetime(df["DATE"]) <= pd.Timestamp(W.CUTOFF)][10]
    df.loc[i, "ADJ_CLOSE"] = df.loc[i, "ADJ_CLOSE"] * 1.05
    df.to_parquet(path)
    rep = baseline.verify()
    assert any(f.startswith("adjusted:OTHR") for f in rep.failures), rep.failures
