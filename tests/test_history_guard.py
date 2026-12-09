"""Tests for scripts/history_guard.py: snapshot/verify of history (rows dated <= cutoff) across the derived outputs.

Fixtures are tiny hand-built Parquet trees under tmp_path; the Postgres indicators reader is injected.
"""
import hashlib
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from scripts import history_guard as hg

CUTOFF = "2026-09-29"
DATES = pd.to_datetime(["2026-09-24", "2026-09-25", "2026-09-28", "2026-09-29"])
LATER = pd.to_datetime(["2026-09-30", "2026-10-01"])
ADJ_COLS = ("ADJ_OPEN", "ADJ_HIGH", "ADJ_LOW", "ADJ_CLOSE", "ADJ_LAST", "ADJ_PREV_CLOSE")


def _prices(symbol, dates, base=100.0):
    n = len(dates)
    close = base + np.arange(n, dtype=float)
    return pd.DataFrame({
        "SYMBOL": symbol, "SERIES": "EQ", "DATE": dates,
        "OPEN": close - 1, "HIGH": close + 1, "LOW": close - 2, "CLOSE": close, "LAST": close, "PREV_CLOSE": close - 0.5,
        "VOLUME": np.arange(n) * 10 + 1000,
        "ADJ_CLOSE": close, "ADJ_OPEN": close - 1, "ADJ_HIGH": close + 1, "ADJ_LOW": close - 2, "ADJ_LAST": close,
        "ADJ_PREV_CLOSE": close - 0.5, "ADJ_VOLUME": (np.arange(n) * 10 + 1000).astype(float),
        "ADJUSTMENT_APPLIED": False,
    })


def _action(symbol, ex_date, factor):
    return pd.DataFrame({"symbol": [symbol], "ex_date": pd.to_datetime([ex_date]), "action_type": ["split"],
                         "raw_subject": ["x"], "adjustment_factor": [factor]})


def _feature(symbol, dates):
    return pd.DataFrame({"symbol": symbol, "date": dates, "delivery_pct": np.linspace(10, 20, len(dates)),
                         "is_missing_delivery": False})


def _indicators(dates):
    return pd.DataFrame({"date": dates, "rsi_14": np.linspace(30, 60, len(dates)), "atr_14": np.linspace(1, 2, len(dates))})


class World:
    def __init__(self, root: Path):
        self.root = root
        self.actions, self.adjusted = root / "actions", root / "adjusted"
        self.universe, self.features, self.out = root / "universe", root / "features", root / "guard"
        self.bhav = root / "bhav"
        for d in (self.actions, self.adjusted, self.universe, self.features / "delivery", self.features / "flows", self.bhav):
            d.mkdir(parents=True)
        self.reach(CUTOFF)  # R20-15: the last price date on disk (B at snapshot time) is the cutoff
        self.ind = {}
        all_dates = DATES.append(LATER)
        for sym, base in (("AAA", 100.0), ("BBB", 200.0)):
            _prices(sym, all_dates, base).to_parquet(self.adjusted / f"{sym}.parquet")
            _feature(sym, all_dates).to_parquet(self.features / "delivery" / f"{sym}.parquet")
            _action(sym, "2020-01-01", np.nan).to_parquet(self.actions / f"{sym}.parquet")
            self.ind[sym] = _indicators(all_dates)
        pd.DataFrame({"date": all_dates, "fii": np.arange(len(all_dates), dtype=float)}).to_parquet(self.features / "flows" / "fii.parquet")
        pd.DataFrame({"SYMBOL": ["AAA", "BBB", "OLD"], "RANK": [1, 2, 3], "AVG_TURNOVER": [3.0, 2.0, 1.0],
                      "FIRST_DATE": pd.to_datetime(["2000-01-01"] * 3),
                      "LAST_DATE": pd.to_datetime(["2026-09-29", "2026-09-29", "2024-01-01"]),
                      "IS_DELISTED": [False, False, True], "TERMINAL_VALUE": [np.nan, np.nan, 5.0]}).to_parquet(self.universe / "2026.parquet")

    def reach(self, day):
        """R20-15: the market reaches `day` (a bhavcopy file whose newest EQ DATE is `day`): the last price date L moves to it."""
        pd.DataFrame({"SERIES": ["EQ"], "DATE": [pd.Timestamp(day)]}).to_parquet(self.bhav / f"{pd.Timestamp(day).date()}.parquet")

    def sources(self):
        return hg.Sources(actions_dir=self.actions, adjusted_dir=self.adjusted, universe_dir=self.universe,
                          features_dir=self.features, out_dir=self.out, bhavcopy_dir=self.bhav,
                          indicator_reader=lambda cutoff: ((s, d[d["date"] <= pd.Timestamp(cutoff)]) for s, d in sorted(self.ind.items())))

    def snapshot(self):
        hg.snapshot(CUTOFF, self.sources())

    def verify(self):
        return hg.verify(self.sources())

    def edit(self, path: Path, fn):
        df = pd.read_parquet(path)
        fn(df)
        df.to_parquet(path)

    def set_value(self, path: Path, row, col, value):
        self.edit(path, lambda d: d.loc.__setitem__((row, col), value))

    def new_split(self, symbol, factor=0.5, apply_to_prices=True):
        """A post-cutoff split, reached (R20-15: L moves to its ex-date): the action file keeps its old row and gains a new one;
        prices adjust backward."""
        self.reach("2026-10-01")
        pd.concat([_action(symbol, "2020-01-01", np.nan), _action(symbol, "2026-10-01", factor)],
                  ignore_index=True).to_parquet(self.actions / f"{symbol}.parquet")
        if not apply_to_prices:
            return

        def adj(d):
            m = d["DATE"] < pd.Timestamp("2026-10-01")
            for c in ADJ_COLS:
                d.loc[m, c] = d.loc[m, c] * factor
            d.loc[m, "ADJ_VOLUME"] = d.loc[m, "ADJ_VOLUME"] / factor
            d.loc[m, "ADJUSTMENT_APPLIED"] = True
        self.edit(self.adjusted / f"{symbol}.parquet", adj)


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    w.snapshot()
    return w


def failing_text(report):
    return " | ".join(str(f) for f in report.failures)


def test_clean_verify_passes(world):
    r = world.verify()
    assert r.failures == [] and r.allowed == []


def test_snapshot_writes_one_file_per_dataset_under_out_dir_only(tmp_path):
    w = World(tmp_path)
    before = {p: hashlib.md5(p.read_bytes()).hexdigest() for p in tmp_path.rglob("*.parquet")}
    w.snapshot()
    after = {p: hashlib.md5(p.read_bytes()).hexdigest() for p in tmp_path.rglob("*.parquet")}
    assert before == after
    names = {p.stem for p in w.out.glob("*.json")}
    assert {"corporate_actions", "adjusted", "universe", "features_delivery", "features_flows", "indicators"} <= names
    assert {p.parent for p in tmp_path.rglob("*.json")} == {w.out}


def test_new_rows_after_cutoff_are_fine(world):
    p = world.adjusted / "AAA.parquet"
    pd.concat([pd.read_parquet(p), _prices("AAA", pd.to_datetime(["2026-10-05"]))], ignore_index=True).to_parquet(p)
    world.ind["AAA"] = pd.concat([world.ind["AAA"], _indicators(pd.to_datetime(["2026-10-05"]))], ignore_index=True)
    assert world.verify().failures == []


def test_changed_value_after_cutoff_is_ignored(world):
    world.edit(world.adjusted / "AAA.parquet", lambda d: d.__setitem__("CLOSE", np.where(d["DATE"] > CUTOFF, 1.0, d["CLOSE"])))
    assert world.verify().failures == []


def test_new_symbol_with_only_post_cutoff_rows_is_fine(world):
    _prices("NEW", LATER).to_parquet(world.adjusted / "NEW.parquet")
    assert world.verify().failures == []


# ---- mutants: each must fail ----------------------------------------------------------------------
def test_mutant_unadjusted_value_changed(world):
    world.set_value(world.adjusted / "AAA.parquet", 1, "CLOSE", 999.0)
    r = world.verify()
    assert r.failures and "AAA" in failing_text(r) and "CLOSE" in failing_text(r)


def test_mutant_adjusted_value_changed_without_new_action(world):
    world.set_value(world.adjusted / "AAA.parquet", 1, "ADJ_CLOSE", 999.0)
    r = world.verify()
    assert r.failures and "ADJ_CLOSE" in failing_text(r) and r.allowed == []


def test_mutant_row_deleted_at_or_before_cutoff(world):
    p = world.adjusted / "AAA.parquet"
    pd.read_parquet(p).drop(index=1).reset_index(drop=True).to_parquet(p)
    assert world.verify().failures


def test_mutant_row_deleted_even_with_new_action(world):
    world.new_split("AAA")
    p = world.adjusted / "AAA.parquet"
    pd.read_parquet(p).drop(index=1).reset_index(drop=True).to_parquet(p)
    assert world.verify().failures


def test_mutant_symbol_file_removed(world):
    (world.adjusted / "BBB.parquet").unlink()
    assert world.verify().failures


def test_mutant_new_row_dated_before_cutoff(world):
    p = world.adjusted / "AAA.parquet"
    pd.concat([pd.read_parquet(p), _prices("AAA", pd.to_datetime(["2026-09-26"]))], ignore_index=True).to_parquet(p)
    assert world.verify().failures


def test_mutant_corporate_action_history_changed(world):
    _action("AAA", "2020-01-01", 0.5).to_parquet(world.actions / "AAA.parquet")
    r = world.verify()
    assert r.failures and "corporate_actions" in failing_text(r)


def test_mutant_late_action_dated_before_cutoff_added(world):
    pd.concat([_action("AAA", "2020-01-01", np.nan), _action("AAA", "2026-09-01", 0.5)]).to_parquet(world.actions / "AAA.parquet")
    assert world.verify().failures


def test_mutant_feature_changed(world):
    world.set_value(world.features / "delivery" / "AAA.parquet", 0, "delivery_pct", 99.0)
    r = world.verify()
    assert r.failures and "features_delivery" in failing_text(r)


def test_mutant_market_level_feature_changed(world):
    world.set_value(world.features / "flows" / "fii.parquet", 0, "fii", 99.0)
    assert world.verify().failures


def test_mutant_universe_changed(world):
    world.set_value(world.universe / "2026.parquet", 0, "RANK", 9)
    r = world.verify()
    assert r.failures and "universe" in failing_text(r)


def test_universe_active_row_extending_last_date_is_not_a_failure(world):
    world.set_value(world.universe / "2026.parquet", 0, "LAST_DATE", pd.Timestamp("2026-11-09"))
    assert world.verify().failures == []


def test_mutant_universe_delisted_status_changed(world):
    world.set_value(world.universe / "2026.parquet", 2, "TERMINAL_VALUE", 6.0)
    assert world.verify().failures


def test_mutant_indicator_value_changed(world):
    world.ind["AAA"].loc[1, "rsi_14"] = 1.0
    r = world.verify()
    assert r.failures and "indicators" in failing_text(r)


def test_mutant_indicator_row_deleted(world):
    world.ind["AAA"] = world.ind["AAA"].drop(index=1).reset_index(drop=True)
    assert world.verify().failures


def test_mutant_indicator_null_becomes_zero(tmp_path):
    w = World(tmp_path)
    w.ind["BBB"].loc[0, "rsi_14"] = np.nan
    w.snapshot()
    w.ind["BBB"].loc[0, "rsi_14"] = 0.0
    assert w.verify().failures


# ---- the allowed case -----------------------------------------------------------------------------
def test_allowed_adjusted_change_for_symbol_with_new_action(world):
    world.new_split("AAA")
    r = world.verify()
    assert r.failures == []
    assert len(r.allowed) == 1 and "AAA" in str(r.allowed[0]) and "ADJ_CLOSE" in str(r.allowed[0])


def test_allowed_case_still_fails_if_unadjusted_column_also_changed(world):
    world.new_split("AAA")
    world.set_value(world.adjusted / "AAA.parquet", 0, "CLOSE", 1.0)
    assert world.verify().failures


def test_allowed_case_does_not_cover_other_symbols(world):
    world.new_split("AAA", apply_to_prices=False)
    world.set_value(world.adjusted / "BBB.parquet", 1, "ADJ_CLOSE", 1.0)
    r = world.verify()
    assert r.failures and "BBB" in failing_text(r)


def test_new_action_without_a_factor_does_not_excuse_adjusted_change(world):
    pd.concat([_action("AAA", "2020-01-01", np.nan), _action("AAA", "2026-10-01", np.nan)], ignore_index=True) \
        .to_parquet(world.actions / "AAA.parquet")
    world.set_value(world.adjusted / "AAA.parquet", 1, "ADJ_CLOSE", 1.0)
    assert world.verify().failures


def test_new_action_does_not_excuse_feature_changes(world):
    world.new_split("AAA")
    world.set_value(world.features / "delivery" / "AAA.parquet", 0, "delivery_pct", 99.0)
    assert world.verify().failures


def test_new_action_does_not_excuse_indicator_changes(world):
    world.new_split("AAA")
    world.ind["AAA"].loc[1, "rsi_14"] = 1.0
    assert world.verify().failures


# ---- CLI / hygiene --------------------------------------------------------------------------------
def test_main_exit_codes(world):
    assert hg.main(["verify"], sources=world.sources()) == 0
    world.set_value(world.adjusted / "AAA.parquet", 1, "CLOSE", 999.0)
    assert hg.main(["verify"], sources=world.sources()) == 1


def test_main_snapshot_default_cutoff(tmp_path):
    w = World(tmp_path)
    assert hg.main(["snapshot"], sources=w.sources()) == 0
    assert json.loads((w.out / "adjusted.json").read_text())["cutoff"] == "2026-09-29"


def test_verify_without_snapshot_fails(tmp_path):
    w = World(tmp_path)
    assert hg.main(["verify"], sources=w.sources()) == 1


SRC = Path(hg.__file__).read_text(encoding="utf-8")


def test_module_is_read_only_on_data():
    assert not re.search(r"os\.remove|os\.unlink|\.unlink\(|rmtree|\.rmdir\(|\bDELETE\b|\bUPDATE\b|\bINSERT\b|\bDROP\b|\bTRUNCATE\b", SRC)
    assert not re.search(r"^\s*print\(", SRC, re.M)
    assert "loguru" in SRC


# ---- review fixes ------------------------------------------------------------------------------------
import dataclasses  # noqa: E402


def test_second_snapshot_refuses_to_overwrite_without_force(world):
    before = {p.name: p.read_bytes() for p in world.out.glob("*.json") if p.name != "_index.json"}
    world.set_value(world.adjusted / "AAA.parquet", 1, "CLOSE", 999.0)  # history changed after the baseline
    with pytest.raises(FileExistsError):
        hg.snapshot(CUTOFF, world.sources())
    assert {p.name: p.read_bytes() for p in world.out.glob("*.json") if p.name != "_index.json"} == before
    assert world.verify().failures  # the baseline still catches the change


def test_cli_second_snapshot_exits_1_and_force_rebaselines(world):
    world.set_value(world.adjusted / "AAA.parquet", 1, "CLOSE", 999.0)
    assert hg.main(["snapshot"], sources=world.sources()) == 1
    assert hg.main(["verify"], sources=world.sources()) == 1
    assert hg.main(["snapshot", "--force"], sources=world.sources()) == 0
    assert hg.main(["verify"], sources=world.sources()) == 0


def test_snapshot_refusal_writes_nothing_even_for_a_dataset_that_did_not_exist(world):
    (world.out / "adjusted.json").unlink()  # only one file present; the others exist -> still refuse, nothing rewritten
    mtime = (world.out / "universe.json").stat().st_mtime_ns
    with pytest.raises(FileExistsError):
        hg.snapshot(CUTOFF, world.sources())
    assert not (world.out / "adjusted.json").exists()
    assert (world.out / "universe.json").stat().st_mtime_ns == mtime


def test_index_is_written_with_names_cutoff_and_created_time(world):
    idx = json.loads((world.out / "_index.json").read_text())
    assert idx["cutoff"] == CUTOFF and idx["created"]
    assert {"corporate_actions", "adjusted", "universe", "features_delivery", "features_flows", "indicators"} <= set(idx["datasets"])
    assert idx.get("skipped", []) == []


def test_mutant_deleted_snapshot_json_fails_verify(world):
    (world.out / "adjusted.json").unlink()
    r = world.verify()
    assert r.failures and "adjusted" in failing_text(r)


def test_mutant_missing_index_fails_verify(world):
    (world.out / "_index.json").unlink()
    assert world.verify().failures


def test_mutant_dataset_directory_vanished_fails_verify(world):
    import shutil
    shutil.rmtree(world.features / "flows")
    assert world.verify().failures


def test_dataset_present_now_but_not_in_index_fails(world):
    (world.features / "newblock").mkdir()
    pd.DataFrame({"date": DATES, "x": 1.0}).to_parquet(world.features / "newblock" / "f.parquet")
    r = world.verify()
    assert r.failures and "features_newblock" in failing_text(r)


def test_indicators_missing_because_skip_db_is_a_failure(world):
    r = hg.verify(world.sources(), skip_db=True)
    assert r.failures and "indicators" in failing_text(r)


def test_skipped_snapshot_verified_with_reader_fails_and_with_skip_db_passes(tmp_path):
    w = World(tmp_path)
    no_db = dataclasses.replace(w.sources(), indicator_reader=None)
    hg.snapshot(CUTOFF, no_db)
    assert json.loads((w.out / "_index.json").read_text())["skipped"] == ["indicators"]
    assert "indicators" in failing_text(hg.verify(w.sources()))                 # reader available, index says skipped
    assert hg.verify(no_db, skip_db=True).failures == []                        # consistent skip
    assert hg.verify(w.sources(), skip_db=True).failures == []                  # --skip-db wins even if a reader exists
    assert hg.main(["verify", "--skip-db"], sources=w.sources()) == 0
    assert hg.main(["verify"], sources=w.sources()) == 1


def test_label_on_failures_for_symbols_with_a_new_action_still_fails(world):
    world.new_split("AAA")
    world.set_value(world.features / "delivery" / "AAA.parquet", 0, "delivery_pct", 99.0)
    world.set_value(world.features / "delivery" / "BBB.parquet", 0, "delivery_pct", 99.0)
    r = world.verify()
    label = "symbol has a new corporate action; derived from adjusted columns?"
    aaa = [f for f in r.failures if "features_delivery:AAA" in f]
    bbb = [f for f in r.failures if "features_delivery:BBB" in f]
    assert aaa and label in aaa[0]
    assert bbb and label not in bbb[0]


def test_label_does_not_apply_without_a_factor(world):
    pd.concat([_action("AAA", "2020-01-01", np.nan), _action("AAA", "2026-10-01", np.nan)], ignore_index=True) \
        .to_parquet(world.actions / "AAA.parquet")
    world.set_value(world.features / "delivery" / "AAA.parquet", 0, "delivery_pct", 99.0)
    r = world.verify()
    assert r.failures and "new corporate action" not in failing_text(r)


# ------------------------------------------------------------------ R20-2 (a): empty-column dtype change, corporate_actions only
def _ca_frame(symbol, rows, ratio=None, rec=None):
    """rows: list of ex_date strings. ratio / rec: per-row values or None (all-None object column, like the real files)."""
    n = len(rows)
    ratio = [None] * n if ratio is None else ratio
    rec = [None] * n if rec is None else rec
    return pd.DataFrame({"symbol": [symbol] * n, "ex_date": pd.to_datetime(rows), "action_type": ["dividend"] * n,
                         "raw_subject": ["x"] * n, "adjustment_factor": pd.array([None] * n, dtype=object),
                         "ratio": pd.Series(ratio, dtype=object), "record_date": pd.Series(rec, dtype=object)})


def _ca_world(tmp_path, extra_all_none=True):
    w = World(tmp_path)
    for sym in ("AAA", "BBB"):
        _ca_frame(sym, ["2020-01-01", "2026-09-20"]).to_parquet(w.actions / f"{sym}.parquet")
    return w


def _append_valued_row(path, ex_date="2026-10-05"):
    df = pd.read_parquet(path)
    row = _ca_frame("AAA", [ex_date], ratio=[2.0], rec=[pd.Timestamp("2026-10-04")])
    pd.concat([df.astype(object), row.astype(object)], ignore_index=True).to_parquet(path)


def test_a_fixture_really_changes_stored_type(tmp_path):
    w = _ca_world(tmp_path)
    path = w.actions / "AAA.parquet"
    assert pd.read_parquet(path)["ratio"].dtype == object
    _append_valued_row(path)
    df = pd.read_parquet(path)
    assert df["ratio"].dtype == np.float64 and str(df["record_date"].dtype).startswith("datetime64")


def test_a_T1_empty_column_changing_type_is_allowed(tmp_path):
    w = _ca_world(tmp_path)
    w.snapshot()
    _append_valued_row(w.actions / "AAA.parquet")
    r = w.verify()
    assert r.failures == [], failing_text(r)
    text = " | ".join(r.allowed)
    assert "empty column changed stored type" in text and "ratio" in text and "record_date" in text


def test_a_T1_old_format_snapshot_without_all_null_still_verifies(tmp_path):
    w = _ca_world(tmp_path)
    w.snapshot()
    p = w.out / "corporate_actions.json"
    snap = json.loads(p.read_text())
    for u in snap["units"].values():
        u.pop("all_null", None)
    p.write_text(json.dumps(snap))
    assert w.verify().failures == []
    _append_valued_row(w.actions / "AAA.parquet")
    assert w.verify().failures == []


def test_a_new_snapshot_records_all_null_for_corporate_actions_only(tmp_path):
    w = _ca_world(tmp_path)
    w.snapshot()
    ca = json.loads((w.out / "corporate_actions.json").read_text())
    assert ca["units"]["AAA"]["all_null"] == ["adjustment_factor", "ratio", "record_date"]
    for name in ("adjusted", "features_delivery", "universe", "indicators"):
        for u in json.loads((w.out / f"{name}.json").read_text())["units"].values():
            assert "all_null" not in u


def _retype_all_none_column(path, col):
    df = pd.read_parquet(path)
    df[col] = np.nan  # all-NaN float64: same shape of change, no value
    df.to_parquet(path)


def test_a_T2_same_input_in_adjusted_and_features_still_fails(tmp_path):
    w = World(tmp_path)
    for p in (w.adjusted / "AAA.parquet", w.features / "delivery" / "AAA.parquet"):
        df = pd.read_parquet(p)
        df["xtra"] = pd.Series([None] * len(df), dtype=object)
        df.to_parquet(p)
    w.snapshot()
    for p in (w.adjusted / "AAA.parquet", w.features / "delivery" / "AAA.parquet"):
        _retype_all_none_column(p, "xtra")
    text = failing_text(w.verify())
    assert "adjusted:AAA" in text and "features_delivery:AAA" in text


def test_a_T3_column_with_a_value_at_snapshot_that_is_now_null_fails(tmp_path):
    w = _ca_world(tmp_path)
    _ca_frame("AAA", ["2020-01-01", "2026-09-20"], ratio=[1.0, None]).to_parquet(w.actions / "AAA.parquet")
    w.snapshot()
    _ca_frame("AAA", ["2020-01-01", "2026-09-20"]).to_parquet(w.actions / "AAA.parquet")
    r = w.verify()
    assert "corporate_actions:AAA" in failing_text(r) and "ratio" in failing_text(r)


def test_a_T3_empty_column_that_now_holds_a_history_value_fails(tmp_path):
    w = _ca_world(tmp_path)
    w.snapshot()
    _ca_frame("AAA", ["2020-01-01", "2026-09-20"], ratio=[None, 3.0]).to_parquet(w.actions / "AAA.parquet")
    r = w.verify()
    assert "corporate_actions:AAA" in failing_text(r) and "ratio" in failing_text(r)


def test_a_T4_type_change_plus_removed_history_row_fails(tmp_path):
    w = _ca_world(tmp_path)
    w.snapshot()
    _ca_frame("AAA", ["2020-01-01", "2026-10-05"], ratio=[None, 2.0]).to_parquet(w.actions / "AAA.parquet")  # history row dropped
    assert "row count" in failing_text(w.verify())


def test_a_T4_type_change_plus_changed_ex_date_fails(tmp_path):
    w = _ca_world(tmp_path)
    w.snapshot()
    df = pd.concat([_ca_frame("AAA", ["2020-01-01", "2026-09-21"]).astype(object),
                    _ca_frame("AAA", ["2026-10-05"], ratio=[2.0]).astype(object)], ignore_index=True)
    df.to_parquet(w.actions / "AAA.parquet")
    assert "date column differs" in failing_text(w.verify())


# ------------------------------------------------------------------ R20-2 (c): owner-approved expected changes
def _entry(symbol, ex_date, action_type, factor):
    return {"symbol": symbol, "ex_date": ex_date, "action_type": action_type, "adjustment_factor": factor}


BONUS = _entry("AAA", "2026-09-28", "bonus", 0.5)
DIV = _entry("BBB", "2026-09-23", "dividend", None)


def _write_expected(w, actions, cutoff=CUTOFF, **extra):
    path = w.root / "expected.json"
    path.write_text(json.dumps({"history_cutoff": cutoff, "actions": actions, **extra}))
    return path


def _add_rows(path, *entries, **overrides):
    df = pd.read_parquet(path).astype(object)
    rows = pd.DataFrame({
        "symbol": [e["symbol"] for e in entries], "ex_date": pd.to_datetime([e["ex_date"] for e in entries]),
        "action_type": [e["action_type"] for e in entries], "raw_subject": ["new"] * len(entries),
        "adjustment_factor": pd.Series([e["adjustment_factor"] for e in entries], dtype=object),
        "ratio": pd.Series([None] * len(entries), dtype=object), "record_date": pd.Series([None] * len(entries), dtype=object),
    }).astype(object)
    pd.concat([df, rows], ignore_index=True).to_parquet(path)


def _verify_expected(w, actions, **kw):
    return hg.verify(w.sources(), expected=hg.load_expected(_write_expected(w, actions, **kw)))


def _approved_world(tmp_path):
    w = _ca_world(tmp_path)
    w.snapshot()
    _add_rows(w.actions / "AAA.parquet", BONUS)
    _add_rows(w.actions / "BBB.parquet", DIV)
    return w


def _adj_change(w, symbol):
    w.edit(w.adjusted / f"{symbol}.parquet", lambda d: d.__setitem__("ADJ_CLOSE", d["ADJ_CLOSE"] * 0.5))


def test_c_T5_approved_bonus_and_dividend_pass_and_are_listed(tmp_path):
    w = _approved_world(tmp_path)
    _adj_change(w, "AAA")
    r = _verify_expected(w, [BONUS, DIV])
    assert r.failures == [], failing_text(r)
    added = [a for a in r.allowed if "owner-approved action(s) added" in a]
    assert len(added) == 2 and any("bonus" in a for a in added) and any("dividend" in a for a in added)
    assert any("adjusted:AAA" in a and "owner-approved correction" in a for a in r.allowed)
    assert r.kinds["owner-approved"] == 3


def test_c_T5_dividend_only_symbol_gets_no_adjusted_exemption(tmp_path):
    w = _approved_world(tmp_path)
    _adj_change(w, "BBB")
    r = _verify_expected(w, [BONUS, DIV])
    assert "adjusted:BBB" in failing_text(r)


def test_c_without_the_option_the_added_rows_fail(tmp_path):
    w = _approved_world(tmp_path)
    assert "corporate_actions:AAA" in failing_text(w.verify())


def test_c_T6_approved_row_plus_altered_history_row_fails(tmp_path):
    w = _approved_world(tmp_path)
    w.edit(w.actions / "AAA.parquet", lambda d: d.__setitem__("raw_subject", ["x", "CHANGED", "new"]))
    assert "corporate_actions:AAA" in failing_text(_verify_expected(w, [BONUS, DIV]))


def test_c_T7_expected_entry_not_present_fails(tmp_path):
    w = _ca_world(tmp_path)
    w.snapshot()
    assert "expected action not present" in failing_text(_verify_expected(w, [BONUS]))


def test_c_T7_entry_matching_two_rows_is_ambiguous(tmp_path):
    w = _ca_world(tmp_path)
    w.snapshot()
    _add_rows(w.actions / "AAA.parquet", BONUS, BONUS)
    assert "ambiguous" in failing_text(_verify_expected(w, [BONUS]))


def test_c_T7_unapproved_extra_history_row_beside_an_approved_one_fails(tmp_path):
    w = _approved_world(tmp_path)
    _add_rows(w.actions / "AAA.parquet", _entry("AAA", "2026-09-27", "split", 0.25))
    r = _verify_expected(w, [BONUS, DIV])
    assert "corporate_actions:AAA" in failing_text(r)


def test_c_T7_wrong_cutoff_fails(tmp_path):
    w = _approved_world(tmp_path)
    r = _verify_expected(w, [BONUS, DIV], cutoff="2026-09-28")
    assert "history_cutoff" in failing_text(r)


def test_c_T7_expected_entry_for_symbol_without_a_unit_fails(tmp_path):
    w = _approved_world(tmp_path)
    r = _verify_expected(w, [BONUS, DIV, _entry("ZZZ", "2026-09-01", "dividend", None)])
    assert "ZZZ" in failing_text(r)


def test_c_T7_malformed_json_exits_1_and_bad_entries_are_rejected(tmp_path):
    w = _approved_world(tmp_path)
    bad = w.root / "bad.json"
    bad.write_text("{not json")
    assert hg.main(["verify", "--expected-changes", str(bad)], sources=w.sources()) == 1
    for payload in ({"actions": []}, {"history_cutoff": CUTOFF, "actions": [{"symbol": "AAA"}]},
                    {"history_cutoff": CUTOFF, "actions": "x"}):
        bad.write_text(json.dumps(payload))
        assert hg.main(["verify", "--expected-changes", str(bad)], sources=w.sources()) == 1


def test_c_cli_accepts_approved_changes_and_ignores_extra_keys(tmp_path):
    w = _approved_world(tmp_path)
    _adj_change(w, "AAA")
    path = _write_expected(w, [BONUS, DIV], note="extra keys are ignored")
    assert hg.main(["verify", "--expected-changes", str(path)], sources=w.sources()) == 0


def test_c_float_factor_is_compared_after_rounding(tmp_path):
    w = _ca_world(tmp_path)
    w.snapshot()
    _add_rows(w.actions / "AAA.parquet", _entry("AAA", "2026-09-28", "bonus", 0.1 + 0.2))
    r = _verify_expected(w, [_entry("AAA", "2026-09-28", "bonus", 0.3)])
    assert r.failures == [], failing_text(r)


# ------------------------------------------------------------------ R20-7: owner-approved late fills + one-time dataset exemption
FILL_DATES = ["2026-09-28", "2026-09-29"]
MISSING_VALUES = {"price_band_pct": None, "is_no_band": None, "band_is_inferred": None, "is_missing_circuit_band": True}


def _circ_frame(symbol, missing_dates=FILL_DATES):
    """features_circuits-like rows for every fixture date. Rows on missing_dates hold the MISSING shape (NaN, NaN, NaN, True)."""
    dates = DATES.append(LATER)
    df = pd.DataFrame({"symbol": symbol, "date": dates,
                       "price_band_pct": 20.0, "is_no_band": 0.0, "band_is_inferred": 0.0,
                       "is_missing_circuit_band": False, "hit_upper_circuit": False})
    m = df["date"].isin(pd.to_datetime(missing_dates))
    df.loc[m, ["price_band_pct", "is_no_band", "band_is_inferred"]] = np.nan
    df.loc[m, "is_missing_circuit_band"] = True
    return df


def _circ_world(tmp_path, pre=None):
    w = World(tmp_path)
    (w.features / "circuits").mkdir()
    for sym in ("AAA", "BBB"):
        _circ_frame(sym).to_parquet(w.features / "circuits" / f"{sym}.parquet")
    if pre is not None:
        pre(w)
    w.snapshot()
    return w


def _fill_in(path, dates=FILL_DATES, **overrides):
    """The late sec_list arrives: the band columns of `dates` get their real values."""
    df = pd.read_parquet(path)
    m = df["date"].isin(pd.to_datetime(dates))
    values = {"price_band_pct": 20.0, "is_no_band": 0.0, "band_is_inferred": 0.0, "is_missing_circuit_band": False, **overrides}
    for col, val in values.items():
        df.loc[m, col] = val
    df.to_parquet(path)


def _fill_all(w):
    for sym in ("AAA", "BBB"):
        _fill_in(w.features / "circuits" / f"{sym}.parquet")


def _fills_file(w, dataset="features_circuits", cutoff=CUTOFF, dates=FILL_DATES, missing=MISSING_VALUES, name="fills.json"):
    path = w.root / name
    path.write_text(json.dumps({"history_cutoff": cutoff, "fills": [{"dataset": dataset, "dates": dates, "missing_values": missing}]}))
    return path


def _verify_fills(w, **kw):
    return hg.verify(w.sources(), fills=hg.load_fills(_fills_file(w, **kw)))


def _circuits_failures(report):
    return [f for f in report.failures if f.startswith("features_circuits")]


def test_e_T8_fixture_has_the_real_dtypes(tmp_path):
    w = _circ_world(tmp_path)
    df = pd.read_parquet(w.features / "circuits" / "AAA.parquet")
    assert df["price_band_pct"].dtype == np.float64 and df["is_no_band"].dtype == np.float64
    assert df["is_missing_circuit_band"].dtype == bool


def test_e_T1_two_late_filled_dates_pass_with_the_fills_file_and_fail_without(tmp_path):
    w = _circ_world(tmp_path)
    _fill_all(w)
    assert len(_circuits_failures(w.verify())) == 2                       # without the file: both symbols fail
    r = _verify_fills(w)
    assert r.failures == [], failing_text(r)
    late = [a for a in r.allowed if "late fill" in a]
    assert len(late) == 2 and r.kinds["owner-approved late fill"] == 2
    assert any("features_circuits:AAA" in a and "2026-09-28" in a and "price_band_pct" in a for a in late)


def test_e_a_unit_that_does_not_differ_is_not_touched_or_counted(tmp_path):
    w = _circ_world(tmp_path)
    _fill_in(w.features / "circuits" / "AAA.parquet")                      # only AAA changes
    r = _verify_fills(w)
    assert r.failures == [] and r.kinds["owner-approved late fill"] == 1


def test_e_T2_an_old_real_band_value_that_changed_fails(tmp_path):
    def pre(w):
        _fill_in(w.features / "circuits" / "AAA.parquet", dates=["2026-09-28"], price_band_pct=20.0)   # a REAL band at snapshot
    w = _circ_world(tmp_path, pre)
    _fill_in(w.features / "circuits" / "AAA.parquet", dates=["2026-09-29"])
    _fill_in(w.features / "circuits" / "AAA.parquet", dates=["2026-09-28"], price_band_pct=10.0)      # the old value changed
    r = _verify_fills(w)
    assert "features_circuits:AAA" in failing_text(r) and "price_band_pct" in failing_text(r)


def test_e_T3_a_change_on_a_date_that_is_not_listed_fails(tmp_path):
    def pre(w):
        df = pd.read_parquet(w.features / "circuits" / "AAA.parquet")
        m = df["date"] == pd.Timestamp("2026-09-25")
        df.loc[m, ["price_band_pct", "is_no_band", "band_is_inferred"]] = np.nan
        df.loc[m, "is_missing_circuit_band"] = True
        df.to_parquet(w.features / "circuits" / "AAA.parquet")
    w = _circ_world(tmp_path, pre)
    _fill_in(w.features / "circuits" / "AAA.parquet", dates=FILL_DATES + ["2026-09-25"])
    assert "features_circuits:AAA" in failing_text(_verify_fills(w))


def test_e_T4_a_column_that_is_not_listed_fails(tmp_path):
    w = _circ_world(tmp_path)
    _fill_all(w)
    w.edit(w.features / "circuits" / "AAA.parquet",
           lambda d: d.loc.__setitem__((d["date"] == pd.Timestamp("2026-09-28"), "hit_upper_circuit"), True))
    r = _verify_fills(w)
    assert "features_circuits:AAA" in failing_text(r) and "hit_upper_circuit" in failing_text(r)
    assert not any("features_circuits:BBB" in f for f in r.failures)      # BBB is still fine


def test_e_T5_added_or_removed_history_rows_fail(tmp_path):
    w = _circ_world(tmp_path)
    _fill_all(w)
    path = w.features / "circuits" / "AAA.parquet"
    df = pd.read_parquet(path)
    extra = df.iloc[[0]].copy()
    extra["date"] = pd.Timestamp("2026-09-26")
    pd.concat([df, extra], ignore_index=True).to_parquet(path)            # a row added inside history
    bbb = w.features / "circuits" / "BBB.parquet"
    pd.read_parquet(bbb).iloc[1:].to_parquet(bbb)                          # one removed
    text = failing_text(_verify_fills(w))
    assert "features_circuits:AAA" in text and "features_circuits:BBB" in text and "row count" in text


def test_e_T6_the_same_change_in_a_dataset_that_is_not_listed_fails(tmp_path):
    def pre(w):
        w.edit(w.features / "delivery" / "AAA.parquet",
               lambda d: d.loc.__setitem__((d["date"].isin(pd.to_datetime(FILL_DATES)), "delivery_pct"), np.nan))
    w = _circ_world(tmp_path, pre)
    w.edit(w.features / "delivery" / "AAA.parquet",
           lambda d: d.loc.__setitem__((d["date"].isin(pd.to_datetime(FILL_DATES)), "delivery_pct"), 15.0))
    # the fills file lists features_circuits only, but its admitted columns include delivery_pct so that a guard that
    # applied the fills to EVERY features_* dataset would wrongly accept this change
    r = _verify_fills(w, missing={**MISSING_VALUES, "delivery_pct": None})
    assert "features_delivery:AAA" in failing_text(r)


def test_e_T7_bad_fill_files_fail_closed(tmp_path):
    w = _circ_world(tmp_path)
    bad = w.root / "bad.json"
    bad.write_text("{not json")
    assert hg.main(["verify", "--expected-fills", str(bad)], sources=w.sources()) == 1
    for kwargs in ({"cutoff": "2026-09-28"}, {"dataset": "adjusted"}, {"dataset": "corporate_actions"}):
        assert hg.main(["verify", "--expected-fills", str(_fills_file(w, **kwargs))], sources=w.sources()) == 1
    for payload in ({"fills": []}, {"history_cutoff": CUTOFF, "fills": "x"}, {"history_cutoff": CUTOFF, "fills": [{"dataset": "features_circuits"}]}):
        bad.write_text(json.dumps(payload))
        assert hg.main(["verify", "--expected-fills", str(bad)], sources=w.sources()) == 1
    # a features_ dataset that is not in the snapshot, or not being verified, fails
    assert "features_nothing" in failing_text(hg.verify(w.sources(), fills=hg.load_fills(_fills_file(w, dataset="features_nothing"))))
    r = hg.verify(w.sources(), only=["adjusted"], fills=hg.load_fills(_fills_file(w)))
    assert "features_circuits" in failing_text(r)


def test_e_cli_passes_with_the_fills_file_and_logs_the_late_fill_count(tmp_path):
    from loguru import logger
    w = _circ_world(tmp_path)
    _fill_all(w)
    msgs = []
    sink = logger.add(lambda m: msgs.append(str(m)), level="INFO")
    try:
        assert hg.main(["verify", "--expected-fills", str(_fills_file(w))], sources=w.sources()) == 0
    finally:
        logger.remove(sink)
    assert any("late fill=2" in m for m in msgs)
    assert hg.main(["verify"], sources=w.sources()) == 1                  # and fails without it


def _breadth_world(tmp_path):
    w = World(tmp_path)
    (w.features / "breadth").mkdir()
    pd.DataFrame({"date": DATES.append(LATER), "adv": np.arange(6.0)}).to_parquet(w.features / "breadth" / "daily.parquet")
    w.snapshot()
    w.edit(w.features / "breadth" / "daily.parquet", lambda d: d.__setitem__("adv", d["adv"] + 1))   # the one-time rebuild
    return w


def test_f_T9_an_exempt_dataset_is_not_compared_and_is_announced(tmp_path):
    from loguru import logger
    w = _breadth_world(tmp_path)
    assert "features_breadth" in failing_text(w.verify())                  # fails without the flag
    r = hg.verify(w.sources(), exempt=["features_breadth"])
    assert r.failures == [] and r.exempt == ["features_breadth"]
    msgs = []
    sink = logger.add(lambda m: msgs.append(str(m)), level="INFO")
    try:
        assert hg.main(["verify", "--exempt-dataset", "features_breadth"], sources=w.sources()) == 0
    finally:
        logger.remove(sink)
    assert any("EXEMPT features_breadth: not verified in this run (owner-approved one-time exemption)" in m for m in msgs)
    assert any("exempt datasets=1" in m for m in msgs)


def test_f_T9_only_features_datasets_can_be_exempted(tmp_path):
    # everything is clean except `adjusted`, so the ONLY reason to fail is the refusal to exempt it
    w = World(tmp_path)
    w.snapshot()
    w.edit(w.adjusted / "AAA.parquet", lambda d: d.__setitem__("ADJ_CLOSE", d["ADJ_CLOSE"] * 2))
    assert hg.main(["verify", "--exempt-dataset", "adjusted"], sources=w.sources()) == 1
    r = hg.verify(w.sources(), exempt=["adjusted"])
    assert "only per-symbol features_*" in failing_text(r) and r.exempt == []
    w.edit(w.adjusted / "AAA.parquet", lambda d: d.__setitem__("ADJ_CLOSE", d["ADJ_CLOSE"] / 2))   # adjusted clean again
    assert hg.main(["verify", "--exempt-dataset", "corporate_actions"], sources=w.sources()) == 1  # refused although clean


def test_f_T9_exempt_name_must_be_in_the_index_and_only_that_dataset_is_excused(tmp_path):
    w = _breadth_world(tmp_path)
    assert "features_nothing" in failing_text(hg.verify(w.sources(), exempt=["features_breadth", "features_nothing"]))
    # exempting one dataset does not excuse another
    w.edit(w.features / "delivery" / "AAA.parquet", lambda d: d.__setitem__("delivery_pct", 99.0))
    assert "features_delivery:AAA" in failing_text(hg.verify(w.sources(), exempt=["features_breadth"]))


def test_f_nothing_is_exempt_by_default(tmp_path):
    w = _breadth_world(tmp_path)
    assert hg.main(["verify"], sources=w.sources()) == 1


# ------------------------------------------------------------------ R21-4: owner-approved re-parse (--expected-reparse)
RP_FIELDS = ["adjustment_factor", "action_type", "ratio_new", "ratio_old", "face_value_from", "face_value_to", "dividend_amount",
             "dividend_percent", "parse_confidence"]


def _vals(**kw):
    base = {f: None for f in RP_FIELDS}
    base.update(kw)
    return base


SPLIT_SUBJ, BONUS_SUBJ = "Face Value Split Rs 10 To Rs 5", "Bonus Debentures 1:1"
A_SPLIT = {"symbol": "AAA", "ex_date": "2026-05-10", "raw_subject": SPLIT_SUBJ, "kind": "gain",
           "old": _vals(action_type="split", parse_confidence="low"),
           "new": _vals(adjustment_factor=0.5, action_type="split", face_value_from=10.0, face_value_to=5.0, parse_confidence="high")}
B_BONUS = {"symbol": "BBB", "ex_date": "2025-03-01", "raw_subject": BONUS_SUBJ, "kind": "lose",
           "old": _vals(adjustment_factor=0.5, action_type="bonus", ratio_new=1.0, ratio_old=1.0, parse_confidence="high"),
           "new": _vals(action_type="bonus", ratio_new=1.0, ratio_old=1.0, parse_confidence="low")}


def _rp_column(vals):
    present = [v for v in vals if v is not None]
    if not present or isinstance(present[0], str):
        return pd.Series(vals, dtype=object)                                   # all-None -> null-typed in Arrow, as in the real files
    return pd.Series([np.nan if v is None else v for v in vals], dtype="float64")


def _rp_actions(symbol, rows):
    """rows: (ex_date, raw_subject, field values)."""
    data = {"symbol": [symbol] * len(rows), "ex_date": pd.to_datetime([r[0] for r in rows]),
            "record_date": pd.Series([None] * len(rows), dtype=object), "raw_subject": [r[1] for r in rows]}
    for f in RP_FIELDS:
        data[f] = _rp_column([r[2][f] for r in rows])
    return pd.DataFrame(data)


AGM_ROW = ("2020-01-01", "Annual General Meeting", _vals(action_type="no_action", parse_confidence="high"))
DIV_ROW = ("2026-09-20", "Dividend Rs 2", _vals(action_type="dividend", dividend_amount=2.0, parse_confidence="high"))


def _delivery(symbol, dates):
    n = len(dates)
    return pd.DataFrame({"symbol": symbol, "date": dates, "delivery_pct": np.linspace(10, 20, n), "delivery_pct_chg_5d": np.linspace(0, 1, n),
                         "delivery_pct_chg_20d": np.linspace(0, 2, n), "delivery_qty_ratio_20d": np.linspace(0.8, 1.2, n),
                         "is_missing_delivery": False})


def _fno(symbol, dates):
    n = len(dates)
    return pd.DataFrame({"symbol": symbol, "date": dates, "fut_oi": np.linspace(1e5, 2e5, n), "fut_oi_chg_1d": np.linspace(0, 0.1, n),
                         "fut_oi_chg_5d": np.linspace(0, 0.2, n), "fut_oi_ratio_20d": np.linspace(0.9, 1.1, n),
                         "fut_roll_next_share": 0.3, "opt_pcr_oi": 0.7, "is_missing_fno": False})


def _rp_world(tmp_path, pre=None):
    w = World(tmp_path)
    (w.features / "fno").mkdir()
    all_dates = DATES.append(LATER)
    _prices("CCC", all_dates, 300.0).to_parquet(w.adjusted / "CCC.parquet")
    for sym in ("AAA", "BBB", "CCC"):
        _delivery(sym, all_dates).to_parquet(w.features / "delivery" / f"{sym}.parquet")
        _fno(sym, all_dates).to_parquet(w.features / "fno" / f"{sym}.parquet")
    _rp_actions("AAA", [AGM_ROW, (A_SPLIT["ex_date"], SPLIT_SUBJ, A_SPLIT["old"]), DIV_ROW]).to_parquet(w.actions / "AAA.parquet")
    _rp_actions("BBB", [AGM_ROW, (B_BONUS["ex_date"], BONUS_SUBJ, B_BONUS["old"])]).to_parquet(w.actions / "BBB.parquet")
    _rp_actions("CCC", [AGM_ROW]).to_parquet(w.actions / "CCC.parquet")
    if pre is not None:
        pre(w)
    w.snapshot()
    return w


def _set_fields(path, ex_date, subject, values):
    """What R21-3's apply does to one stored row (a null-typed column takes the value's type)."""
    df = pd.read_parquet(path)
    i = df.index[(df["ex_date"] == pd.Timestamp(ex_date)) & (df["raw_subject"] == subject)]
    assert len(i) == 1
    for f, v in values.items():
        if f not in df.columns:
            continue
        if v is None and df[f].dtype.kind == "f":
            v = np.nan
        elif v is not None and not isinstance(v, str) and df[f].dtype == object and df[f].isna().all():
            df[f] = df[f].astype("float64")
        df.loc[i[0], f] = v
    df.to_parquet(path)


def _apply_rows(w, entries):
    for e in entries:
        _set_fields(w.actions / f"{e['symbol']}.parquet", e["ex_date"], e["raw_subject"], e["new"])


def _readjust_from_actions(w, sym):
    """Rebuild one symbol's ADJ_* columns with the production adjustment from its raw columns and its action file (what adjust_prices
    does after the market reaches a new action)."""
    from data.adjust_prices import apply_backward_adjustment, split_reached_actions
    acts = pd.read_parquet(w.actions / f"{sym}.parquet")
    usable = acts[acts["adjustment_factor"].notna()][["ex_date", "adjustment_factor", "action_type"]].sort_values("ex_date")
    path = w.adjusted / f"{sym}.parquet"
    df = pd.read_parquet(path)
    raw = df[[c for c in df.columns if c not in hg.adjusted_columns()]]
    reached, _ = split_reached_actions(usable, pd.Timestamp(df["DATE"].max()))
    out = apply_backward_adjustment(raw, reached)
    out.to_parquet(path)


def _scale(col, k):
    return lambda d: d.__setitem__(col, d[col] * k)


def _apply_derived(w, symbols, universe=True):
    for sym in symbols:
        w.edit(w.adjusted / f"{sym}.parquet", _scale("ADJ_CLOSE", 0.5))
        w.edit(w.adjusted / f"{sym}.parquet", _scale("ADJ_VOLUME", 2))
        w.edit(w.features / "delivery" / f"{sym}.parquet", _scale("delivery_qty_ratio_20d", 1.1))
        for col in ("fut_oi", "fut_oi_chg_1d", "fut_oi_ratio_20d"):
            w.edit(w.features / "fno" / f"{sym}.parquet", _scale(col, 1.1))
    if universe:
        w.edit(w.universe / "2026.parquet", _scale("AVG_TURNOVER", 1.5))


def _apply_all(w, entries=(A_SPLIT, B_BONUS)):
    _apply_rows(w, entries)
    _apply_derived(w, sorted({e["symbol"] for e in entries}))


def _reparse_file(w, approved=(A_SPLIT, B_BONUS), cutoff=CUTOFF, name="approved.json"):
    path = w.root / name
    path.write_text(json.dumps({"approved_by": "owner, test", "proposal_sha256": "0" * 64, "generated_from_commit": "deadbeef",
                                "history_cutoff": cutoff, "approved": list(approved), "held": []}))
    return path


def _verify_reparse(w, approved=(A_SPLIT, B_BONUS), **kw):
    return hg.verify(w.sources(), reparse=hg.load_reparse(_reparse_file(w, approved)), **kw)


def _capture_logs(level):
    from loguru import logger
    msgs = []
    return msgs, logger.add(lambda m: msgs.append(str(m)), level=level), logger


def test_r21_4_fixture_apply_really_changes_the_history_units(tmp_path):
    w = _rp_world(tmp_path)
    _apply_all(w)
    text = failing_text(w.verify())
    for unit in ("corporate_actions:AAA", "corporate_actions:BBB", "adjusted:AAA", "adjusted:BBB", "features_delivery:AAA",
                 "features_fno:BBB", "universe:2026"):
        assert unit in text, unit


def test_r21_4_applied_list_passes_with_the_right_kinds(tmp_path):
    w = _rp_world(tmp_path)
    _apply_all(w)
    r = _verify_reparse(w)
    assert r.failures == [], failing_text(r)
    assert r.kinds["owner-approved reparse"] == 4                              # corporate_actions x2, adjusted x2
    assert r.kinds["owner-approved reparse (derived)"] == 5                    # delivery x2, fno x2, universe:2026
    text = " | ".join(r.allowed)
    for unit in ("corporate_actions:AAA", "corporate_actions:BBB", "adjusted:AAA", "adjusted:BBB", "features_delivery:AAA",
                 "features_delivery:BBB", "features_fno:AAA", "features_fno:BBB", "universe:2026"):
        assert unit in text, unit
    assert r.notes == []


def test_r21_4_not_applied_list_warns_and_is_strict(tmp_path):
    w = _rp_world(tmp_path)
    r = _verify_reparse(w)
    assert r.failures == [] and r.allowed == []
    assert any("reparse list given but not applied" in n for n in r.notes)
    _adj_change(w, "AAA")                                                       # strict: still fails exactly as without the flag
    assert "adjusted:AAA" in failing_text(_verify_reparse(w))


def test_r21_4_approved_symbol_with_one_extra_changed_row_fails(tmp_path):
    w = _rp_world(tmp_path)
    _apply_all(w)
    _set_fields(w.actions / "AAA.parquet", "2026-09-20", "Dividend Rs 2", {"dividend_amount": 3.0})
    r = _verify_reparse(w)
    assert "corporate_actions:AAA" in failing_text(r) and "dividend_amount" in failing_text(r)
    assert not any(a.startswith("corporate_actions:AAA") and "reparse" in a for a in r.allowed)


def test_r21_4_approved_row_holding_a_third_value_fails_naming_the_entry(tmp_path):
    w = _rp_world(tmp_path)
    _apply_all(w)
    _set_fields(w.actions / "AAA.parquet", A_SPLIT["ex_date"], SPLIT_SUBJ, {"adjustment_factor": 0.25})
    text = failing_text(_verify_reparse(w))
    assert "corporate_actions:AAA" in text and SPLIT_SUBJ in text and "2026-05-10" in text


def test_r21_4_approved_row_not_stored_fails(tmp_path):
    w = _rp_world(tmp_path)
    _apply_all(w)
    other = dict(A_SPLIT, raw_subject="Not Stored")
    assert "Not Stored" in failing_text(_verify_reparse(w, approved=(other, B_BONUS)))


def test_r21_4_non_approved_symbol_adjusted_change_fails(tmp_path):
    w = _rp_world(tmp_path)
    _apply_all(w)
    _adj_change(w, "CCC")
    assert "adjusted:CCC" in failing_text(_verify_reparse(w))


def test_r21_4_approved_symbol_unadjusted_close_change_fails(tmp_path):
    w = _rp_world(tmp_path)
    _apply_all(w)
    w.edit(w.adjusted / "AAA.parquet", _scale("CLOSE", 0.5))
    text = failing_text(_verify_reparse(w))
    assert "adjusted:AAA" in text and "'CLOSE'" in text


def test_r21_4_delivery_column_outside_the_constant_fails(tmp_path):
    w = _rp_world(tmp_path)
    _apply_all(w)
    w.edit(w.features / "delivery" / "AAA.parquet", _scale("delivery_pct", 1.1))
    text = failing_text(_verify_reparse(w))
    assert "features_delivery:AAA" in text and "delivery_pct" in text


def test_r21_4_derived_feature_change_of_a_non_approved_symbol_fails(tmp_path):
    w = _rp_world(tmp_path)
    _apply_all(w)
    w.edit(w.features / "delivery" / "CCC.parquet", _scale("delivery_qty_ratio_20d", 1.1))
    w.edit(w.features / "fno" / "CCC.parquet", _scale("fut_oi", 2))
    text = failing_text(_verify_reparse(w))
    assert "features_delivery:CCC" in text and "features_fno:CCC" in text


def test_r21_4_universe_rank_change_fails(tmp_path):
    w = _rp_world(tmp_path)
    _apply_all(w)
    w.edit(w.universe / "2026.parquet", lambda d: d.__setitem__("RANK", [2, 1, 3]))
    text = failing_text(_verify_reparse(w))
    assert "universe:2026" in text and "RANK" in text


def test_r21_4_universe_turnover_change_fails_when_the_list_is_not_applied(tmp_path):
    w = _rp_world(tmp_path)
    _apply_derived(w, [], universe=True)
    assert "universe:2026" in failing_text(_verify_reparse(w))


def test_r21_4_list_applied_for_half_the_symbols_fails(tmp_path):
    w = _rp_world(tmp_path)
    _apply_all(w, entries=(A_SPLIT,))
    text = failing_text(_verify_reparse(w))
    assert "corporate_actions:BBB" in text and "approved change not applied" in text


def test_r21_4_other_strict_datasets_stay_strict(tmp_path):
    w = _rp_world(tmp_path)
    _apply_all(w)
    w.edit(w.features / "flows" / "fii.parquet", lambda d: d.__setitem__("fii", d["fii"] + 1))
    assert "features_flows:fii" in failing_text(_verify_reparse(w))


BAD_REPARSE = [
    "{not json",
    json.dumps({"history_cutoff": CUTOFF}),
    json.dumps({"history_cutoff": CUTOFF, "approved": "x"}),
    json.dumps({"history_cutoff": CUTOFF, "approved": []}),
    json.dumps({"history_cutoff": CUTOFF, "approved": [{"symbol": "AAA"}]}),
    json.dumps({"history_cutoff": CUTOFF, "approved": [dict(A_SPLIT, new={"adjustment_factor": 0.5})]}),
    json.dumps({"history_cutoff": CUTOFF, "approved": [dict(A_SPLIT, symbol="../AAA")]}),
    json.dumps({"history_cutoff": CUTOFF, "approved": [dict(A_SPLIT, ex_date="10-05-2026")]}),
    json.dumps({"history_cutoff": CUTOFF, "approved": [A_SPLIT, A_SPLIT]}),
]


@pytest.mark.parametrize("payload", BAD_REPARSE)
def test_r21_4_malformed_files_fail_closed(tmp_path, payload):
    w = _rp_world(tmp_path)
    bad = w.root / "bad.json"
    bad.write_text(payload)
    with pytest.raises(ValueError):
        hg.load_reparse(bad)
    assert hg.main(["verify", "--expected-reparse", str(bad)], sources=w.sources()) == 1


def test_r21_4_wrong_cutoff_fails_and_admits_nothing(tmp_path):
    w = _rp_world(tmp_path)
    _apply_all(w)
    r = hg.verify(w.sources(), reparse=hg.load_reparse(_reparse_file(w, cutoff="2026-09-28")))
    assert "history_cutoff" in failing_text(r) and r.allowed == []


def test_r21_4_cli_passes_and_logs_the_two_new_counts(tmp_path):
    w = _rp_world(tmp_path)
    _apply_all(w)
    msgs, sink, logger = _capture_logs("INFO")
    try:
        assert hg.main(["verify", "--expected-reparse", str(_reparse_file(w))], sources=w.sources()) == 0
        assert hg.main(["verify"], sources=w.sources()) == 1
    finally:
        logger.remove(sink)
    counts = [m for m in msgs if "ALLOWED counts" in m]
    assert "owner-approved reparse=4" in counts[0] and "reparse (derived)=5" in counts[0]


def test_r21_4_cli_not_applied_warning_once(tmp_path):
    w = _rp_world(tmp_path)
    msgs, sink, logger = _capture_logs("WARNING")
    try:
        assert hg.main(["verify", "--expected-reparse", str(_reparse_file(w))], sources=w.sources()) == 0
    finally:
        logger.remove(sink)
    assert sum("reparse list given but not applied" in m for m in msgs) == 1


def _blank_fill_dates(d):
    m = d["date"].isin(pd.to_datetime(FILL_DATES))
    d.loc[m, "delivery_pct"] = np.nan
    d.loc[m, "is_missing_delivery"] = True


def _fill_fill_dates(d):
    m = d["date"].isin(pd.to_datetime(FILL_DATES))
    d.loc[m, "delivery_pct"] = 15.0
    d.loc[m, "is_missing_delivery"] = False


def test_r21_4_three_files_together_on_symbols_in_two_lists(tmp_path):
    """AAA is in --expected-changes (a pre-cutoff action added) AND the re-parse list; features_delivery is late-filled
    (--expected-fills) AND carries the re-parse-derived change of AAA and BBB."""
    def pre(w):
        for sym in ("AAA", "BBB", "CCC"):
            w.edit(w.features / "delivery" / f"{sym}.parquet", _blank_fill_dates)

    w = _rp_world(tmp_path, pre=pre)
    for sym in ("AAA", "BBB", "CCC"):
        w.edit(w.features / "delivery" / f"{sym}.parquet", _fill_fill_dates)
    added = {"symbol": "AAA", "ex_date": "2026-09-28", "action_type": "bonus", "adjustment_factor": 0.5}
    row = _rp_actions("AAA", [("2026-09-28", "Bonus 1:1", _vals(adjustment_factor=0.5, action_type="bonus", ratio_new=1.0,
                                                                   ratio_old=1.0, parse_confidence="high"))])
    pd.concat([pd.read_parquet(w.actions / "AAA.parquet"), row], ignore_index=True).to_parquet(w.actions / "AAA.parquet")
    _apply_all(w)
    fills_path = w.root / "fills.json"
    fills_path.write_text(json.dumps({"history_cutoff": CUTOFF, "fills": [
        {"dataset": "features_delivery", "dates": FILL_DATES, "missing_values": {"delivery_pct": None, "is_missing_delivery": True}}]}))
    expected = hg.load_expected(_write_expected(w, [added]))
    r = hg.verify(w.sources(), expected=expected, fills=hg.load_fills(fills_path), reparse=hg.load_reparse(_reparse_file(w)))
    assert r.failures == [], failing_text(r)
    text = " | ".join(r.allowed)
    aaa = [a for a in r.allowed if a.startswith("corporate_actions:AAA") and "empty column" not in a]
    assert len(aaa) == 1 and "owner-approved action(s) added" in aaa[0] and "reparse" in aaa[0]
    assert any(a.startswith("features_delivery:AAA") and "late fill" in a and "reparse" in a for a in r.allowed)
    assert any(a.startswith("features_delivery:CCC") and "late fill" in a for a in r.allowed)
    assert "adjusted:AAA" in text and "adjusted:BBB" in text
    r2 = hg.verify(w.sources(), expected=expected, fills=hg.load_fills(fills_path))
    assert "corporate_actions:AAA" in failing_text(r2) and "features_delivery:AAA" in failing_text(r2)


def test_r21_4_entry_dated_after_the_cutoff(tmp_path):
    """An approved gain dated after the cutoff needs no rule for corporate_actions (row not compared) and adjusted (existing
    new-action rule). Its factor-derived FEATURE columns are admitted by no rule: they fail, labelled (reported to LEAD)."""
    late = {"symbol": "CCC", "ex_date": "2026-10-01", "raw_subject": SPLIT_SUBJ, "kind": "gain",
            "old": A_SPLIT["old"], "new": A_SPLIT["new"]}
    w = _rp_world(tmp_path, pre=lambda w: _rp_actions("CCC", [AGM_ROW, ("2026-10-01", SPLIT_SUBJ, late["old"])])
                  .to_parquet(w.actions / "CCC.parquet"))
    _apply_rows(w, [late])
    w.reach("2026-10-01")  # R20-15: the action is new only once the market has reached it
    _readjust_from_actions(w, "CCC")  # R20-16: the guard reproduces the new ADJ_* from raw prices and the action file
    r = _verify_reparse(w, approved=(late,))
    assert r.failures == [], failing_text(r)
    assert any(a.startswith("adjusted:CCC") and "new corporate action" in a for a in r.allowed)
    assert r.notes == []
    w.edit(w.features / "delivery" / "CCC.parquet", _scale("delivery_qty_ratio_20d", 1.1))
    text = failing_text(_verify_reparse(w, approved=(late,)))
    assert "features_delivery:CCC" in text and hg.NEW_ACTION_LABEL in text


def _changed_columns(a, b):
    return sorted(c for c in a.columns if not a[c].equals(b[c]))


def test_r21_4_factor_derived_constants_match_the_blocks():
    """Run each block twice with a different Stage 4 factor on the rows before an ex-date: exactly the constant's columns move."""
    from features.blocks import delivery, fno
    n = 45
    dates = pd.bdate_range("2026-01-01", periods=n)
    flat = pd.Series(1.0, index=range(n))
    step = flat.where(np.arange(n) >= 25, 0.5)
    rng = np.random.default_rng(0)
    vol = rng.integers(1000, 5000, n).astype(float)
    qty = np.floor(vol * rng.uniform(0.2, 0.8, n))
    dobs = pd.DataFrame({"date": dates, "deliv_qty": qty, "deliv_per": np.round(qty / vol * 100, 2), "volume": vol})
    d1 = delivery.compute_delivery_features(dobs.assign(volume_adj_factor=flat))
    d2 = delivery.compute_delivery_features(dobs.assign(volume_adj_factor=step))
    assert _changed_columns(d1, d2) == sorted(hg.FACTOR_DERIVED_COLUMNS["features_delivery"])
    fobs = pd.DataFrame({"date": dates, "fno_day_available": True, "ban_available": True, "in_ban": False,
                         "fut_oi_raw": rng.uniform(1e5, 2e5, n), "near_oi": rng.uniform(1e4, 2e4, n), "next_oi": rng.uniform(1e3, 2e3, n),
                         "days_to_expiry": 10.0, "put_oi": rng.uniform(1e4, 2e4, n), "call_oi": rng.uniform(1e4, 2e4, n)})
    f1 = fno.compute_fno_features(fobs.assign(volume_adj_factor=flat))
    f2 = fno.compute_fno_features(fobs.assign(volume_adj_factor=step))
    assert _changed_columns(f1, f2) == sorted(hg.FACTOR_DERIVED_COLUMNS["features_fno"])
    assert set(hg.FACTOR_DERIVED_COLUMNS["features_delivery"]) <= set(delivery.FEATURE_COLUMNS)
    assert set(hg.FACTOR_DERIVED_COLUMNS["features_fno"]) <= set(fno.FEATURE_COLUMNS)
    assert set(hg.FACTOR_DERIVED_COLUMNS) == {"features_delivery", "features_fno"}
