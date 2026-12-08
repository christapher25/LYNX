"""TESTER cases for R20-14's investigation (report only; the guard is not changed). Same baseline as DEV-A's: the snapshot holds SPLT's
reached post-cutoff split (like INTERARCH / TECHM) and BONS's announced, not-yet-reached bonus (like SPAL / KAPSTON). Each test asserts
TODAY's behaviour; KNOWN_GAP marks a behaviour reported to LEAD."""
import importlib.util
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tests" / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


W = _load("r20_13_world_t", "test_R20-13_future_actions.py")
D = _load("r20_14_dev_t", "test_R20-14_guard_baseline.py")
BONS_ANNOUNCED = {"BONS": [("2026-10-20", 0.5, "bonus")]}


@pytest.fixture
def baseline(tmp_path):
    g = W.G(tmp_path)
    g.events["SPLT"].append(("2026-10-05", 0.2, "split"))
    g.build(W.ALL, extra_actions=BONS_ANNOUNCED)
    g.snapshot()
    return g


def _wrong_adj(g, sym, col="ADJ_CLOSE", rel=0.05):
    path = g.adjusted / f"{sym}.parquet"
    df = pd.read_parquet(path)
    i = df.index[pd.to_datetime(df["DATE"]) <= pd.Timestamp(W.CUTOFF)][10]
    df.loc[i, col] = df.loc[i, col] * (1 + rel)
    df.to_parquet(path)


def test_d_KNOWN_GAP_a_wrong_adjusted_value_passes_for_an_announced_not_reached_action_too(baseline):
    """BONS has NO reached post-cutoff action, only an announced one (SPAL / KAPSTON today). new_action_symbols counts it anyway, so a
    wrong pre-cutoff ADJ_CLOSE of BONS passes as 'new-action adjusted'. Wider than (d): every stock with any future-dated factor."""
    _wrong_adj(baseline, "BONS")
    rep = baseline.verify()
    assert rep.failures == [], rep.failures
    assert rep.kinds["new-action adjusted"] == 1


def test_d_KNOWN_GAP_a_wrong_adj_volume_also_passes_for_SPLT(baseline):
    _wrong_adj(baseline, "SPLT", col="ADJ_VOLUME", rel=0.5)
    rep = baseline.verify()
    assert rep.failures == [], rep.failures


def test_d_control_a_wrong_RAW_column_in_SPLTs_adjusted_file_still_fails(baseline):
    """The allowance covers ADJ_* columns only: a raw VOLUME change is refused even for SPLT."""
    path = baseline.adjusted / "SPLT.parquet"
    df = pd.read_parquet(path)
    i = df.index[pd.to_datetime(df["DATE"]) <= pd.Timestamp(W.CUTOFF)][10]
    df.loc[i, "VOLUME"] = df.loc[i, "VOLUME"] + 1
    df.to_parquet(path)
    rep = baseline.verify()
    assert any(f.startswith("adjusted:SPLT") for f in rep.failures), rep.failures


def test_d_control_a_wrong_derived_feature_of_SPLT_is_still_caught(baseline):
    """Nothing new, but one delivery_qty_ratio_20d row of SPLT is wrong: the derived rule runs (SPLT is a new-action symbol) and refuses
    it. (It refuses through check (c), the same check that gives the false alarm in (b), so the reason line is not specific.)"""
    path = baseline.features / "delivery" / "SPLT.parquet"
    df = pd.read_parquet(path)
    i = df.index[(pd.to_datetime(df["date"]) <= pd.Timestamp(W.CUTOFF)) & df["delivery_qty_ratio_20d"].notna()][5]
    df.loc[i, "delivery_qty_ratio_20d"] = df.loc[i, "delivery_qty_ratio_20d"] * (1 + 1e-6)
    df.to_parquet(path)
    rep = baseline.verify()
    assert any(f.startswith("features_delivery:SPLT") for f in rep.failures), rep.failures


def test_b_KNOWN_GAP_a_bonus_after_the_baselined_split_gives_the_same_false_alarm(baseline):
    baseline.events["SPLT"].append(("2026-10-23", 0.5, "bonus"))
    baseline.build(D.LATER, extra_actions=BONS_ANNOUNCED)
    rep = baseline.verify()
    bad = [f for f in rep.failures if f.startswith(("features_delivery:SPLT", "features_fno:SPLT"))]
    assert bad and all("(c) without the post-cutoff action(s)" in f for f in bad), rep.failures
    assert not any(f.startswith("adjusted:SPLT") for f in rep.failures), rep.failures


def test_b_control_a_first_split_of_a_stock_with_nothing_in_the_baseline_is_admitted(baseline):
    """The R20-13 rule itself still works for a stock with no post-cutoff action in the snapshot (OTHR's first split)."""
    baseline.events["OTHR"].append(("2026-10-23", 0.5, "split"))
    baseline.build(D.LATER, extra_actions=BONS_ANNOUNCED)
    rep = baseline.verify()
    assert rep.failures == [], rep.failures
    assert any(l.startswith(("features_delivery:OTHR", "features_fno:OTHR")) and "reproduced" in l for l in rep.allowed)
