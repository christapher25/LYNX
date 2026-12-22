"""TESTER edge cases for R20-13 (future-dated actions; the new-action derived rule of scripts/history_guard.py, with Addendum 1).
Synthetic tmp_path worlds only, built with the production code through DEV-A's world G."""
from __future__ import annotations

import datetime as dt
import json

import numpy as np
import pandas as pd
import pytest

from data import adjust_prices as ap
from scripts import history_guard as hg
import importlib

_dev = importlib.import_module("tests.test_R20-13_future_actions")      # the module name has a hyphen
CUTOFF, DAYS, NEW_DERIVED, Lines = _dev.CUTOFF, _dev.DAYS, _dev.NEW_DERIVED, _dev.Lines
_actions, _adjust_dirs, _fails, _panel, _split = _dev._actions, _dev._adjust_dirs, _dev._fails, _dev._panel, _dev._split
g = _dev.g                                                                # the fixture


def _ex(g, sym):
    return pd.read_parquet(g.actions / f"{sym}.parquet")


def _add_actions(g, sym, rows):
    cur = _ex(g, sym)
    add = pd.DataFrame({"symbol": sym, "ex_date": [r[0] for r in rows], "action_type": [r[2] for r in rows],
                        "raw_subject": [f"tester {j}" for j in range(len(rows))], "adjustment_factor": [r[1] for r in rows]})
    pd.concat([cur, add], ignore_index=True).to_parquet(g.actions / f"{sym}.parquet")


def _rerun(g):
    """adjust_prices.main + the feature blocks on the files as they are now (raw data untouched)."""
    with pytest.MonkeyPatch.context() as mp:
        from features.blocks import delivery as dl
        mp.setattr(ap, "BHAVCOPY_DIR", g.bhav)
        mp.setattr(ap, "ACTIONS_DIR", g.actions)
        mp.setattr(ap, "OUTPUT_DIR", g.adjusted)
        mp.setattr(ap, "LOG_DIR", g.logs)
        mp.setattr(dl, "ADJUSTED_PRICES_DIR", g.adjusted)
        ap.main()
    g.build_features()


def _admitted(rep, sym):
    return [a for a in rep.allowed if f":{sym}:" in a and "reproduced exactly" in a]


# R20-16: the adjusted unit is admitted only when reproduced too, so one new action admits exactly these three units
UNITS = ["adjusted", "features_delivery", "features_fno"]


def _units(lines):
    return sorted(line.split(":", 1)[0] for line in lines)


# ================================================================================================ Part 2: the guard rule
def test_action_dated_exactly_on_the_cutoff_does_not_qualify(g):
    """ex == cutoff is history, not a new action: the rule must not run for it (only ex > cutoff qualifies)."""
    g.build(pd.bdate_range("2026-08-03", "2026-10-16"), extra_actions={"SPLT": [(CUTOFF, 0.5, "bonus")]})
    rep = g.verify()
    hits = _fails(rep, "features_fno:SPLT") + _fails(rep, "features_delivery:SPLT")
    assert hits and all("(a)" in f for f in hits), rep.failures
    assert rep.kinds[NEW_DERIVED] == 0


def test_raw_volume_changed_in_the_adjusted_file_fails_even_when_adjusted_is_not_verified(g):
    """Addendum 1: raw columns are taken from the adjusted file only after they are checked against the snapshot. With --only on the
    feature datasets nothing else would see the tamper."""
    _split(g)

    def tamper(d):
        row = d.index[d["DATE"] == pd.Timestamp("2026-09-10")][0]
        d.loc[row, "VOLUME"] = d.loc[row, "VOLUME"] * 2           # ADJ_VOLUME kept: the factor of that row halves
    g.edit(g.adjusted / "SPLT.parquet", tamper)
    g.build_features()
    rep = g.verify(only=["features_fno", "features_delivery"])
    hits = _fails(rep, "features_fno:SPLT") + _fails(rep, "features_delivery:SPLT")
    assert len(hits) == 2 and rep.kinds[NEW_DERIVED] == 0, rep.failures
    assert all("new-action derived rule" in f for f in hits)


def test_raw_change_on_a_post_cutoff_row_only_is_still_admitted(g):
    """No false failure: rows after the cutoff are never compared, and history features do not look forward."""
    _split(g)
    g.edit(g.adjusted / "SPLT.parquet", lambda d: d.__setitem__("CLOSE", d["CLOSE"].where(d["DATE"] != d["DATE"].max(), 1.0)))
    rep = g.verify()
    assert rep.failures == [], rep.failures
    assert rep.kinds[NEW_DERIVED] == 2 and _units(_admitted(rep, "SPLT")) == UNITS


def test_current_adj_close_one_ulp_off_fails_although_the_adjusted_rule_exempts_it(g):
    """(f) covers every ADJ_ column over the history rows, not only ADJ_VOLUME (the one the features use)."""
    _split(g)

    def tamper(d):
        row = d.index[d["DATE"] == pd.Timestamp("2026-09-15")][0]
        d.loc[row, "ADJ_CLOSE"] = np.nextafter(d.loc[row, "ADJ_CLOSE"], np.inf)
    g.edit(g.adjusted / "SPLT.parquet", tamper)
    rep = g.verify()
    own = _fails(rep, "adjusted:SPLT")                                       # R20-16: the tamper fails at the adjusted unit itself
    assert len(own) == 1 and "(f)" in own[0], rep.failures
    assert not [a for a in rep.allowed if ":SPLT:" in a], rep.allowed         # and no feature unit is admitted either
    hits = _fails(rep, "features_fno:SPLT") + _fails(rep, "features_delivery:SPLT")
    assert len(hits) == 2 and all("(f)" in f for f in hits), rep.failures
    assert rep.kinds[NEW_DERIVED] == 0


def test_no_adjusted_unit_in_the_snapshot_fails(g):
    _split(g)
    snap = json.loads((g.out / "adjusted.json").read_text())
    del snap["units"]["SPLT"]
    (g.out / "adjusted.json").write_text(json.dumps(snap))
    rep = g.verify(only=["features_fno"])
    assert any("no adjusted unit in the snapshot" in f for f in _fails(rep, "features_fno:SPLT")), rep.failures
    assert rep.kinds[NEW_DERIVED] == 0


def test_adjusted_snapshot_file_missing_fails_closed(g):
    _split(g)
    (g.out / "adjusted.json").unlink()
    rep = g.verify(only=["features_fno"])
    assert any("not reproduced (" in f for f in _fails(rep, "features_fno:SPLT")), rep.failures
    assert rep.kinds[NEW_DERIVED] == 0


def test_raw_fno_input_changed_in_history_fails_on_the_snapshot_side(g):
    """Raw F&O files are not a guarded dataset. A changed history row, carried consistently into the stored features, passes (e)
    and must be caught by (d) (exact snapshot digest)."""
    _split(g)
    p = g.fnob / "2026-09-10.parquet"
    df = pd.read_parquet(p)
    m = (df["SYMBOL"] == "SPLT") & (df["INSTRUMENT"] == "FUTSTK")
    df.loc[m, "OPEN_INT"] = df.loc[m, "OPEN_INT"] * 2          # both expiries: the roll share stays exact
    df.to_parquet(p)
    g.build_features()
    rep = g.verify(only=["features_fno"])
    assert any("(d)" in f and "snapshot digest" in f for f in _fails(rep, "features_fno:SPLT")), rep.failures
    assert all(hg.NEW_ACTION_LABEL in f for f in _fails(rep, "features_fno:SPLT"))
    assert rep.kinds[NEW_DERIVED] == 0


def test_reached_split_plus_future_split_built_by_new_code_is_admitted(g):
    """SPLT has a real split (reached) and an announced one after the last price date: adjust_prices skips the future one, and the
    guard rebuilds the current side with the reached actions only."""
    g.events["SPLT"].append(("2026-10-05", 0.2, "split"))
    g.build(pd.bdate_range("2026-08-03", "2026-10-16"), extra_actions={"SPLT": [("2026-10-30", 0.5, "bonus")]})
    rep = g.verify()
    assert rep.failures == [], rep.failures
    adm = _admitted(rep, "SPLT")
    assert _units(adm) == UNITS and all("2026-10-05" in a and "2026-10-30" not in a for a in adm)


def test_reached_split_plus_future_split_applied_by_the_old_code_fails(g):
    """Same files, but the current adjusted history carries the future split too (what the old adjust_prices did)."""
    g.events["SPLT"].append(("2026-10-05", 0.2, "split"))
    g.build(pd.bdate_range("2026-08-03", "2026-10-16"), extra_actions={"SPLT": [("2026-10-30", 0.5, "bonus")]})
    raw = pd.read_parquet(g.adjusted / "SPLT.parquet")
    raw = raw[[c for c in raw.columns if c not in hg.adjusted_columns()]]
    every = _ex(g, "SPLT").dropna(subset=["adjustment_factor"])[["ex_date", "adjustment_factor", "action_type"]].sort_values("ex_date")
    ap.apply_backward_adjustment(raw, every).to_parquet(g.adjusted / "SPLT.parquet")
    g.build_features()
    rep = g.verify()
    hits = _fails(rep, "features_fno:SPLT") + _fails(rep, "features_delivery:SPLT")
    assert len(hits) == 2 and all("(f)" in f for f in hits), rep.failures


@pytest.mark.parametrize("spelling", [" Split ", "SPLIT", "Bonus"])
def test_type_spelling_is_normalised(g, spelling):
    _split(g)
    g.edit(g.actions / "SPLT.parquet", lambda d: d.__setitem__("action_type", d["action_type"].where(d["raw_subject"] == "subject 0", spelling)))
    rep = g.verify()
    assert rep.failures == [], rep.failures
    assert rep.kinds[NEW_DERIVED] == 2


@pytest.mark.parametrize("kind", ["consolidation", "stock split", "rights", "demerger", "nan"])
def test_other_factor_bearing_types_do_not_qualify(g, kind):
    _split(g)
    g.edit(g.actions / "SPLT.parquet", lambda d: d.__setitem__("action_type", d["action_type"].where(d["raw_subject"] == "subject 0", kind)))
    rep = g.verify()
    hits = _fails(rep, "features_fno:SPLT") + _fails(rep, "features_delivery:SPLT")
    assert len(hits) == 2 and all("(a)" in f and "not a split or bonus" in f for f in hits), rep.failures


def test_action_type_missing_does_not_qualify(g):
    _split(g)
    g.edit(g.actions / "SPLT.parquet", lambda d: d.__setitem__("action_type", d["action_type"].where(d["raw_subject"] == "subject 0", None)))
    rep = g.verify()
    hits = _fails(rep, "features_fno:SPLT")
    assert hits and rep.kinds[NEW_DERIVED] == 0, rep.failures


def test_undated_factor_row_next_to_a_reached_split_neither_crashes_nor_counts(g):
    _split(g)
    _add_actions(g, "SPLT", [(pd.NaT, 0.5, "bonus")])
    _rerun(g)
    rep = g.verify(only=["features_fno", "features_delivery"])     # corporate_actions itself rightly fails: an undated row is history
    assert rep.failures == [], rep.failures
    assert all("NaT" not in a for a in _admitted(rep, "SPLT")) and rep.kinds[NEW_DERIVED] == 2


def test_last_price_date_counts_eq_rows_only(g):
    """A later non-EQ bhavcopy row must not make an announced split look reached (adjust_prices reads EQ rows only)."""
    g.build(pd.bdate_range("2026-08-03", "2026-10-16"), extra_actions={"SPLT": [("2026-10-20", 0.2, "split")]})
    pd.DataFrame([{"SYMBOL": "SPLT", "SERIES": "BE", "DATE": pd.Timestamp("2026-10-20"), "OPEN": 1.0, "HIGH": 1.0, "LOW": 1.0,
                   "CLOSE": 1.0, "LAST": 1.0, "PREV_CLOSE": 1.0, "VOLUME": 5}]).to_parquet(g.bhav / "2026-10-20.parquet")
    hg_last = hg._market_last_date(g.bhav)
    assert hg_last == pd.Timestamp("2026-10-16")
    rep = g.verify()
    assert rep.failures == [] and rep.kinds[NEW_DERIVED] == 0, rep.failures   # skipped by adjust_prices: nothing changed


def test_guard_and_adjust_prices_agree_once_the_date_is_reached(g):
    """The next run after the ex-date: adjust_prices applies it with no other step, and the guard admits the result."""
    g.events["SPLT"].append(("2026-10-12", 0.2, "split"))
    g.build(pd.bdate_range("2026-08-03", "2026-10-09"))                      # the split is announced, market not there yet
    assert not _admitted(g.verify(), "SPLT")
    g.build(pd.bdate_range("2026-08-03", "2026-10-16"))                      # market reaches and passes the ex-date
    rep = g.verify()
    assert rep.failures == [], rep.failures
    assert _units(_admitted(rep, "SPLT")) == UNITS


# ================================================================================================ Part 1: adjust_prices
def test_process_symbol_without_last_date_uses_the_whole_panel_not_the_symbol(tmp_path):
    """The public fallback (last_date=None) must also be the market's date: a suspended symbol inside a full panel."""
    with _adjust_dirs(tmp_path) as (actions, out):
        _actions([(pd.Timestamp("2026-12-04"), 0.5, "bonus")]).to_parquet(actions / "SUSP.parquet")
        panel = pd.concat([_panel("SUSP", DAYS[DAYS <= pd.Timestamp("2026-12-01")]), _panel("LIVE", DAYS)], ignore_index=True)
        res = ap.process_symbol("SUSP", panel, Lines())
        adj = pd.read_parquet(out / "SUSP.parquet")
    assert adj["ADJUSTMENT_APPLIED"].all() and res["actions_skipped"] == []


def test_one_day_after_the_last_date_is_skipped_with_symbol_date_type_and_factor(tmp_path):
    with _adjust_dirs(tmp_path) as (actions, out):
        _actions([(pd.Timestamp("2026-12-08"), 0.25, "bonus")]).to_parquet(actions / "X.parquet")
        log = Lines()
        res = ap.process_symbol("X", _panel("X", DAYS), log, last_date=pd.Timestamp("2026-12-07"))
        adj = pd.read_parquet(out / "X.parquet")
    assert not adj["ADJUSTMENT_APPLIED"].any() and res["actions_applied"] == 0
    line = [l for l in log.lines if "skipped" in l]
    assert len(line) == 1 and all(s in line[0] for s in ("X", "2026-12-08", "bonus", "0.25")), log.lines


def test_ex_date_as_python_date_objects(tmp_path):
    acts = _actions([(dt.date(2026, 12, 7), 0.5, "bonus"), (dt.date(2026, 12, 8), 0.2, "split")])
    applied, skipped = ap.split_reached_actions(acts, pd.Timestamp("2026-12-07"))
    assert list(applied["adjustment_factor"]) == [0.5] and list(skipped["adjustment_factor"]) == [0.2]


def test_last_date_with_a_time_of_day_still_reaches_that_day(tmp_path):
    acts = _actions([(pd.Timestamp("2026-12-07"), 0.5, "bonus")])
    applied, skipped = ap.split_reached_actions(acts, pd.Timestamp("2026-12-07 15:30"))
    assert len(applied) == 1 and skipped.empty


def test_unparseable_ex_date_is_skipped_not_raised(tmp_path):
    acts = _actions([("not a date", 0.5, "bonus"), ("2026-12-01", 0.2, "split")])
    applied, skipped = ap.split_reached_actions(acts, pd.Timestamp("2026-12-07"))
    assert list(applied["adjustment_factor"]) == [0.2] and list(skipped["adjustment_factor"]) == [0.5]


def test_symbol_without_an_action_file_is_unchanged(tmp_path):
    with _adjust_dirs(tmp_path) as (actions, out):
        res = ap.process_symbol("NOACT", _panel("NOACT", DAYS), Lines(), last_date=DAYS[-1])
        adj = pd.read_parquet(out / "NOACT.parquet")
    assert res["status"] == "ok" and res["actions_applied"] == 0 and res["actions_skipped"] == []
    assert not adj["ADJUSTMENT_APPLIED"].any()


def test_main_with_no_future_action_logs_a_zero_total(tmp_path):
    with _adjust_dirs(tmp_path) as (actions, out), pytest.MonkeyPatch.context() as mp:
        _actions([(pd.Timestamp("2026-11-30"), 0.5, "bonus")]).to_parquet(actions / "A.parquet")
        panel = _panel("A", DAYS)
        mp.setattr(ap, "load_all_bhavcopy", lambda: panel)
        log = Lines()
        mp.setattr(ap, "get_logger", lambda *a, **k: log)
        ap.main()
    assert any(l.startswith("0 future-dated") for l in log.lines), log.lines
    assert any("Last price date on disk: 2026-12-07" in l for l in log.lines), log.lines
