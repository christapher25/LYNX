"""R20-16: a "new-action adjusted" allowance is given only if the guard REPRODUCES the symbol's ADJ_* columns from the raw prices and the
corporate-action file: (raw) the unadjusted history equals the snapshot, (c) the rebuild with every action dated <= B equals the snapshot,
(f) the rebuild with every reached action equals the current ADJ_* history. Applies to every symbol with a new action, with or without
F&O or delivery rows. A timezone in B (index or correction file) is one failure line, never a TypeError. Production-code world (R20-13)."""
import importlib.util
import json
from pathlib import Path

import pandas as pd
import pytest

from data import adjust_prices as ap
from scripts import history_guard as hg

ROOT = Path(__file__).resolve().parents[1]


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tests" / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


W = _load("r20_13_world_r16", "test_R20-13_future_actions.py")
D = _load("r20_15_dev_r16", "test_R20-15_guard_new_actions.py")
LATER, BONS_ANNOUNCED = D.LATER, D.BONS_ANNOUNCED
NEW_EX = "2026-10-19"                                   # B < NEW_EX <= L; BONS's announced bonus (ex 2026-10-20) stays unreached
UNTIL_NEW = pd.bdate_range("2026-08-03", NEW_EX)


class NoFnoG(W.G):
    """SPLT has no F&O rows at all (a stock outside the F&O segment): its features_fno never moves with a split."""
    NOFNO = "SPLT"

    def write_raw(self, dates):
        super().write_raw(dates)
        for f in self.fnob.glob("*.parquet"):
            df = pd.read_parquet(f)
            df[df["SYMBOL"] != self.NOFNO].to_parquet(f)


@pytest.fixture
def plain(tmp_path):
    """Snapshot taken at B = 2026-10-16; SPLT has no F&O rows and no action yet; BONS's bonus (ex 2026-10-20) is announced."""
    g = NoFnoG(tmp_path)
    g.build(W.ALL, extra_actions=BONS_ANNOUNCED)
    g.snapshot()
    return g


def _new_split(g, sym="SPLT"):
    g.events[sym].append((NEW_EX, 0.5, "split"))
    g.build(UNTIL_NEW, extra_actions=BONS_ANNOUNCED)


def _adj_lines(rep, sym):
    return [f for f in rep.failures if f.startswith(f"adjusted:{sym}")]


def _adj_allowed(rep, sym):
    return [l for l in rep.allowed if l.startswith(f"adjusted:{sym}")]


def _nudge(g, sym, col, rel):
    D._wrong_adj(g, sym, col, rel)


# ------------------------------------------------------------------------------------------------------------- admitted when reproduced
def test_non_fno_stock_with_a_new_split_and_correct_adj_is_admitted_and_counted_as_reproduced(plain):
    _new_split(plain)
    rep = plain.verify()
    assert rep.failures == [], rep.failures
    lines = _adj_allowed(rep, "SPLT")
    assert len(lines) == 1 and "reproduced" in lines[0] and NEW_EX in lines[0], rep.allowed
    assert rep.kinds["new-action adjusted"] == 1


def test_the_non_fno_world_really_has_no_feature_change_so_the_old_path_never_checked_it(plain):
    """Guards the fixture: SPLT's features_fno / features_delivery digests do not move, so only the adjusted unit sees the new split."""
    _new_split(plain)
    rep = plain.verify()
    assert not [l for l in rep.allowed if l.startswith(("features_fno:SPLT", "features_delivery:SPLT"))], rep.allowed


def test_second_split_one_baselined_one_new_only_the_new_one_is_counted(tmp_path):
    g = W.G(tmp_path)
    g.events["SPLT"].append(("2026-10-05", 0.2, "split"))
    g.build(W.ALL, extra_actions=BONS_ANNOUNCED)
    g.snapshot()
    _new_split(g)
    rep = g.verify()
    assert rep.failures == [], rep.failures
    (line,) = _adj_allowed(rep, "SPLT")
    assert NEW_EX in line and "2026-10-05" not in line and "reproduced" in line, line


def test_a_new_bonus_is_admitted_and_reproduced(plain):
    plain.events["BONS"].append(("2026-10-20", 0.5, "bonus"))
    plain.build(LATER)
    rep = plain.verify()
    assert rep.failures == [], rep.failures
    (line,) = _adj_allowed(rep, "BONS")
    assert "reproduced" in line and "bonus" in line


# ------------------------------------------------------------------------------------------------------------- fails, naming the check
def test_adj_close_off_by_1e_6_after_the_split_fails_naming_f(plain):
    _new_split(plain)
    _nudge(plain, "SPLT", "ADJ_CLOSE", 1e-6)
    rep = plain.verify()
    lines = _adj_lines(rep, "SPLT")
    assert len(lines) == 1 and "(f)" in lines[0], rep.failures
    assert rep.kinds["new-action adjusted"] == 0


def test_a_late_published_action_dated_on_or_before_B_beside_a_new_bonus_fails_naming_c(plain):
    """BONS's bonus (ex 2026-10-20) is genuinely new; the file also gained a split dated 2026-10-12 (<= B) that was not in the snapshot."""
    plain.events["BONS"].append(("2026-10-20", 0.5, "bonus"))
    plain.build(LATER, extra_actions={"BONS": [("2026-10-12", 0.5, "split")]})
    rep = plain.verify()
    lines = _adj_lines(rep, "BONS")
    assert len(lines) == 1 and "(c)" in lines[0], rep.failures
    assert not _adj_allowed(rep, "BONS")


def test_raw_open_changed_on_a_history_row_of_a_new_action_symbol_fails_naming_raw(plain):
    _new_split(plain)
    path = plain.adjusted / "SPLT.parquet"
    df = pd.read_parquet(path)
    i = df.index[pd.to_datetime(df["DATE"]) <= pd.Timestamp(W.CUTOFF)][7]
    df.loc[i, "OPEN"] = df.loc[i, "OPEN"] + 0.5
    df.to_parquet(path)
    rep = plain.verify()
    lines = _adj_lines(rep, "SPLT")
    assert len(lines) == 1 and "(raw)" in lines[0], rep.failures
    assert not _adj_allowed(rep, "SPLT")


def test_announced_but_not_effective_action_gives_no_allowance_and_a_changed_adj_fails(plain):
    plain.build(W.ALL, extra_actions={**BONS_ANNOUNCED, "SPLT": [("2026-10-23", 0.5, "split")]})
    _nudge(plain, "SPLT", "ADJ_CLOSE", 0.05)
    rep = plain.verify()
    assert _adj_lines(rep, "SPLT"), rep.failures
    assert rep.kinds["new-action adjusted"] == 0


def test_an_adjusted_change_without_any_new_action_still_fails(plain):
    _nudge(plain, "OTHR", "ADJ_CLOSE", 0.05)
    rep = plain.verify()
    assert _adj_lines(rep, "OTHR"), rep.failures
    assert rep.kinds["new-action adjusted"] == 0


# ------------------------------------------------------------------------------------------------------------- never a crash
def _checker(g):
    index = D._index(g)
    src = g.sources()
    window, _, _ = hg.new_action_window(index, src)
    return hg.DerivedChecker(src, pd.Timestamp(index["cutoff"]), window)


def test_a_missing_actions_file_for_an_allowed_symbol_fails_without_a_crash(plain):
    _new_split(plain)
    (plain.actions / "SPLT.parquet").unlink()
    rep = hg.Report()
    old = json.loads((plain.out / "adjusted.json").read_text(encoding="utf-8"))["units"]["SPLT"]
    new = hg.compute_units("adjusted", plain.sources(), W.CUTOFF, None)["SPLT"]
    hg._compare_units("adjusted", "SPLT", old, new, {"SPLT"}, hg.adjusted_columns(), rep, derived=_checker(plain))
    assert len(rep.failures) == 1 and "no corporate-actions file" in rep.failures[0], rep.failures
    assert rep.kinds["new-action adjusted"] == 0


def test_a_reproduction_that_raises_is_not_an_allowance(plain, monkeypatch):
    _new_split(plain)

    def boom(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr(ap, "apply_backward_adjustment", boom)
    rep = plain.verify()
    lines = _adj_lines(rep, "SPLT")
    assert len(lines) == 1 and "not reproduced" in lines[0] and "boom" in lines[0], rep.failures
    assert rep.kinds["new-action adjusted"] == 0


def test_a_missing_adjusted_snapshot_unit_or_empty_inputs_fail_cleanly(plain):
    _new_split(plain)
    chk = _checker(plain)
    ok, why = chk.check_adjusted("NOSUCH")
    assert not ok and why


# ------------------------------------------------------------------------------------------------------------- one load per symbol
def test_raw_and_actions_are_loaded_once_per_symbol_and_shared(plain, monkeypatch):
    _new_split(plain)
    chk = _checker(plain)
    seen = []
    real = pd.read_parquet

    def counting(path, *a, **k):
        seen.append(Path(str(path)).parent.name + "/" + Path(str(path)).name)
        return real(path, *a, **k)

    monkeypatch.setattr(pd, "read_parquet", counting)
    assert chk.check_adjusted("SPLT")[0]
    assert chk.check_adjusted("SPLT")[0]
    assert seen.count("adj/SPLT.parquet") == 1 and seen.count("ca/SPLT.parquet") == 1, seen


# ------------------------------------------------------------------------------------------------------------- a timezone in B
TZ_VALUES = ["2026-10-16T00:00:00+05:30", "2026-10-16T00:00:00Z", "2026-10-16T00:00:00+00:00", "2026-10-16 00:00:00-04:00"]


@pytest.mark.parametrize("value", TZ_VALUES)
def test_a_timezone_in_the_index_is_one_failure_line_not_a_crash(plain, value):
    index = D._index(plain)
    index["last_price_date"] = value
    D._write_index(plain, index)
    _new_split(plain)
    rep = plain.verify()
    D._one_closed_failure(rep)
    assert "wrong" in [f for f in rep.failures if "last price date" in f][0]


@pytest.mark.parametrize("value", TZ_VALUES)
def test_a_timezone_in_the_correction_file_is_one_failure_line_not_a_crash(plain, monkeypatch, tmp_path, value):
    D._legacy(plain, monkeypatch, tmp_path, last_price_date=value)
    _new_split(plain)
    rep = plain.verify()
    D._one_closed_failure(rep)


@pytest.mark.parametrize("value", TZ_VALUES)
def test_a_timezone_even_with_no_new_action_is_one_line(plain, value):
    index = D._index(plain)
    index["last_price_date"] = value
    D._write_index(plain, index)
    rep = plain.verify()
    D._one_closed_failure(rep)


def test_snapshot_price_date_rejects_a_timezone():
    b, why, wrong = hg.snapshot_price_date({"last_price_date": "2026-10-16T00:00:00+05:30"})
    assert b is None and wrong and "timezone" in why


# ------------------------------------------------------------------------------------------------------------- a timezone in L
@pytest.mark.parametrize("tz", ["UTC", "Asia/Kolkata"])
def test_a_timezone_aware_L_is_one_failure_line_not_a_crash(plain, tz):
    """bhavcopy DATE stored tz-aware: _market_last_date returns an aware L. It is a wrong L (never localised): the single item-4 line."""
    _new_split(plain)
    for f in plain.bhav.glob("*.parquet"):
        df = pd.read_parquet(f)
        df["DATE"] = pd.to_datetime(df["DATE"]).dt.tz_localize(tz)
        df.to_parquet(f)
    rep = plain.verify()
    line = D._one_closed_failure(rep)
    assert "wrong" in line and "timezone" in line, rep.failures
