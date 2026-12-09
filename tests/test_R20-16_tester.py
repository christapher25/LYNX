"""TESTER edge cases for R20-16 (the guard reproduces ADJ_* for every new-action symbol; a timezone in B or L is one failure line).
Same world as DEV-A's R20-16 tests: SPLT has no F&O rows, snapshot at B = 2026-10-16, BONS's bonus (ex 2026-10-20) is announced.
tmp dirs only; no real data."""
import importlib.util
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


W = _load("r20_13_world_r16t", "test_R20-13_future_actions.py")
R = _load("r20_16_dev_t", "test_R20-16_guard_adj_recompute.py")
D = R.D
BONS_ANNOUNCED = R.BONS_ANNOUNCED
LATER = R.LATER


@pytest.fixture
def plain(tmp_path):
    g = R.NoFnoG(tmp_path)
    g.build(W.ALL, extra_actions=BONS_ANNOUNCED)
    g.snapshot()
    return g


def _tamper(g, sym, col, fn, which=10):
    path = g.adjusted / f"{sym}.parquet"
    df = pd.read_parquet(path)
    i = df.index[pd.to_datetime(df["DATE"]) <= pd.Timestamp(W.CUTOFF)][which]
    df.loc[i, col] = fn(df.loc[i, col])
    df.to_parquet(path)


def _adj_failures(rep, sym="SPLT"):
    return [f for f in rep.failures if f.startswith(f"adjusted:{sym}")]


# ---------------------------------------------------------------------------------------------------------------- what is checked
@pytest.mark.parametrize("which", [0, -1])
def test_a_wrong_value_on_the_first_or_last_history_row_fails_naming_f(plain, which):
    R._new_split(plain)
    path = plain.adjusted / "SPLT.parquet"
    df = pd.read_parquet(path)
    rows = df.index[pd.to_datetime(df["DATE"]) <= pd.Timestamp(W.CUTOFF)]
    df.loc[rows[which], "ADJ_CLOSE"] *= 1 + 1e-6
    df.to_parquet(path)
    rep = plain.verify()
    bad = _adj_failures(rep)
    assert bad and all("(f)" in f for f in bad), rep.failures


def test_a_wrong_ADJ_VOLUME_and_a_wrong_ADJUSTMENT_APPLIED_both_fail_naming_f(plain):
    R._new_split(plain)
    _tamper(plain, "SPLT", "ADJ_VOLUME", lambda v: v * (1 + 1e-6))
    assert any("(f)" in f for f in _adj_failures(plain.verify())), "ADJ_VOLUME"
    R._new_split(plain)                                   # rebuild a clean file
    flip = lambda v: not bool(v)                          # noqa: E731 - ADJUSTMENT_APPLIED is a boolean column
    _tamper(plain, "SPLT", "ADJUSTMENT_APPLIED", flip)
    bad = _adj_failures(plain.verify())
    assert bad and any("(f)" in f for f in bad), bad


def test_two_new_actions_on_a_non_fno_stock_are_both_reproduced(plain):
    """Splits on 2026-10-19 and 2026-10-23 (L = 10-23), both new: one allowance describing both."""
    plain.events["SPLT"] += [("2026-10-19", 0.5, "split"), ("2026-10-23", 0.5, "split")]
    plain.build(pd.bdate_range("2026-08-03", "2026-10-23"), extra_actions=BONS_ANNOUNCED)
    rep = plain.verify()
    assert not _adj_failures(rep), rep.failures
    lines = [l for l in rep.allowed if l.startswith("adjusted:SPLT")]
    assert len(lines) == 1 and "2026-10-19" in lines[0] and "2026-10-23" in lines[0], rep.allowed


def test_a_split_beside_a_non_split_factor_action_has_its_adjusted_columns_reproduced(plain):
    """A new split and a new 'rights' action with a factor (both ex 2026-10-19, after B): the ADJ_* rebuild applies every
    reached factor-bearing action, as adjust_prices does, so the adjusted unit is admitted; the derived-feature rule (split or bonus only)
    is separate and is not asked here."""
    plain.events["SPLT"].append(("2026-10-19", 0.5, "split"))
    plain.build(R.UNTIL_NEW, extra_actions={**BONS_ANNOUNCED, "SPLT": [("2026-10-19", 0.9, "rights")]})
    rep = plain.verify()
    assert not _adj_failures(rep), rep.failures
    lines = [l for l in rep.allowed if l.startswith("adjusted:SPLT")]
    assert len(lines) == 1 and "split" in lines[0] and "rights" in lines[0], rep.allowed


def test_a_NaT_dated_factor_action_in_the_file_does_not_stop_a_correct_new_split(tmp_path):
    g = R.NoFnoG(tmp_path)
    undated = {**BONS_ANNOUNCED, "SPLT": [(pd.NaT, 0.5, "split")]}
    g.build(W.ALL, extra_actions=undated)
    g.snapshot()
    g.events["SPLT"].append((R.NEW_EX, 0.5, "split"))
    g.build(R.UNTIL_NEW, extra_actions=undated)
    rep = g.verify()
    assert not _adj_failures(rep), rep.failures
    assert rep.kinds["new-action adjusted"] == 1


def test_late_published_split_before_B_beside_a_new_split_on_a_non_fno_stock_fails_naming_c(tmp_path):
    """Item 3 of the brief with no feature column to catch it: SPLT (no F&O) really split on 2026-10-12 (<= B), NSE published it after the
    snapshot, and a genuine new split follows on 2026-10-19."""
    g = R.NoFnoG(tmp_path)
    g.events["SPLT"].append(("2026-10-12", 0.5, "split"))
    g.build(W.ALL, extra_actions=BONS_ANNOUNCED)
    g.events["SPLT"] = []
    g.write_actions()
    D._readjust(g)
    g.snapshot()
    g.events["SPLT"] = [("2026-10-12", 0.5, "split"), (R.NEW_EX, 0.5, "split")]
    g.build(R.UNTIL_NEW, extra_actions=BONS_ANNOUNCED)
    rep = g.verify()
    bad = _adj_failures(rep)
    assert bad and all("(c)" in f for f in bad), rep.failures
    assert rep.kinds["new-action adjusted"] == 0


def test_a_new_action_symbol_without_an_adjusted_file_fails_cleanly(plain):
    R._new_split(plain)
    (plain.adjusted / "SPLT.parquet").unlink()
    rep = plain.verify()
    assert any(f.startswith("adjusted:SPLT") for f in rep.failures), rep.failures
    assert rep.kinds["new-action adjusted"] == 0


def test_the_correct_change_on_the_ex_date_of_an_announced_action_is_admitted_without_any_f_and_o_row(tmp_path):
    """BONS (announced, ex 2026-10-20) on a world where it has no F&O rows: on its ex-date L reaches it and the adjusted unit alone is
    admitted as reproduced."""
    class G(R.NoFnoG):
        NOFNO = "BONS"
    g = G(tmp_path)
    g.build(W.ALL, extra_actions=BONS_ANNOUNCED)
    g.snapshot()
    g.events["BONS"].append(("2026-10-20", 0.5, "bonus"))
    g.build(pd.bdate_range("2026-08-03", "2026-10-20"))
    rep = g.verify()
    assert not _adj_failures(rep, "BONS"), rep.failures
    assert any(l.startswith("adjusted:BONS") and "reproduced" in l for l in rep.allowed), rep.allowed


# ---------------------------------------------------------------------------------------------------------------- timezone in B or L
@pytest.mark.parametrize("value", ["2026-10-16T00:00:00+05:30", "2026-10-16T00:00:00Z", "2026-10-16 00:00:00+00:00",
                                   "2026-10-16T12:00:00-04:00"])
def test_timezone_in_the_index_B_is_one_wrong_line_and_never_a_crash(plain, value):
    index = D._index(plain)
    index["last_price_date"] = value
    D._write_index(plain, index)
    rep = plain.verify()
    lines = [f for f in rep.failures if f.startswith("new-action rule")]
    assert len(lines) == 1 and "wrong" in lines[0] and "timezone" in lines[0], rep.failures


def test_a_timezone_aware_L_in_the_bhavcopy_is_one_failure_line_not_a_TypeError(plain):
    """The brief says 'a wrong B or L'. A bhavcopy whose DATE column carries a timezone must not crash `b > last`."""
    for f in plain.bhav.glob("*.parquet"):
        df = pd.read_parquet(f)
        df["DATE"] = pd.to_datetime(df["DATE"]).dt.tz_localize("UTC")
        df.to_parquet(f)
    rep = plain.verify()
    assert [f for f in rep.failures if f.startswith("new-action rule")], rep.failures
