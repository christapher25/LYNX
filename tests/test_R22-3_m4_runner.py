"""R22-3 tests first: the M4 runner (scripts/run_m4.py) and the seed-mean GO rules (vanta/m4.py), against docs/vanta/M4_PREREG.md.

LEAD's readings (2026-12-09): c5's bootstrap uses one set of week picks for all 5 runs (draw = mean over runs of gated minus ungated),
n_boot 2000, seed 11, dropped draws counted, the interval reported only; a cell whose runs have different judged weeks is refused; a run
"passes alone" on its own worst year for c3; h = 5 and the zero runs are reported with the same columns, NOT JUDGED. Tolerance 1e-12 on the
seed means of criteria 2, 3 and 4, none on 5. One filled trade is defined; only zero makes criteria 2 and 5 fail. The isolated inputs never
fall back to an older liquidity-rank file by mtime."""
import json
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import config
from scripts import run_m1, run_m1b
from vanta import baselines as bl
from scripts import m4_inputs
from vanta import m1, m2, m3
from vanta import walkforward as wf

from scripts import run_m4
from vanta import m4

ROOT = Path(__file__).resolve().parents[1]
MAIN_BEFORE_M4 = "e1f1400"                 # main when R22-3 started
M1_AFTER_R25_1 = "072e524"
M4_INPUTS_AFTER_AMENDMENT_8 = "19e1336"


# ---------------------------------------------------------------------------------------------------------------- seeds and constants
def test_25_distinct_model_seeds_and_run_0_is_m3s():
    seeds = [s for r in m4.RUNS for s in m4.run_seeds(r)]
    assert m4.RUNS == (0, 1, 2, 3, 4)
    assert len(seeds) == 25 and len(set(seeds)) == 25
    assert all(m4.run_seeds(r) == tuple(range(5 * r, 5 * r + 5)) for r in m4.RUNS)
    assert m4.run_seeds(0) == tuple(bl.B1_SEEDS) == tuple(m3.B1_SEEDS)
    with pytest.raises(ValueError):
        m4.run_seeds(5)


def test_fixed_constants_are_the_m3_ones():
    assert m4.DATA_END == pd.Timestamp("2026-09-30")
    assert (m4.Q, m4.CAP, m4.TAU_WEEKS, m4.ESS_FLOOR, m4.WINDOW_WEEKS) == (m3.Q, m3.CAP, m3.TAU_WEEKS, m3.ESS_FLOOR, m3.WINDOW_WEEKS)
    assert m4.ARMS == m3.ARMS and m4.JUDGED_HORIZONS == (20, 60) and m4.ALL_HORIZONS == (5, 20, 60)
    assert m4.B1_M4_GRID is bl.B1_PARAM_GRID
    assert (m4.FDR_LIMIT, m4.YEAR_FDR_LIMIT, m4.PUBLICATION_RATE) == (0.35, 0.5, 0.20)
    assert (m4.N_BOOT, m4.BOOT_SEED) == (2000, 11)


def test_nothing_the_plan_fixes_is_a_command_line_option():
    opts = {o for a in run_m4.build_parser()._actions for o in a.option_strings}
    for banned in ("--q", "--cap", "--seed", "--seeds", "--end", "--data-end", "--first-year", "--train-years", "--val-years",
                   "--max-folds", "--n-boot", "--tag", "--tau", "--runs"):
        assert banned not in opts, banned


def test_judged_cells_are_the_floor_run_at_20_and_60():
    assert m4.is_judged("floor", 20) and m4.is_judged("floor", 60)
    assert not m4.is_judged("floor", 5) and not m4.is_judged("zero", 20) and not m4.is_judged("zero", 60)


# ---------------------------------------------------------------------------------------------------------------- placeholders
def test_the_committed_parameters_are_the_tuned_ones_of_2026_12_09():
    want = {5: (6, 0.08, 10.0), 20: (4, 0.08, 10.0), 60: (6, 0.08, 3.0)}
    for h in m4.ALL_HORIZONS:
        assert m4.m4_params(h) == {**bl.B1_PARAMS, **dict(zip(("depth", "learning_rate", "l2_leaf_reg"), want[h]))}
        m4.require_tuned(h)


def test_a_placeholder_is_refused_except_in_a_mechanics_check(monkeypatch):
    for h in m4.ALL_HORIZONS:
        monkeypatch.setitem(m4.B1_M4_PARAMS_BY_HORIZON, h, dict(bl.B1_PARAMS))
        assert m4.is_placeholder(h)
        with pytest.raises(ValueError, match="placeholder"):
            m4.require_tuned(h)
        m4.require_tuned(h, mechanics=True)                 # a labelled mechanics check is allowed


def test_score_is_refused_while_placeholders_before_any_data_is_read(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "PROCESSED_DATA_DIR", tmp_path)
    monkeypatch.setitem(m4.B1_M4_PARAMS_BY_HORIZON, 20, dict(bl.B1_PARAMS))
    monkeypatch.setattr(run_m4, "_sessions", lambda: pytest.fail("data read before the placeholder check"))
    with pytest.raises(SystemExit, match="placeholder"):
        run_m4.main(["--score", "--horizon", "20"])
    assert not any(tmp_path.rglob("*"))


def test_a_tuned_entry_is_not_a_placeholder(monkeypatch):
    monkeypatch.setitem(m4.B1_M4_PARAMS_BY_HORIZON, 20, {**bl.B1_PARAMS, "depth": 4, "learning_rate": 0.08, "l2_leaf_reg": 3.0})
    assert not m4.is_placeholder(20)
    m4.require_tuned(20)


# ---------------------------------------------------------------------------------------------------------------- seed-mean criteria
def run_(fdr=0.30, n=20, years=None, pub=0.5, diff=0.01):
    """One run's summary. years: {year: (losers, filled)}; default one year matching fdr."""
    if years is None:
        years = {2017: (round(fdr * n), n)} if n else {}
    losers = sum(l for l, _ in years.values()) if years else 0
    filled = sum(f for _, f in years.values()) if years else 0
    if n and years and filled != n:
        raise AssertionError("fixture: years must add up to n")
    return m4.RunSummary(fdr=(losers / filled if filled else float("nan")) if years else float("nan"), n_filled=filled, n_losers=losers,
                         fdr_by_year={y: l / f for y, (l, f) in years.items() if f}, n_filled_by_year={y: f for y, (_, f) in years.items()},
                         publication_rate=pub, diff=diff if filled else float("nan"))


def five(**kw):
    return [run_(**kw) for _ in range(5)]


def test_a_clean_cell_is_go_and_reports_all_five_values():
    g = m4.seed_mean_go(five(), invariants_passed=True)
    assert g["status"] == "GO" and all(g[f"c{i}"] is True for i in range(1, 6))
    assert len(g["spread"]["c2"]["values"]) == 5 and g["spread"]["c2"]["passes"] == 5


def test_c2_is_the_mean_not_the_median():
    # 0.2, 0.2, 0.3, 0.5, 0.6: mean 0.36 fails, median 0.30 would pass
    runs = [run_(years={2017: (l, 10)}, n=10) for l in (2, 2, 3, 5, 6)]
    g = m4.seed_mean_go(runs, invariants_passed=True)
    assert g["c2_value"] == pytest.approx(0.36) and g["c2"] is False and g["status"] == "NO-GO"


def test_c2_is_the_mean_of_the_runs_not_the_pooled_fdr():
    # run 0: 10 of 100 losers; runs 1-4: 9 of 20 each. Mean (0.1 + 4 x 0.45) / 5 = 0.38 fails; pooled 46 / 180 = 0.256 would pass
    runs = [run_(years={2017: (10, 100)}, n=100)] + [run_(years={2017: (9, 20)}, n=20) for _ in range(4)]
    g = m4.seed_mean_go(runs, invariants_passed=True)
    assert g["c2_value"] == pytest.approx(0.38) and g["c2"] is False


def test_c3_is_the_mean_over_runs_of_each_year_and_the_worst_year_mean_is_only_reported():
    # run r's bad year is 2016 + r at 0.6; every other year 0.2. Each year's mean (0.6 + 4 x 0.2) / 5 = 0.28 passes; the mean of the runs'
    # own worst years is 0.6, which would fail if judged. Each run's own FDR is 14 / 50 = 0.28.
    runs = []
    for r in range(5):
        years = {y: (6 if y == 2016 + r else 2, 10) for y in range(2016, 2021)}
        runs.append(run_(years=years, n=50))
    g = m4.seed_mean_go(runs, invariants_passed=True)
    assert g["c3"] is True
    assert g["c3_year_means"] == {y: pytest.approx(0.28) for y in range(2016, 2021)}
    assert g["worst_year_mean_reported"] == pytest.approx(0.6)
    assert g["spread"]["c3"]["passes"] == 0                          # no run passes on its own worst year
    assert g["status"] == "GO"


def test_c3_a_run_with_no_filled_trade_in_a_year_is_left_out_of_that_years_mean():
    # 2018: run 0 published nothing; runs 1-4 at 0.55. Correct mean 0.55 fails (a zero for run 0 would give 0.44 and pass)
    base = {2017: (2, 10)}
    runs = [run_(years=base, n=10)] + [run_(years={**base, 2018: (11, 20)}, n=30) for _ in range(4)]
    g = m4.seed_mean_go(runs, invariants_passed=True)
    assert g["c3_year_means"][2018] == pytest.approx(0.55) and g["c3_n_runs_by_year"][2018] == 4
    assert g["c3"] is False


def test_c3_a_year_in_which_no_run_published_is_not_judged():
    runs = five(years={2017: (2, 10)}, n=10)
    g = m4.seed_mean_go(runs, invariants_passed=True)
    assert set(g["c3_year_means"]) == {2017} and g["c3"] is True


def test_a_run_with_no_filled_trade_at_all_fails_c2_and_c5():
    runs = five() [:4] + [run_(n=0, years={}, diff=0.5)]
    g = m4.seed_mean_go(runs, invariants_passed=True)
    assert g["c2"] is False and g["c5"] is False and g["status"] == "NO-GO"
    assert g["c4"] is True                                            # publication is still defined


def test_one_filled_trade_is_defined():
    runs = five()[:4] + [run_(years={2017: (0, 1)}, n=1, diff=0.02)]
    g = m4.seed_mean_go(runs, invariants_passed=True)
    assert g["c2"] is True and g["c5"] is True


@pytest.mark.parametrize("field,value,ok", [
    ("c2", 0.35, True), ("c2", 0.35 + 1e-9, False),
    ("c3", 0.5, True), ("c3", 0.5 + 1e-9, False),
    ("c4", 0.20, True), ("c4", 0.20 - 1e-9, False),
    ("c5", 0.0, True), ("c5", -1e-15, False),
])
def test_exact_boundaries(field, value, ok):
    runs = five()
    if field == "c2":
        runs = [m4.RunSummary(**{**r._asdict(), "fdr": value}) for r in runs]
    elif field == "c3":
        runs = [m4.RunSummary(**{**r._asdict(), "fdr_by_year": {2017: value}}) for r in runs]
    elif field == "c4":
        runs = [m4.RunSummary(**{**r._asdict(), "publication_rate": value}) for r in runs]
    else:
        runs = [m4.RunSummary(**{**r._asdict(), "diff": value}) for r in runs]
    assert m4.seed_mean_go(runs, invariants_passed=True)[field] is ok


def test_c2_c3_c4_mean_rounding_tolerance_but_none_on_c5():
    # values whose exact mean is the threshold but whose float mean is a hair above it
    vals = [0.1, 0.1, 0.45, 0.55, 0.55]
    assert np.mean(vals) > 0.35
    runs = [m4.RunSummary(**{**r._asdict(), "fdr": v}) for r, v in zip(five(), vals)]
    assert m4.seed_mean_go(runs, invariants_passed=True)["c2"] is True
    years = [0.273, 0.667, 0.526, 0.958, 0.076]
    assert np.mean(years) > 0.5
    runs = [m4.RunSummary(**{**r._asdict(), "fdr_by_year": {2017: v}}) for r, v in zip(five(), years)]
    assert m4.seed_mean_go(runs, invariants_passed=True)["c3"] is True
    pubs = [0.132, 0.173, 0.157, 0.41, 0.128]
    assert np.mean(pubs) < 0.2
    runs = [m4.RunSummary(**{**r._asdict(), "publication_rate": v}) for r, v in zip(five(), pubs)]
    assert m4.seed_mean_go(runs, invariants_passed=True)["c4"] is True
    diffs = [1e-13, -1e-13, 0.0, 0.0, -1e-14]                        # mean -2e-15 < 0
    runs = [m4.RunSummary(**{**r._asdict(), "diff": d}) for r, d in zip(five(), diffs)]
    assert m4.seed_mean_go(runs, invariants_passed=True)["c5"] is False


def test_c1_failing_makes_the_cell_no_go():
    g = m4.seed_mean_go(five(), invariants_passed=False)
    assert g["c1"] is False and g["status"] == "NO-GO"


@pytest.mark.parametrize("n", [0, 1, 4])
def test_fewer_than_five_runs_is_incomplete_never_a_verdict(n):
    g = m4.seed_mean_go(five()[:n], invariants_passed=True)
    assert g["status"] == "INCOMPLETE"
    assert all(g[f"c{i}"] is None for i in range(2, 6))


def test_more_than_five_runs_is_an_error():
    with pytest.raises(ValueError):
        m4.seed_mean_go(five() + five()[:1], invariants_passed=True)


def test_spread_values_min_max_std_and_passes():
    runs = [m4.RunSummary(**{**r._asdict(), "publication_rate": p}) for r, p in zip(five(), (0.1, 0.2, 0.3, 0.4, 0.5))]
    s = m4.seed_mean_go(runs, invariants_passed=True)["spread"]["c4"]
    assert s["values"] == pytest.approx([0.1, 0.2, 0.3, 0.4, 0.5])
    assert (s["min"], s["max"]) == pytest.approx((0.1, 0.5))
    assert s["std"] == pytest.approx(float(np.std([0.1, 0.2, 0.3, 0.4, 0.5], ddof=1)))
    assert s["passes"] == 4


# ---------------------------------------------------------------------------------------------------------------- run summary from logs
def _log(weeks, y, published=True, status="FILLED"):
    rows = [dict(decision_date=w, symbol=f"S{i}", published=published, fill_status=status, y_net=v, entry_date=w + pd.Timedelta(days=3),
                 label_end_date=w + pd.Timedelta(days=28)) for w, vals in zip(weeks, y) for i, v in enumerate(vals)]
    return pd.DataFrame(rows, columns=["decision_date", "symbol", "published", "fill_status", "y_net", "entry_date", "label_end_date"])


WEEKS = pd.date_range("2016-01-08", periods=120, freq="W-FRI")


def test_run_summary_matches_m2_on_the_judged_weeks():
    rng = np.random.default_rng(3)
    gated = _log(WEEKS[::2], [rng.normal(0.01, 0.05, 3) for _ in WEEKS[::2]])
    ung = _log(WEEKS, [rng.normal(0.0, 0.05, 10) for _ in WEEKS])
    f = WEEKS[10]
    s = m4.run_summary(gated, ung, WEEKS, f)
    c = m2.go_criteria(gated, ung, WEEKS, 20, first_judged_week=f, invariants_passed=True, n_boot=10)
    assert s.fdr == pytest.approx(c["c2"]["fdr"]) and s.n_filled == c["c2"]["n_filled"]
    assert s.fdr_by_year == pytest.approx(c["c3"]["fdr_by_year"]) and s.publication_rate == pytest.approx(c["c4"]["publication_rate"])
    assert s.diff == pytest.approx(c["c5"]["diff"])


def test_run_summary_with_one_filled_trade_has_a_diff():
    gated = _log(WEEKS[20:21], [[0.03]])
    ung = _log(WEEKS[20:22], [[0.01], [0.02]])
    s = m4.run_summary(gated, ung, WEEKS, WEEKS[0])
    assert s.n_filled == 1 and s.diff == pytest.approx(0.03 - 0.015)


# ---------------------------------------------------------------------------------------------------------------- bootstrap
def _pair(rng, shift=0.0):
    g = _log(WEEKS[::3], [rng.normal(0.01, 0.05, 2) + shift for _ in WEEKS[::3]])
    u = _log(WEEKS, [rng.normal(0.0, 0.05, 10) for _ in WEEKS])
    return g, u


def test_bootstrap_with_five_identical_runs_is_m1s_paired_bootstrap():
    g, u = _pair(np.random.default_rng(1))
    draws, n_drop = m4.seed_mean_diff_bootstrap([(g, u)] * 5, n_boot=200, seed=11, block_len=4)
    ref = m1.weekly_block_bootstrap_diff(g["y_net"], m1.weekly_ids(g), u["y_net"], m1.weekly_ids(u), 200, 11, 4)
    np.testing.assert_allclose(draws, ref)
    assert n_drop == int((~np.isfinite(ref)).sum())


def test_bootstrap_at_block_len_1_with_non_prefix_gated_weeks_is_m1s():
    """TESTER 2: m1 keeps the union in order of first appearance (gated weeks, then ungated) and sorts only when block_len > 1."""
    rng = np.random.default_rng(4)
    w = WEEKS[:60]
    g = _log(w[30:], [rng.normal(0.01, 0.05, 2) for _ in w[30:]])
    u = _log(w, [rng.normal(0.0, 0.05, 10) for _ in w])
    draws, _ = m4.seed_mean_diff_bootstrap([(g, u)], n_boot=300, seed=11, block_len=1)
    ref = m1.weekly_block_bootstrap_diff(g["y_net"], m1.weekly_ids(g), u["y_net"], m1.weekly_ids(u), 300, 11, 1)
    np.testing.assert_allclose(draws, ref)
    draws5, _ = m4.seed_mean_diff_bootstrap([(g, u)] * 5, n_boot=300, seed=11, block_len=1)
    np.testing.assert_allclose(draws5, ref)


def test_bootstrap_uses_the_same_weeks_for_every_run():
    g, u = _pair(np.random.default_rng(2))
    shifted = [(g.assign(y_net=g["y_net"] + 0.01 * r), u) for r in range(5)]           # run r = run 0 + 0.01 r on every gated trade
    draws, _ = m4.seed_mean_diff_bootstrap(shifted, n_boot=200, seed=11, block_len=4)
    base, _ = m4.seed_mean_diff_bootstrap([(g, u)] * 5, n_boot=200, seed=11, block_len=4)
    np.testing.assert_allclose(draws, base + 0.02, atol=1e-12)                            # mean shift (0+1+2+3+4)/5 x 0.01, every draw


def test_bootstrap_counts_dropped_draws():
    g = _log(WEEKS[:1], [[0.02]])                                       # one gated week: most draws miss it
    u = _log(WEEKS[:40], [[0.0, 0.01] for _ in range(40)])
    draws, n_drop = m4.seed_mean_diff_bootstrap([(g, u)] * 5, n_boot=100, seed=11, block_len=4)
    assert n_drop == int((~np.isfinite(draws)).sum()) and n_drop > 0


# ---------------------------------------------------------------------------------------------------------------- output isolation
@pytest.fixture
def tree(tmp_path, monkeypatch):
    root = tmp_path / "processed"
    root.mkdir()
    monkeypatch.setattr(config, "PROCESSED_DATA_DIR", root)
    monkeypatch.setattr(config, "LOG_DIR", tmp_path / "logs")
    saved = (run_m1b.M1B_DIR, run_m1b.M1_DIR, run_m1.M1_DIR)
    days = pd.bdate_range("2015-12-01", "2018-12-31")                  # a synthetic Nifty 50: no real data is read by a unit test
    monkeypatch.setattr(run_m4, "_nifty", lambda mechanics: pd.Series(10000 + np.arange(len(days)) * 1.5, index=days, name="close"))
    yield root
    run_m1b.M1B_DIR, run_m1b.M1_DIR, run_m1.M1_DIR = saved


def test_importing_run_m4_changes_no_shared_path():
    import importlib
    before = (run_m1b.M1B_DIR, run_m1b.M1_DIR, run_m1.M1_DIR)
    importlib.reload(run_m4)
    assert (run_m1b.M1B_DIR, run_m1b.M1_DIR, run_m1.M1_DIR) == before


def test_every_output_path_is_under_m4_or_the_m4_report(tree):
    out = tree / "m4"
    paths = [run_m4.out_dir(), run_m4.inputs_dir(), run_m4.tuned_path(20), run_m4.scored_path(20, 3), run_m4.label_dir(60),
             run_m4.features_dir(), run_m4.log_path(20, "floor", 2, "a"), run_m4.meta_path(20, "floor", 4), run_m4.coverage_path(20)]
    assert all(out in p.parents or p == out for p in paths), paths
    assert run_m4.report_path() == config.LOG_DIR / "m4_report.md"
    for p in (run_m4.out_dir(True), run_m4.scored_path(20, 0, True), run_m4.report_path(True)):
        assert out not in p.parents and p != run_m4.report_path(), p              # a mechanics check never writes the real folder
        assert "mechanics" in str(p).lower()


def test_routing_points_every_cache_global_at_m4_inputs_and_restores_them(tree):
    before = (run_m1b.M1B_DIR, run_m1b.M1_DIR, run_m1.M1_DIR)
    with run_m4.routed() as d:
        assert d == tree / "m4" / "inputs"
        assert run_m1b.M1B_DIR == d and run_m1.M1_DIR == d
        assert run_m1b.M1_DIR != config.PROCESSED_DATA_DIR / "m1"
        assert tree / "m4" in run_m1b.M1_DIR.parents
    assert (run_m1b.M1B_DIR, run_m1b.M1_DIR, run_m1.M1_DIR) == before


def test_isolated_inputs_never_fall_back_to_an_older_liquidity_rank_file(tree, tmp_path, monkeypatch):
    """LEAD (iii), the R21-5 round 1 bug: run_m1b.liquidity_rank_frame scans its OWN M1_DIR for an older liquidity_rank_* chosen by mtime.
    Bait files, newer than every adjusted-price file, sit in m1/, m1b/ and m4/inputs/; the rank must be computed, never read from one."""
    adj = tmp_path / "adj"
    adj.mkdir()
    (adj / "X.parquet").write_bytes(b"")
    monkeypatch.setattr(config, "ADJUSTED_PRICES_DIR", adj)
    bait = pd.DataFrame({"date": pd.to_datetime(["2020-01-01"]), "symbol": ["BAIT"], "liquidity_rank": [1.0]})
    computed = pd.DataFrame({"date": pd.to_datetime(["2020-01-01"]), "symbol": ["FRESH"], "liquidity_rank": [1.0]})
    for d in (tree / "m1", tree / "m1b", tree / "m4" / "inputs"):
        d.mkdir(parents=True, exist_ok=True)
        bait.to_parquet(d / "liquidity_rank_2010-01-01.parquet")
    monkeypatch.setattr(run_m1, "liquidity_rank_frame", lambda start: computed)
    with run_m4.routed():
        got = run_m1b.liquidity_rank_frame(pd.Timestamp("2015-01-01"))
    assert list(got["symbol"]) == ["FRESH"]


def test_hold_label_dir_carries_the_cap_and_the_label_code():
    d = run_m4.label_dir(20)
    assert f"end{m4.DATA_END.date()}" in d.name and m3.hold_label_source_fp() in d.name and "h20" in d.name


# ---------------------------------------------------------------------------------------------------------------- tuning reads fold 0 only
def _toy_sessions():
    return pd.DatetimeIndex(pd.bdate_range("2010-01-01", "2016-12-30"))


def _toy_cands(sessions):
    weeks = sessions[::5]
    return pd.DataFrame([dict(decision_date=w, symbol=f"S{i}", liquidity_rank=float(i + 1)) for w in weeks for i in range(3)])


def test_tuning_reads_nothing_outside_fold_0s_inner_split(tree, monkeypatch):
    seen = {}
    sessions = _toy_sessions()
    monkeypatch.setattr(run_m4, "_sessions", lambda: sessions)
    monkeypatch.setattr(run_m4, "_candidates", lambda s, mechanics=False: _toy_cands(s))

    def labels(cands, h, s):
        seen["labels"] = cands["decision_date"].max()
        return cands.assign(y_net=0.01, label_end_date=cands["decision_date"], fill_status="FILLED", cost_impact=0.0)

    def features(df, s, mechanics=False):
        seen["features"] = df["decision_date"].max()
        return df[["decision_date", "symbol"]].assign(x=1.0), ["x"]

    def choose(grid, model_for, panel, lab, fold, s, seed=0):
        seen.update(grid=grid, seed=seed, fold=fold, panel=panel["decision_date"].max(), lab=lab["decision_date"].max())
        return {"depth": 4, "learning_rate": 0.08, "l2_leaf_reg": 3.0}

    monkeypatch.setattr(run_m4, "_labels", labels)
    monkeypatch.setattr(run_m4, "_features", features)
    monkeypatch.setattr(bl, "choose_hyperparameters", choose)
    run_m4.run_tune(20, force=False)
    f0 = seen["fold"]
    assert f0.fold_id == 0 and seen["grid"] is bl.B1_PARAM_GRID and seen["seed"] == 0
    assert seen["features"] >= f0.test_start              # Round 1 item 1: the panel is built for ALL candidates (check_inputs applies there)
    for k in ("labels", "panel", "lab"):                    # ... but labels and the tuner's rows stop before fold 0's test year
        assert seen[k] < f0.test_start, k
    got = json.loads(run_m4.tuned_path(20).read_text())
    assert got == {**bl.B1_PARAMS, "depth": 4, "learning_rate": 0.08, "l2_leaf_reg": 3.0}
    assert all(tree / "m4" in p.parents for p in tree.rglob("*") if p.is_file())


def _tune_world(monkeypatch, poison: bool):
    """12 names a week, 2010-2016. Input x is EMPTY before 2015 for one column (as delivery is before 2019) and filled later; the real
    check_inputs runs on whatever panel is built. poison: every input and label from fold 0's test start on is replaced by garbage."""
    sessions = _toy_sessions()
    rng = np.random.default_rng(9)
    weeks = sessions[::5]
    cands = pd.DataFrame([dict(decision_date=w, symbol=f"S{i:02d}", liquidity_rank=float(i + 1)) for w in weeks for i in range(12)])
    cands["x"] = rng.normal(0, 1, len(cands))
    test_start = wf.make_folds(sessions, 20, train_years=4, val_years=1, first_year=2010, include_val_in_fit=False)[0].test_start
    late = cands["decision_date"] >= test_start
    if poison:
        cands.loc[late, "x"] = rng.normal(0, 1e9, int(late.sum()))
    monkeypatch.setattr(run_m4, "_sessions", lambda: sessions)
    monkeypatch.setattr(run_m4, "_candidates", lambda s, mechanics=False: cands[["decision_date", "symbol", "liquidity_rank"]].copy())

    def labels(c, h, s):
        out = c.merge(cands[["decision_date", "symbol", "x"]], on=["decision_date", "symbol"])
        y = out["x"] + rng.normal(0, 0.1, len(out))
        y[out["decision_date"] >= test_start] = -out["x"] if poison else y
        return out.drop(columns="x").assign(y_net=y, label_end_date=out["decision_date"], fill_status="FILLED", cost_impact=0.0)

    def features(df, s, mechanics=False):
        panel = df[["decision_date", "symbol"]].merge(cands[["decision_date", "symbol", "x"]], on=["decision_date", "symbol"])
        panel["late_only"] = np.where(panel["decision_date"] >= pd.Timestamp("2015-01-01"), 1.0, np.nan)
        m4_inputs.check_inputs(panel, ["x", "late_only"])
        return panel, ["x", "late_only"]

    class Model:                                                        # sign of the fitted slope, flipped for depth 6
        def __init__(self, p):
            self.p = p

        def fit(self, X, y):
            self.b = float(np.polyfit(X[:, 0], y, 1)[0])
            return self

        def predict(self, X):
            return X[:, 0] * self.b * (1 if self.p["depth"] == 4 else -1)

    monkeypatch.setattr(run_m4, "_labels", labels)
    monkeypatch.setattr(run_m4, "_features", features)
    monkeypatch.setattr(bl, "b1_model_factory", lambda **p: (lambda seed: Model(p)))


def test_tuning_runs_when_an_input_is_empty_before_2015_and_filled_later(tree, monkeypatch):
    _tune_world(monkeypatch, poison=False)
    run_m4.run_tune(20, force=False)
    assert json.loads(run_m4.tuned_path(20).read_text())["depth"] == 4


def test_poisoning_every_input_and_label_from_the_test_start_on_changes_nothing(tree, monkeypatch):
    _tune_world(monkeypatch, poison=False)
    run_m4.run_tune(20, force=False)
    clean = run_m4.tuned_path(20).read_text()
    _tune_world(monkeypatch, poison=True)
    run_m4.run_tune(20, force=True)
    assert run_m4.tuned_path(20).read_text() == clean


# ---------------------------------------------------------------------------------------------------------------- score: per run, resumable
def test_each_run_fits_with_its_own_five_seeds(monkeypatch):
    got = {}
    monkeypatch.setattr(bl, "make_fit_fn", lambda panel, cols, factory, seeds, target: got.setdefault("seeds", []).append(tuple(seeds)))
    for r in m4.RUNS:
        run_m4.fit_fn_for_run(pd.DataFrame(), ["x"], 20, r, mechanics=True)
    assert got["seeds"] == [m4.run_seeds(r) for r in m4.RUNS]


def _score_world(tree, monkeypatch):
    calls = []
    sessions = _toy_sessions()
    monkeypatch.setitem(m4.B1_M4_PARAMS_BY_HORIZON, 20, {**bl.B1_PARAMS, "depth": 4, "learning_rate": 0.08, "l2_leaf_reg": 3.0})
    monkeypatch.setattr(run_m4, "_sessions", lambda: sessions)
    monkeypatch.setattr(run_m4, "_candidates", lambda s, mechanics=False: _toy_cands(s))
    monkeypatch.setattr(run_m4, "_labels", lambda c, h, s: c.assign(y_net=0.01, label_end_date=c["decision_date"], fill_status="FILLED", cost_impact=0.0))
    monkeypatch.setattr(run_m4, "_features", lambda df, s, mechanics=False: (df[["decision_date", "symbol"]].assign(x=1.0), ["x"]))
    monkeypatch.setattr(run_m4, "write_coverage", lambda *a, **k: None)

    def one(h, r, df, panel, cols, folds, s, mechanics):
        calls.append(r)
        return df[["decision_date", "symbol"]].assign(score=float(r) + np.arange(len(df)) / 1e6)

    monkeypatch.setattr(run_m4, "score_one_run", one)
    return calls


def test_score_runs_all_five_and_resumes_per_run_with_the_same_result(tree, monkeypatch):
    calls = _score_world(tree, monkeypatch)
    run_m4.run_score(20, force=False)
    assert calls == [0, 1, 2, 3, 4]
    first = {r: pd.read_parquet(run_m4.scored_path(20, r)) for r in m4.RUNS}
    run_m4.run_score(20, force=False)
    assert calls == [0, 1, 2, 3, 4]                                    # nothing redone
    run_m4.scored_path(20, 3).unlink()
    run_m4.run_score(20, force=False)
    assert calls == [0, 1, 2, 3, 4, 3]                                 # only the missing run
    for r in m4.RUNS:
        pd.testing.assert_frame_equal(pd.read_parquet(run_m4.scored_path(20, r)), first[r])


TUNED_A = {**bl.B1_PARAMS, "depth": 4, "learning_rate": 0.08, "l2_leaf_reg": 3.0}
TUNED_B = {**bl.B1_PARAMS, "depth": 6, "learning_rate": 0.03, "l2_leaf_reg": 10.0}


def _bytes(h=20):
    return {r: run_m4.scored_path(h, r).read_bytes() for r in m4.RUNS}


def test_each_scored_run_has_a_stamp_with_everything_that_makes_it(tree, monkeypatch):
    _score_world(tree, monkeypatch)
    run_m4.run_score(20, force=False)
    st = [json.loads(run_m4.stamp_path(20, r).read_text()) for r in m4.RUNS]
    for r, x in zip(m4.RUNS, st):
        assert x["run"] == r and x["seeds"] == list(m4.run_seeds(r)) and x["params"] == TUNED_A
        for k in ("panel_key", "label_key", "label_data_fp", "folds", "code"):
            assert x[k], k
        assert set(x["code"]) == {"vanta/m4.py", "scripts/m4_inputs.py", "vanta/baselines.py"}
    strip = [{k: v for k, v in x.items() if k not in ("run", "seeds")} for x in st]
    assert all(x == strip[0] for x in strip)


@pytest.mark.parametrize("change", ["params", "labels", "panel"])
def test_score_stops_on_a_different_stamp_and_overwrites_nothing(tree, monkeypatch, change):
    calls = _score_world(tree, monkeypatch)
    run_m4.run_score(20, force=False)
    before = _bytes()
    if change == "params":
        monkeypatch.setitem(m4.B1_M4_PARAMS_BY_HORIZON, 20, TUNED_B)
    elif change == "labels":
        monkeypatch.setattr(run_m4, "_labels", lambda c, h, s: c.assign(y_net=0.02, label_end_date=c["decision_date"], fill_status="FILLED",
                                                                       cost_impact=0.0))
    else:
        monkeypatch.setattr(run_m4, "_features", lambda df, s, mechanics=False: (df[["decision_date", "symbol"]].assign(x=2.0), ["x"]))
    with pytest.raises(SystemExit, match="stamp"):
        run_m4.run_score(20, force=False)
    assert calls == [0, 1, 2, 3, 4] and _bytes() == before


def test_score_stops_on_a_missing_stamp(tree, monkeypatch):
    calls = _score_world(tree, monkeypatch)
    run_m4.run_score(20, force=False)
    run_m4.stamp_path(20, 2).unlink()
    with pytest.raises(SystemExit, match="stamp"):
        run_m4.run_score(20, force=False)
    assert calls == [0, 1, 2, 3, 4]


def test_force_rescores_every_run_and_restamps(tree, monkeypatch):
    calls = _score_world(tree, monkeypatch)
    run_m4.run_score(20, force=False)
    monkeypatch.setitem(m4.B1_M4_PARAMS_BY_HORIZON, 20, TUNED_B)
    run_m4.run_score(20, force=True)
    assert calls == [0, 1, 2, 3, 4] * 2
    assert all(json.loads(run_m4.stamp_path(20, r).read_text())["params"] == TUNED_B for r in m4.RUNS)


def _restamp(h, r, **change):
    p = run_m4.stamp_path(h, r)
    p.write_text(json.dumps({**json.loads(p.read_text()), **change}))


def test_a_cell_is_refused_when_runs_were_scored_under_different_parameters(tree, monkeypatch):
    """TESTER 1(i): run 3 stamped with other parameters; nothing about the current vanta/m4.py would show it."""
    _score_world(tree, monkeypatch)
    run_m4.run_score(20, force=False)
    _restamp(20, 3, params=TUNED_B)
    with pytest.raises(SystemExit, match="run 3"):
        run_m4.run_cell(20, "floor", force=False)


def test_a_cell_is_refused_when_the_committed_parameters_changed(tree, monkeypatch):
    _score_world(tree, monkeypatch)
    run_m4.run_score(20, force=False)
    monkeypatch.setitem(m4.B1_M4_PARAMS_BY_HORIZON, 20, TUNED_B)
    with pytest.raises(SystemExit, match="committed"):
        run_m4.run_cell(20, "floor", force=False)


def test_a_cell_is_refused_when_one_run_has_another_panel(tree, monkeypatch):
    _score_world(tree, monkeypatch)
    run_m4.run_score(20, force=False)
    _restamp(20, 1, panel_key="other")
    with pytest.raises(SystemExit, match="run 1"):
        run_m4.run_cell(20, "floor", force=False)


def test_cell_meta_takes_the_parameters_and_the_scored_file_from_the_run_itself(tree, monkeypatch):
    _score_world(tree, monkeypatch)
    run_m4.run_score(20, force=False)
    base = run_m4.cell_meta_base(20, 2)
    assert base["b1_params"] == TUNED_A == base["stamp"]["params"]
    assert base["scored_sha"] == run_m4.file_sha(run_m4.scored_path(20, 2))
    monkeypatch.setitem(m4.B1_M4_PARAMS_BY_HORIZON, 20, TUNED_B)             # the current file says something else
    assert run_m4.cell_meta_base(20, 2)["b1_params"] == TUNED_A


def test_a_cell_is_refused_while_any_run_has_no_scores(tree, monkeypatch):
    _score_world(tree, monkeypatch)
    run_m4.run_score(20, force=False)
    run_m4.scored_path(20, 4).unlink()
    with pytest.raises(SystemExit, match="run 4"):
        run_m4.run_cell(20, "floor", force=False)


# ---------------------------------------------------------------------------------------------------------------- report
def _write_scored(h, r, rng, params=None):
    out = run_m4.out_dir()
    out.mkdir(parents=True, exist_ok=True)
    pd.DataFrame({"decision_date": WEEKS, "symbol": "S0", "score": rng.normal(0, 1, len(WEEKS))}).to_parquet(run_m4.scored_path(h, r))
    run_m4.stamp_path(h, r).write_text(json.dumps(dict(run=r, seeds=list(m4.run_seeds(r)), params=params or m4.m4_params(h),
                                                       panel_key="p", label_key="l", label_data_fp="d", folds=["f"], code={"x": "y"})))


def _write_cell(h, impact, r, first_judged, rng, weeks=WEEKS, shift=0.0):
    out = run_m4.out_dir()
    out.mkdir(parents=True, exist_ok=True)
    if not run_m4.scored_path(h, r).exists():
        _write_scored(h, r, rng)
    for arm in (*m4.ARMS, "ungated"):
        n = 10 if arm == "ungated" else 2
        wk = weeks if arm == "ungated" else weeks[::2]
        lg = _log(wk, [rng.normal(0.01 + shift, 0.05, n) for _ in wk])
        lg.assign(arm=arm).to_parquet(run_m4.log_path(h, impact, r, arm))
    run_m4.meta_path(h, impact, r).write_text(json.dumps(dict(
        horizon=h, impact=impact, run=r, seeds=list(m4.run_seeds(r)), scored_weeks=[d.date().isoformat() for d in weeks],
        n_scored_weeks=len(weeks),
        first_scored_week=weeks[0].date().isoformat(), first_judged_week=first_judged.date().isoformat(), counts={}, judged_counts={},
        fill_status={}, n_unscored_candidates=0, n_nan_score_candidates=0, **run_m4.cell_meta_base(h, r))))


def _all_cells(rng, skip=()):
    for h in m4.ALL_HORIZONS:
        for imp in m4.IMPACTS:
            for r in m4.RUNS:
                if (h, imp, r) not in skip:
                    _write_cell(h, imp, r, WEEKS[60], rng)


def test_report_has_the_seed_mean_go_table_spread_and_unjudged_worst_year(tree):
    _all_cells(np.random.default_rng(5))
    text = run_m4.report(n_boot=50, invariants=(True, "stub"))
    assert text.startswith("# M4 report")
    assert "re-test on the same window" in text                       # opens with section 1
    for s in ("GO table", "mean over the 5 runs", "worst year", "NOT JUDGED", "passes alone", "std", "dropped draws",
              "Input coverage", "row ages", "M3 original", "M3 data-corrected", "within the M4 seed spread are not evidence",
              "Publication rate by year", "FDP in up weeks", "down weeks", "Gates applied and not applied", "gates NOT APPLIED",
              "Per-year realised FDR and net return per published signal, per run"):
        assert s in text, s
    assert "INCOMPLETE" not in text
    assert run_m4.report_path().exists() is False                     # report() returns text; main writes it


def test_report_with_four_runs_of_a_judged_cell_says_incomplete(tree):
    _all_cells(np.random.default_rng(5), skip={(20, "floor", 2)})
    text = run_m4.report(n_boot=50, invariants=(True, "stub"))
    line = [l for l in text.splitlines() if l.startswith("| floor | a | 20 |")]
    assert line and "INCOMPLETE" in line[0] and "| GO |" not in line[0] and "NO-GO" not in line[0]


def _row(text, h, imp="floor", arm="a"):
    line = [l for l in text.splitlines() if l.startswith(f"| {imp} | {arm} | {h} |")]
    assert line, (h, imp, arm)
    return line[0]


def test_report_refuses_stale_logs_after_score_force_without_impact(tree):
    """TESTER 1(ii): --score --force rewrote run 1's scores; the cell logs still belong to the old file."""
    rng = np.random.default_rng(5)
    _all_cells(rng)
    _write_scored(20, 1, rng)
    text = run_m4.report(n_boot=50, invariants=(True, "stub"))
    assert "REFUSED" in _row(text, 20) and "run 1" in _row(text, 20)
    assert "REFUSED" in _row(text, 20, "zero")
    assert "REFUSED" not in _row(text, 60)


def test_report_refuses_runs_stamped_with_different_parameters(tree):
    rng = np.random.default_rng(5)
    _all_cells(rng)
    _restamp(60, 4, params=TUNED_B)
    text = run_m4.report(n_boot=50, invariants=(True, "stub"))
    assert "REFUSED" in _row(text, 60) and "run 4" in _row(text, 60)


def test_report_refuses_a_cell_whose_runs_judge_different_weeks(tree):
    rng = np.random.default_rng(5)
    _all_cells(rng)
    _write_cell(60, "floor", 1, WEEKS[61], rng)
    text = run_m4.report(n_boot=50, invariants=(True, "stub"))
    line = [l for l in text.splitlines() if l.startswith("| floor | a | 60 |")]
    assert line and "REFUSED" in line[0]


# ---------------------------------------------------------------------------------------------------------------- M3 untouched
def test_m3_and_shared_files_are_unchanged():
    files = ["scripts/run_m3.py", "vanta/m3.py", "scripts/run_baselines.py", "vanta/baselines.py", "vanta/m2.py",
             "scripts/run_m1.py", "scripts/run_m1b.py", "scripts/run_m2.py", "vanta/labels.py", "scripts/run_paper_log.py"]
    # vanta/m1.py changed in the approved R25-1 (01322e6, 072e524): it is pinned to its content after 072e524, so a further change still fails
    # scripts/m4_inputs.py likewise: forward amendment 8 (owner, 2026-12-25) added the argument may_be_empty, which no M4 or P3 call passes
    for base, paths in ((MAIN_BEFORE_M4, files), (M1_AFTER_R25_1, ["vanta/m1.py"]),
                        (M4_INPUTS_AFTER_AMENDMENT_8, ["scripts/m4_inputs.py"])):
        try:
            r = subprocess.run(["git", "diff", "--quiet", base, "--", *paths], cwd=ROOT, capture_output=True)
        except FileNotFoundError:
            pytest.skip("git not available")
        if r.returncode not in (0, 1):
            pytest.skip(f"git diff could not run: {r.stderr.decode()[:200]}")
        assert r.returncode == 0, f"an M3 / shared file changed (against {base}: {paths})"
