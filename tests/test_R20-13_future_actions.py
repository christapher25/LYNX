"""R20-13: future-dated corporate actions are not applied (Part 1); the history guard admits factor-derived feature changes of a symbol
with a new, reached split or bonus only when they are reproduced exactly from raw inputs on both sides (Part 2, with Addendum 1).

Part 2 builds a small world with the PRODUCTION code: raw bhavcopy -> data.adjust_prices.main -> features.blocks.delivery/fno.
"""
from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from data import adjust_prices as ap
from features.blocks import delivery as dl
from features.blocks import fno
from scripts import history_guard as hg

CUTOFF = "2026-09-29"
NEW_DERIVED = "new-action derived (reproduced)"


# ================================================================================================ Part 1: adjust_prices
def _panel(symbol: str, dates) -> pd.DataFrame:
    dates = pd.to_datetime(dates)
    n = len(dates)
    close = 100.0 + np.arange(n, dtype=float) * 1.37
    return pd.DataFrame({"SYMBOL": symbol, "SERIES": "EQ", "DATE": dates, "OPEN": close - 1, "HIGH": close + 1, "LOW": close - 2,
                         "CLOSE": close, "LAST": close, "PREV_CLOSE": close - 0.5, "VOLUME": np.arange(n) * 13 + 1000})


def _actions(rows) -> pd.DataFrame:
    """rows: (ex_date, factor, type). ex_date is passed through as given (Timestamp, string or None)."""
    return pd.DataFrame({"symbol": "X", "ex_date": [r[0] for r in rows], "action_type": [r[2] for r in rows],
                         "raw_subject": "s", "adjustment_factor": [r[1] for r in rows]})


class Lines:
    def __init__(self):
        self.lines: list[str] = []

    def info(self, msg, *a):
        self.lines.append(str(msg))

    warning = error = success = debug = info


@contextmanager
def _adjust_dirs(tmp_path: Path):
    with pytest.MonkeyPatch.context() as mp:
        actions, out, logs = tmp_path / "ca", tmp_path / "adj", tmp_path / "logs"
        for d in (actions, out, logs):
            d.mkdir(exist_ok=True)
        mp.setattr(ap, "ACTIONS_DIR", actions)
        mp.setattr(ap, "OUTPUT_DIR", out)
        mp.setattr(ap, "LOG_DIR", logs)
        yield actions, out


DAYS = pd.bdate_range("2026-11-23", "2026-12-07")


def test_future_action_is_not_applied(tmp_path):
    with _adjust_dirs(tmp_path) as (actions, out):
        _actions([(pd.Timestamp("2026-12-10"), 0.2, "split")]).to_parquet(actions / "X.parquet")
        log = Lines()
        res = ap.process_symbol("X", _panel("X", DAYS), log, last_date=DAYS[-1])
        adj = pd.read_parquet(out / "X.parquet")
    assert not adj["ADJUSTMENT_APPLIED"].any()
    assert (adj["ADJ_CLOSE"] == adj["CLOSE"]).all() and (adj["ADJ_VOLUME"] == adj["VOLUME"]).all()
    assert res["actions_applied"] == 0 and len(res["actions_skipped"]) == 1
    assert any("X" in l and "2026-12-10" in l and "split" in l and "0.2" in l for l in log.lines), log.lines


def test_action_on_the_last_price_date_is_applied(tmp_path):
    with _adjust_dirs(tmp_path) as (actions, out):
        _actions([(pd.Timestamp("2026-12-07"), 0.2, "split")]).to_parquet(actions / "X.parquet")
        ap.process_symbol("X", _panel("X", DAYS), Lines(), last_date=DAYS[-1])
        adj = pd.read_parquet(out / "X.parquet")
    before = adj["DATE"] < pd.Timestamp("2026-12-07")
    assert adj.loc[before, "ADJUSTMENT_APPLIED"].all() and not adj.loc[~before, "ADJUSTMENT_APPLIED"].any()
    np.testing.assert_allclose(adj.loc[before, "ADJ_CLOSE"], adj.loc[before, "CLOSE"] * 0.2)


def test_future_action_is_applied_on_the_next_run_once_reached(tmp_path):
    later = pd.bdate_range("2026-11-23", "2026-12-11")
    acts = _actions([(pd.Timestamp("2026-12-10"), 0.2, "split")])
    with _adjust_dirs(tmp_path) as (actions, out):
        acts.to_parquet(actions / "X.parquet")
        ap.process_symbol("X", _panel("X", DAYS), Lines(), last_date=DAYS[-1])
        assert not pd.read_parquet(out / "X.parquet")["ADJUSTMENT_APPLIED"].any()
        ap.process_symbol("X", _panel("X", later), Lines(), last_date=later[-1])
        adj = pd.read_parquet(out / "X.parquet")
    expect = ap.apply_backward_adjustment(_panel("X", later), acts[["ex_date", "adjustment_factor", "action_type"]])
    pd.testing.assert_frame_equal(adj.reset_index(drop=True), expect.reset_index(drop=True))
    assert adj["ADJUSTMENT_APPLIED"].sum() == (later < pd.Timestamp("2026-12-10")).sum()


def test_suspended_symbol_gets_an_action_the_market_has_passed(tmp_path):
    """main(): the last price date is the market's newest date, not the symbol's own last bar."""
    with _adjust_dirs(tmp_path) as (actions, out), pytest.MonkeyPatch.context() as mp:
        _actions([(pd.Timestamp("2026-12-04"), 0.5, "bonus")]).to_parquet(actions / "SUSP.parquet")
        _actions([(pd.Timestamp("2020-01-01"), np.nan, "dividend")]).to_parquet(actions / "LIVE.parquet")
        panel = pd.concat([_panel("SUSP", DAYS[DAYS <= pd.Timestamp("2026-12-01")]), _panel("LIVE", DAYS)], ignore_index=True)
        mp.setattr(ap, "load_all_bhavcopy", lambda: panel.sort_values(["SYMBOL", "DATE"]))
        ap.main()
        adj = pd.read_parquet(out / "SUSP.parquet")
    assert adj["ADJUSTMENT_APPLIED"].all()
    np.testing.assert_allclose(adj["ADJ_CLOSE"], adj["CLOSE"] * 0.5)


def test_future_and_past_actions_together(tmp_path):
    acts = _actions([(pd.Timestamp("2026-11-30"), 0.5, "bonus"), (pd.Timestamp("2026-12-10"), 0.2, "split")])
    with _adjust_dirs(tmp_path) as (actions, out):
        acts.to_parquet(actions / "X.parquet")
        res = ap.process_symbol("X", _panel("X", DAYS), Lines(), last_date=DAYS[-1])
        adj = pd.read_parquet(out / "X.parquet")
    expect = ap.apply_backward_adjustment(_panel("X", DAYS), acts.iloc[[0]][["ex_date", "adjustment_factor", "action_type"]])
    pd.testing.assert_frame_equal(adj.reset_index(drop=True), expect.reset_index(drop=True))
    assert res["actions_applied"] == 1 and len(res["actions_skipped"]) == 1


def test_output_for_reached_actions_is_unchanged(tmp_path):
    """Exactly what the pre-R20-13 code wrote: apply_backward_adjustment(prices, load_symbol_actions(symbol))."""
    acts = _actions([(pd.Timestamp("2026-11-25"), 0.5, "bonus"), (pd.Timestamp("2026-12-02"), 0.2, "split"),
                     (pd.Timestamp("2026-11-27"), np.nan, "dividend")])
    with _adjust_dirs(tmp_path) as (actions, out):
        acts.to_parquet(actions / "X.parquet")
        old = ap.apply_backward_adjustment(_panel("X", DAYS), ap.load_symbol_actions("X"))
        ap.process_symbol("X", _panel("X", DAYS), Lines(), last_date=DAYS[-1])
        adj = pd.read_parquet(out / "X.parquet")
    pd.testing.assert_frame_equal(adj.reset_index(drop=True), old.reset_index(drop=True))


def test_ex_date_with_a_time_of_day():
    acts = _actions([(pd.Timestamp("2026-12-07 10:00"), 0.5, "bonus"), (pd.Timestamp("2026-12-10 09:15"), 0.2, "split")])
    applied, skipped = ap.split_reached_actions(acts, pd.Timestamp("2026-12-07"))
    assert list(applied["adjustment_factor"]) == [0.5] and list(skipped["adjustment_factor"]) == [0.2]


def test_ex_date_as_string_dtype():
    acts = _actions([("2026-12-04", 0.5, "bonus"), ("2026-12-10", 0.2, "split")])
    acts["ex_date"] = acts["ex_date"].astype("string")
    applied, skipped = ap.split_reached_actions(acts, pd.Timestamp("2026-12-07"))
    assert list(applied["adjustment_factor"]) == [0.5] and list(skipped["adjustment_factor"]) == [0.2]
    assert applied["ex_date"].dtype == acts["ex_date"].dtype  # the rows are passed through unchanged


def test_ex_date_nat_is_never_applied_and_is_logged(tmp_path):
    acts = _actions([(pd.NaT, 0.5, "bonus"), (pd.Timestamp("2026-11-30"), 0.2, "split")])
    applied, skipped = ap.split_reached_actions(acts, pd.Timestamp("2026-12-07"))
    assert list(applied["adjustment_factor"]) == [0.2] and list(skipped["adjustment_factor"]) == [0.5]
    with _adjust_dirs(tmp_path) as (actions, out):
        acts.to_parquet(actions / "X.parquet")
        log = Lines()
        ap.process_symbol("X", _panel("X", DAYS), log, last_date=DAYS[-1])
    assert any("NaT" in l or "no ex-date" in l for l in log.lines), log.lines


def test_main_logs_a_total_of_skipped_actions(tmp_path):
    with _adjust_dirs(tmp_path) as (actions, out), pytest.MonkeyPatch.context() as mp:
        _actions([(pd.Timestamp("2026-12-10"), 0.2, "split")]).to_parquet(actions / "SPAL.parquet")
        _actions([(pd.Timestamp("2026-12-10"), 0.2, "split")]).to_parquet(actions / "KAPSTON.parquet")
        panel = pd.concat([_panel("SPAL", DAYS), _panel("KAPSTON", DAYS)], ignore_index=True)
        mp.setattr(ap, "load_all_bhavcopy", lambda: panel)
        log = Lines()
        mp.setattr(ap, "get_logger", lambda *a, **k: log)
        ap.main()
    assert any("2 future-dated" in l for l in log.lines), log.lines
    assert any("SPAL" in l and "2026-12-10" in l for l in log.lines) and any("KAPSTON" in l and "2026-12-10" in l for l in log.lines)


def test_only_report_unexplained_moves_calls_apply_backward_adjustment_outside_adjust_prices():
    root = Path(__file__).resolve().parent.parent
    callers = sorted(str(p.relative_to(root)).replace("\\", "/") for p in root.rglob("*.py")
                     if "apply_backward_adjustment(" in p.read_text(encoding="utf-8", errors="ignore")
                     and not any(part in (".venv", "node_modules", "tests") for part in p.parts))
    assert callers == ["data/adjust_prices.py", "scripts/history_guard.py", "scripts/report_unexplained_moves.py"], callers


# ================================================================================================ Part 2: the guard rule
ALL = pd.bdate_range("2026-08-03", "2026-10-16")
FIRST = ALL[ALL <= pd.Timestamp("2026-10-02")]          # world at snapshot time
EXPIRIES = pd.to_datetime(["2026-10-29", "2026-11-26"])
SYMS = ("SPLT", "BONS", "DIVD", "OTHR")


def _noise(i: int, k: int) -> float:
    return 1.0 + 0.137 * np.sin(i * 1.7 + k) + 0.041 * np.cos(i * 0.31 + 2 * k)


class G:
    """A world built with the production code. events: symbol -> list of (ex_date, factor, type) post-cutoff actions that the
    market really had (raw prices, volumes, delivered quantity and OI move by 1/factor on the ex-date)."""

    def __init__(self, root: Path):
        self.root = root
        self.bhav, self.deliv, self.fnob, self.ban = (root / n for n in ("bhav", "deliv", "fnob", "ban"))
        self.actions, self.adjusted, self.features, self.out, self.logs = (root / n for n in ("ca", "adj", "feat", "guard", "logs"))
        for d in (self.bhav, self.deliv, self.fnob, self.ban, self.actions, self.adjusted, self.out, self.logs,
                  self.features / "delivery", self.features / "fno", self.features / "pledging", self.features / "breadth"):
            d.mkdir(parents=True, exist_ok=True)
        self.events: dict[str, list] = {s: [] for s in SYMS}
        self.write_actions()

    # ---- raw inputs
    def scale(self, sym: str, day: pd.Timestamp) -> float:
        """Share-count multiplier in force on `day` from the events (raw quantities move by 1/factor on the ex-date)."""
        m = 1.0
        for ex, f, kind in self.events[sym]:
            if f is not None and not pd.isna(f) and kind in ("split", "bonus") and day >= pd.Timestamp(ex):
                m /= f
        return m

    def write_raw(self, dates):
        for f in (*self.bhav.glob("*"), *self.deliv.glob("*"), *self.fnob.glob("*"), *self.ban.glob("*")):
            f.unlink()
        for i, day in enumerate(dates):
            rows, deliv, fo = [], [], []
            for k, s in enumerate(SYMS):
                m = self.scale(s, day)
                close = (100.0 + 10 * k + i * 0.73) / m
                vol = float(round(100000 * _noise(i, k) * m))
                rows.append({"SYMBOL": s, "SERIES": "EQ", "DATE": day, "OPEN": close, "HIGH": close + 1, "LOW": close - 1, "CLOSE": close,
                             "LAST": close, "PREV_CLOSE": close, "VOLUME": int(vol)})
                rows.append({"SYMBOL": s, "SERIES": "BE", "DATE": day, "OPEN": 1.0, "HIGH": 1.0, "LOW": 1.0, "CLOSE": 1.0,
                             "LAST": 1.0, "PREV_CLOSE": 1.0, "VOLUME": 5})
                q = float(round(vol * (0.31 + 0.05 * _noise(i, k + 7))))
                deliv.append({"SYMBOL": s, "SERIES": "EQ", "DATE": day, "DELIV_QTY": q, "DELIV_PER": round(q / vol * 100, 2), "VOLUME": int(vol)})
                for e, x in zip(EXPIRIES, (0.83, 0.17)):
                    fo.append({"SYMBOL": s, "INSTRUMENT": "FUTSTK", "EXPIRY_DATE": e, "STRIKE": np.nan, "OPTION_TYPE": None, "DATE": day,
                               "OPEN_INT": float(round(700000 * x * _noise(i, k + 3) * m))})
                for t, x in (("CE", 1.1), ("PE", 0.9)):
                    fo.append({"SYMBOL": s, "INSTRUMENT": "OPTSTK", "EXPIRY_DATE": EXPIRIES[0], "STRIKE": 100.0, "OPTION_TYPE": t,
                               "DATE": day, "OPEN_INT": float(round(50000 * x * _noise(i, k + 5) * m))})
            name = f"{day.date()}.parquet"
            pd.DataFrame(rows).to_parquet(self.bhav / name)
            pd.DataFrame(deliv).to_parquet(self.deliv / name)
            pd.DataFrame(fo).to_parquet(self.fnob / name)
            pd.DataFrame({"DATE": [day], "SYMBOL": pd.array(["OTHR" if i % 7 == 0 else None], dtype="string")}).to_parquet(self.ban / name)

    def write_actions(self):
        for s in SYMS:
            rows = [(pd.Timestamp("2020-01-01"), np.nan, "dividend")] + [(pd.Timestamp(ex), f, t) for ex, f, t in self.events[s]]
            pd.DataFrame({"symbol": s, "ex_date": [r[0] for r in rows], "action_type": [r[2] for r in rows],
                          "raw_subject": [f"subject {j}" for j in range(len(rows))],
                          "adjustment_factor": pd.array([r[1] for r in rows], dtype="float64")}).to_parquet(self.actions / f"{s}.parquet")

    # ---- the production pipeline
    def build(self, dates, extra_actions: dict | None = None):
        """Raw files for `dates`, then adjust_prices.main, delivery and fno exactly as the pipeline runs them. extra_actions:
        symbol -> rows written to the action file but NOT moving the raw data (e.g. an announced, future-dated split)."""
        self.write_raw(dates)
        self.write_actions()
        for s, rows in (extra_actions or {}).items():
            cur = pd.read_parquet(self.actions / f"{s}.parquet")
            add = pd.DataFrame({"symbol": s, "ex_date": [pd.Timestamp(r[0]) for r in rows], "action_type": [r[2] for r in rows],
                                "raw_subject": [f"extra {j}" for j in range(len(rows))], "adjustment_factor": [r[1] for r in rows]})
            pd.concat([cur, add], ignore_index=True).to_parquet(self.actions / f"{s}.parquet")
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(ap, "BHAVCOPY_DIR", self.bhav)
            mp.setattr(ap, "ACTIONS_DIR", self.actions)
            mp.setattr(ap, "OUTPUT_DIR", self.adjusted)
            mp.setattr(ap, "LOG_DIR", self.logs)
            mp.setattr(dl, "ADJUSTED_PRICES_DIR", self.adjusted)
            ap.main()
            self.build_features()

    def build_features(self):
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(dl, "ADJUSTED_PRICES_DIR", self.adjusted)
            delivery = dl.load_delivery(sorted(self.deliv.glob("*.parquet")))
            by_sym = {s: g for s, g in delivery.groupby("symbol", sort=False)}
            summaries, days = fno.load_fno_summaries(directory=self.fnob)
            bans, ban_ok = fno.load_ban_lists(directory=self.ban)
            fsum = {s: g for s, g in summaries.groupby("symbol", sort=False)}
            fban = {s: set(g["date"]) for s, g in bans.groupby("symbol", sort=False)}
            for s in SYMS:
                panel = dl.load_price_panel(s)
                dl.build_symbol_features(s, panel, by_sym.get(s)).to_parquet(self.features / "delivery" / f"{s}.parquet")
                fno.build_symbol_features(s, panel, fsum.get(s), days, fban.get(s, set()), ban_ok).to_parquet(
                    self.features / "fno" / f"{s}.parquet")
                pd.DataFrame({"symbol": s, "date": panel["date"], "pledge_pct": panel["date"].dt.dayofyear / 100.0}).to_parquet(
                    self.features / "pledging" / f"{s}.parquet")
        pd.DataFrame({"date": ALL[: len(ALL)], "adv_dec": np.arange(len(ALL), dtype=float)}).to_parquet(self.features / "breadth" / "market.parquet")

    def sources(self, raw=True):
        return hg.Sources(actions_dir=self.actions, adjusted_dir=self.adjusted, universe_dir=self.root / "no-universe",
                          features_dir=self.features, out_dir=self.out,
                          bhavcopy_dir=self.bhav if raw else None, delivery_dir=self.deliv if raw else None,
                          fno_bhavcopy_dir=self.fnob if raw else None, fno_ban_dir=self.ban if raw else None)

    def snapshot(self):
        hg.snapshot(CUTOFF, self.sources())

    def verify(self, **kw):
        return hg.verify(self.sources(kw.pop("raw", True)), **kw)

    def edit(self, path: Path, fn):
        df = pd.read_parquet(path)
        fn(df)
        df.to_parquet(path)


@pytest.fixture
def g(tmp_path):
    w = G(tmp_path)
    w.build(FIRST)
    w.snapshot()
    return w


def _fails(rep, needle):
    return [f for f in rep.failures if needle in f]


def _history_mask(df):
    return pd.to_datetime(df["date"]) <= pd.Timestamp(CUTOFF)


def test_world_is_clean_after_snapshot(g):
    rep = g.verify()
    assert rep.failures == [] and rep.kinds[NEW_DERIVED] == 0


def _split(g, sym="SPLT", ex="2026-10-05", factor=0.2, kind="split"):
    g.events[sym].append((ex, factor, kind))
    g.build(ALL)


def test_split_noise_and_level_change_are_admitted(g):
    _split(g)
    before_d = json.loads((g.out / "features_delivery.json").read_text())["units"]["SPLT"]["columns"]["delivery_qty_ratio_20d"]
    now_d = hg._file_unit(g.features / "delivery" / "SPLT.parquet", pd.Timestamp(CUTOFF))["columns"]["delivery_qty_ratio_20d"]
    assert before_d != now_d, "fixture must produce the floating-point noise the rule is for"
    rep = g.verify()
    assert rep.failures == [], rep.failures
    assert rep.kinds[NEW_DERIVED] == 2 and rep.kinds["new-action adjusted"] == 1
    lines = [l for l in rep.allowed if "reproduced" in l]
    assert any(l.startswith("features_fno:SPLT") and "fut_oi" in l and "2026-10-05" in l and "split" in l for l in lines), lines
    assert any(l.startswith("features_delivery:SPLT") and "delivery_qty_ratio_20d" in l for l in lines), lines


def test_bonus_level_change_is_admitted(g):
    _split(g, "BONS", "2026-10-07", 1 / 3, "bonus")
    rep = g.verify()
    assert rep.failures == [] and rep.kinds[NEW_DERIVED] >= 1, rep.failures


def _nudge_one_history_row(d, col, rel):
    row = d.index[_history_mask(d) & d[col].notna()][3]
    d.loc[row, col] = d.loc[row, col] * (1 + rel)


def test_extra_wrong_value_in_the_same_column_fails(g):
    """A real split plus one wrong row in the current column (Addendum 1, check e)."""
    _split(g)
    g.edit(g.features / "fno" / "SPLT.parquet", lambda d: _nudge_one_history_row(d, "fut_oi", 1e-9))
    rep = g.verify()
    assert any("(e)" in f and "current digest" in f for f in _fails(rep, "features_fno:SPLT")), rep.failures
    assert not _fails(rep, "features_delivery:SPLT")


def test_wrong_value_on_one_row_only_fails_without_an_action(g):
    g.build(ALL)
    g.edit(g.features / "fno" / "OTHR.parquet", lambda d: d.__setitem__("fut_oi", d["fut_oi"].where(d.index != 25, d["fut_oi"] * 2)))
    rep = g.verify()
    assert _fails(rep, "features_fno:OTHR") and rep.kinds[NEW_DERIVED] == 0


def test_another_column_also_changed_fails(g):
    _split(g)
    g.edit(g.features / "fno" / "SPLT.parquet", lambda d: d.__setitem__("opt_pcr_oi", d["opt_pcr_oi"] + 1e-6))
    rep = g.verify()
    assert any("opt_pcr_oi" in f and "new-action derived" not in f for f in _fails(rep, "features_fno:SPLT")), rep.failures


def test_dividend_only_symbol_fails(g):
    """A post-cutoff dividend row that carries a factor (adjust_prices applies any factor): its derived changes never qualify."""
    g.build(ALL, extra_actions={"DIVD": [("2026-10-05", 0.9, "dividend")]})
    rep = g.verify()
    assert _fails(rep, "features_fno:DIVD") and _fails(rep, "features_delivery:DIVD"), rep.failures
    assert all("(a)" in f for f in _fails(rep, "features_fno:DIVD") + _fails(rep, "features_delivery:DIVD")), rep.failures
    assert rep.kinds[NEW_DERIVED] == 0


def test_split_plus_a_dividend_with_a_factor_fails(g):
    g.events["SPLT"].append(("2026-10-05", 0.2, "split"))
    g.build(ALL, extra_actions={"SPLT": [("2026-10-08", 0.9, "dividend")]})
    rep = g.verify()
    assert any("(a)" in f and "not a split or bonus" in f for f in _fails(rep, "features_fno:SPLT")), rep.failures


def test_future_dated_action_does_not_qualify(g):
    """The SPAL case: an announced split with ex-date after the last price date, applied by the OLD adjust_prices."""
    g.build(ALL)
    pd.concat([pd.read_parquet(g.actions / "SPLT.parquet"),
               pd.DataFrame({"symbol": ["SPLT"], "ex_date": [pd.Timestamp("2026-10-20")], "action_type": ["split"],
                             "raw_subject": ["future"], "adjustment_factor": [0.2]})], ignore_index=True).to_parquet(g.actions / "SPLT.parquet")
    raw = pd.read_parquet(g.adjusted / "SPLT.parquet")
    raw = raw[[c for c in raw.columns if not c.startswith("ADJ")]]
    ap.apply_backward_adjustment(raw, pd.read_parquet(g.actions / "SPLT.parquet").dropna(subset=["adjustment_factor"])
                                 [["ex_date", "adjustment_factor", "action_type"]]).to_parquet(g.adjusted / "SPLT.parquet")
    g.build_features()
    rep = g.verify()
    assert any("(a)" in f for f in _fails(rep, "features_fno:SPLT")) and rep.kinds[NEW_DERIVED] == 0, rep.failures


def test_adjusted_history_not_reproducible_fails(g):
    _split(g)
    snap = json.loads((g.out / "adjusted.json").read_text())
    snap["units"]["SPLT"]["columns"]["ADJ_VOLUME"] = "0" * 32
    (g.out / "adjusted.json").write_text(json.dumps(snap))
    rep = g.verify()
    assert all("(c)" in f for f in _fails(rep, "features_fno:SPLT") + _fails(rep, "features_delivery:SPLT")), rep.failures
    assert _fails(rep, "features_fno:SPLT") and rep.kinds[NEW_DERIVED] == 0


def test_wrong_adj_volume_carried_consistently_into_the_feature_fails(g):
    _split(g)
    g.edit(g.adjusted / "SPLT.parquet", lambda d: d.__setitem__("ADJ_VOLUME", d["ADJ_VOLUME"].where(d["DATE"] > pd.Timestamp("2026-09-20"),
                                                                                                    d["ADJ_VOLUME"] * 1.01)))
    g.build_features()
    rep = g.verify()
    assert _fails(rep, "features_fno:SPLT") and _fails(rep, "features_delivery:SPLT"), rep.failures
    assert all("(f)" in f for f in _fails(rep, "features_fno:SPLT") + _fails(rep, "features_delivery:SPLT")), rep.failures
    assert rep.kinds[NEW_DERIVED] == 0


def test_missing_raw_input_fails(g):
    """The delivery and F&O inputs are not configured (the bhavcopy, which gives L, still is: R20-15)."""
    import dataclasses
    _split(g)
    rep = hg.verify(dataclasses.replace(g.sources(), delivery_dir=None, fno_bhavcopy_dir=None, fno_ban_dir=None))
    assert any("raw inputs not configured" in f for f in _fails(rep, "features_fno:SPLT")) and rep.kinds[NEW_DERIVED] == 0


def test_a_missing_raw_file_fails(g):
    _split(g)
    (g.fnob / "2026-09-10.parquet").unlink()
    rep = g.verify()
    assert any("(d)" in f for f in _fails(rep, "features_fno:SPLT")), rep.failures


def test_raw_input_that_cannot_be_read_fails_with_the_reason(g):
    _split(g)
    (g.deliv / "2026-09-10.parquet").write_bytes(b"not parquet")
    rep = g.verify()
    hits = _fails(rep, "features_delivery:SPLT")
    assert hits and any("new-action derived" in h and "not reproduced (" in h for h in hits), rep.failures


def test_other_datasets_stay_strict(g):
    _split(g)
    g.edit(g.features / "pledging" / "SPLT.parquet", lambda d: d.__setitem__("pledge_pct", d["pledge_pct"] * 5))
    g.edit(g.features / "breadth" / "market.parquet", lambda d: d.__setitem__("adv_dec", d["adv_dec"] + 1))
    rep = g.verify()
    assert _fails(rep, "features_pledging:SPLT") and _fails(rep, "features_breadth:market")
    assert rep.kinds[NEW_DERIVED] == 2


def test_works_with_expected_fills_on_features_delivery(g):
    _split(g)
    fills = {"history_cutoff": CUTOFF, "fills": [{"dataset": "features_delivery", "dates": ["2026-09-28"],
                                                  "missing_values": {"delivery_pct": None}}]}
    rep = g.verify(fills={"history_cutoff": CUTOFF, "fills": [{"dataset": "features_delivery", "dates": [pd.Timestamp("2026-09-28")],
                                                                "missing_values": {"delivery_pct": None}}]})
    assert rep.failures == [], rep.failures
    assert rep.kinds[NEW_DERIVED] == 2
    assert fills  # the file form, for the report


def test_works_with_expected_changes(g):
    _split(g)
    cur = pd.read_parquet(g.actions / "OTHR.parquet")
    add = pd.DataFrame({"symbol": ["OTHR"], "ex_date": [pd.Timestamp("2026-09-01")], "action_type": ["dividend"],
                        "raw_subject": ["late dividend"], "adjustment_factor": [np.nan]})
    pd.concat([cur, add], ignore_index=True).to_parquet(g.actions / "OTHR.parquet")
    expected = {"history_cutoff": CUTOFF, "actions": [{"symbol": "OTHR", "ex_date": pd.Timestamp("2026-09-01"), "action_type": "dividend",
                                                        "adjustment_factor": None}]}
    rep = g.verify(expected=expected)
    assert rep.failures == [], rep.failures
    assert rep.kinds["owner-approved"] == 1 and rep.kinds[NEW_DERIVED] == 2


def test_reparse_symbol_keeps_the_r21_4_rule(g):
    """SPLT is in an applied re-parse list: its derived columns are admitted by the R21-4 rule, never by the new one."""
    _split(g)
    g.edit(g.actions / "SPLT.parquet", lambda d: d.__setitem__("action_type", d["action_type"].where(d["raw_subject"] != "subject 0", "special")))
    reparse = {"history_cutoff": CUTOFF, "entries": [{"symbol": "SPLT", "ex_date": pd.Timestamp("2020-01-01"), "ex_text": "2020-01-01",
                                                      "raw_subject": "subject 0", "old": {"action_type": "dividend", "adjustment_factor": None},
                                                      "new": {"action_type": "special", "adjustment_factor": None}}]}
    rep = g.verify(reparse=reparse)
    assert rep.failures == [], rep.failures
    assert rep.kinds[NEW_DERIVED] == 0 and rep.kinds[hg.REPARSE_DERIVED] == 2


def test_raw_inputs_are_read_only_when_a_unit_needs_the_rule(g, monkeypatch):
    g.build(ALL)
    calls = []
    monkeypatch.setattr(hg, "_load_raw_delivery", lambda *a, **k: calls.append(a) or pd.DataFrame())
    monkeypatch.setattr(hg, "_load_raw_fno", lambda *a, **k: calls.append(a) or None)
    rep = g.verify()
    assert rep.failures == [] and calls == []


def test_the_always_on_guard_needs_no_flag():
    src = hg.default_sources(skip_db=True)
    import config
    assert (src.bhavcopy_dir, src.delivery_dir, src.fno_bhavcopy_dir, src.fno_ban_dir) == (
        config.BHAVCOPY_DIR, config.DELIVERY_DIR, config.FNO_BHAVCOPY_DIR, config.FNO_BAN_DIR)


def test_price_panel_replica_equals_production(g):
    _split(g)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(dl, "ADJUSTED_PRICES_DIR", g.adjusted)
        prod = dl.load_price_panel("SPLT")
    pd.testing.assert_frame_equal(hg._price_panel(pd.read_parquet(g.adjusted / "SPLT.parquet")), prod)
