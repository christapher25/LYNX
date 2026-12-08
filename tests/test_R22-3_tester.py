"""TESTER cases for R22-3 (M4 runner, vanta/m4.py and scripts/run_m4.py) at the Round 1 head. Hand-computed seed-mean criteria from
explicit logs, mixed and stale runs, the tuning boundary. tmp dirs and synthetic data only."""
import importlib
import json

import numpy as np
import pandas as pd
import pytest

from scripts import run_m4
from vanta import baselines as bl
from vanta import m1, m2, m4

dev = importlib.import_module("tests.test_R22-3_m4_runner")
tree = dev.tree                                     # fixture (tmp PROCESSED_DATA_DIR / LOG_DIR, synthetic Nifty)
W = pd.date_range("2017-01-06", periods=104, freq="W-FRI")   # two calendar years of weeks: 2017 and 2018 (2019-01-04 is week 104)


W2 = pd.date_range("2017-01-06", periods=260, freq="W-FRI")


def log2(rows):
    return pd.DataFrame([dict(decision_date=W2[i], symbol=f"S{k}", published=True, fill_status="FILLED", y_net=y)
                         for k, (i, y) in enumerate(rows)])


def log(rows):
    """rows: [(week index, y_net)] published FILLED trades."""
    return pd.DataFrame([dict(decision_date=W[i], symbol=f"S{k}", published=True, fill_status="FILLED", y_net=y)
                         for k, (i, y) in enumerate(rows)])


# ---------------------------------------------------------------------------------------------------------------- (a) hand-computed
LOSERS = (1, 2, 3, 4, 9)


def _hand_runs():
    """Five runs with explicit trades. Run r:
      2017: weeks 0..9, one trade each; losers = LOSERS[r] of 10     -> FDR_2017 = LOSERS[r]/10 (skewed: mean != median)
      2018: runs 0..3 trade in weeks 60..63 (4 trades, 2 losers)      -> FDR_2018 = 0.5; run 4 has NO 2018 trade
      net: winners +0.02, losers -0.01; ungated: one trade per week 0..99 of +0.001
    """
    runs = []
    for r in range(5):
        rows = [(i, -0.01 if i < LOSERS[r] else 0.02) for i in range(10)]
        if r < 4:
            rows += [(60, -0.01), (61, -0.01), (62, 0.02), (63, 0.02)]
        runs.append((log(rows), log([(i, 0.001) for i in range(100)])))
    return runs


def test_a_every_criterion_equals_the_hand_computed_seed_mean():
    runs = _hand_runs()
    sums = [m4.run_summary(g, u, W[:100], W[0]) for g, u in runs]
    go = m4.seed_mean_go(sums, invariants_passed=True)
    # c2: run r<4: (LOSERS[r] + 2) / 14; run 4: 9 / 10
    fdr = [(1 + 2) / 14, (2 + 2) / 14, (3 + 2) / 14, (4 + 2) / 14, 9 / 10]
    assert go["c2_value"] == pytest.approx(np.mean(fdr), abs=1e-15) and np.mean(fdr) != pytest.approx(np.median(fdr))
    assert go["c2"] is (bool(np.mean(fdr) <= 0.35))                     # 0.4514 > 0.35: fails
    # c3: 2017 mean of LOSERS/10 = 0.38 over 5 runs; 2018 = 0.5 over the 4 runs that published (run 4 left out), on the boundary
    assert go["c3_year_means"] == pytest.approx({2017: 0.38, 2018: 0.5}) and go["c3_n_runs_by_year"] == {2017: 5, 2018: 4}
    assert go["c3"] is True
    # c4: runs 0-3 publish in 14 of 100 weeks, run 4 in 10 -> mean 0.132 < 0.20
    assert go["c4_value"] == pytest.approx((4 * 0.14 + 0.10) / 5) and go["c4"] is False
    # c5: run r net = mean of its trades - 0.001 (ungated)
    nets = []
    for r in range(5):
        ys = [-0.01 if i < LOSERS[r] else 0.02 for i in range(10)] + ([-0.01, -0.01, 0.02, 0.02] if r < 4 else [])
        nets.append(np.mean(ys) - 0.001)
    assert go["c5_value"] == pytest.approx(np.mean(nets), abs=1e-15) and np.mean(nets) != pytest.approx(np.median(nets))
    assert go["c5"] is (bool(np.mean(nets) >= 0))
    assert go["status"] == "NO-GO"
    # reported, not judged: each run's own worst year, then their mean
    worst = [0.5, 0.5, 0.5, 0.5, 0.9]
    assert go["worst_year_mean_reported"] == pytest.approx(np.mean(worst))
    assert go["spread"]["c2"]["values"] == pytest.approx(fdr) and go["spread"]["c3"]["passes"] == 4


def test_a_c3_passes_on_the_year_means_while_the_worst_year_mean_would_fail():
    """Each run has ONE bad year (FDR 1.0), a different year per run; the other years are clean. Every year's mean over the runs is
    0.2 <= 0.5, so c3 passes; the mean of the runs' own worst years is 1.0 (reported only, never judged)."""
    runs = []
    for r in range(5):
        rows = []
        for yr in range(5):                                             # 2017..2021 at week offsets of 52
            base = 52 * yr
            rows += [(base, -0.01)] if yr == r else [(base, 0.02)]
        runs.append((log2(rows), log2([(52 * yr, 0.0) for yr in range(5)])))
    sums = [m4.run_summary(g, u, W2, W2[0]) for g, u in runs]
    go = m4.seed_mean_go(sums, invariants_passed=True)
    assert all(v == pytest.approx(0.2) for v in go["c3_year_means"].values()) and go["c3"] is True
    assert go["worst_year_mean_reported"] == pytest.approx(1.0)


def test_c_five_identical_runs_give_exactly_the_one_run_bootstrap():
    """One set of week picks per draw for ALL runs: five copies of a run cannot differ from the run alone."""
    g, u = _hand_runs()[1]
    one, _ = m4.seed_mean_diff_bootstrap([(g, u)], n_boot=300, seed=11, block_len=4)
    five, _ = m4.seed_mean_diff_bootstrap([(g, u)] * 5, n_boot=300, seed=11, block_len=4)
    np.testing.assert_allclose(five, one, atol=1e-15)


def test_a_c3_fails_when_one_years_mean_is_above_half_even_though_the_pooled_year_is_not():
    """2018: runs 0-3 publish 1 trade each, all losers (FDR 1.0); run 4 publishes 20 winners. Mean over the 5 runs = 0.8 > 0.5; the
    pooled 2018 FDR would be 4/24 = 0.17. The seed mean must fail c3."""
    runs = []
    for r in range(5):
        rows = [(i, 0.02) for i in range(10)] + ([(60, -0.01)] if r < 4 else [(60 + k % 40, 0.02) for k in range(20)])
        runs.append((log(rows), log([(i, 0.001) for i in range(100)])))
    sums = [m4.run_summary(g, u, W[:100], W[0]) for g, u in runs]
    go = m4.seed_mean_go(sums, invariants_passed=True)
    assert go["c3_year_means"][2018] == pytest.approx(0.8) and go["c3"] is False


def test_d_one_run_through_the_m4_path_gives_m3s_numbers_for_every_criterion():
    g, u = _hand_runs()[2]
    s = m4.run_summary(g, u, W[:100], W[5])
    c = m2.go_criteria(g, u, W[:100], 20, first_judged_week=W[5], invariants_passed=True, n_boot=50)
    assert (s.fdr, s.n_filled) == (pytest.approx(c["c2"]["fdr"]), c["c2"]["n_filled"])
    assert s.fdr_by_year == pytest.approx(c["c3"]["fdr_by_year"])
    assert s.publication_rate == pytest.approx(c["c4"]["publication_rate"]) and s.diff == pytest.approx(c["c5"]["diff"])
    for bl_len in (1, 4):
        a, _ = m4.seed_mean_diff_bootstrap([(g, u)], n_boot=300, seed=11, block_len=bl_len)
        ref = m1.weekly_block_bootstrap_diff(m2._pub_filled(g)["y_net"], m1.weekly_ids(m2._pub_filled(g)),
                                             m2._pub_filled(u)["y_net"], m1.weekly_ids(m2._pub_filled(u)), 300, 11, bl_len)
        np.testing.assert_array_equal(a, ref)


def test_c_each_runs_gate_and_comparator_are_its_own_in_the_bootstrap():
    """Run r's gated trades are shifted by r: the draw mean moves by the mean shift, so no run's comparator or gate is another's."""
    g, u = _hand_runs()[0]
    pairs = [(g.assign(y_net=g["y_net"] + 0.01 * r), u.assign(y_net=u["y_net"] - 0.001 * r)) for r in range(5)]
    a, _ = m4.seed_mean_diff_bootstrap(pairs, n_boot=200, seed=11, block_len=4)
    base, _ = m4.seed_mean_diff_bootstrap([(g, u)] * 5, n_boot=200, seed=11, block_len=4)
    fin = np.isfinite(base)
    np.testing.assert_allclose(a[fin], base[fin] + 0.02 + 0.002, atol=1e-12)


# ---------------------------------------------------------------------------------------------------------------- (f) mixed / stale
def _stamp_all(h=20, **override_by_run):
    rng = np.random.default_rng(0)
    for r in m4.RUNS:
        dev._write_scored(h, r, rng)
    for r, change in override_by_run.items():
        p = run_m4.stamp_path(h, int(r[1:]))
        st = json.loads(p.read_text())
        st.update(change)
        p.write_text(json.dumps(st))


def test_f_consistent_stamps_have_no_problem(tree):
    _stamp_all()
    assert run_m4.stamp_problems(20)[0] == []


@pytest.mark.parametrize("change", [dict(panel_key="other"), dict(label_data_fp="other"), dict(folds=["g"]), dict(code={"x": "z"}),
                                   dict(label_key="other")])
def test_f_any_stamp_field_other_than_run_and_seeds_differing_is_refused(tree, change):
    _stamp_all(r3=change)
    problems = run_m4.stamp_problems(20)[0]
    assert problems and all("run 3" in p for p in problems), problems


def test_f_a_copied_stamp_with_another_runs_seeds_is_refused(tree):
    _stamp_all(r4=dict(run=3, seeds=list(m4.run_seeds(3))))
    assert any("run 4" in p and "seeds" in p for p in run_m4.stamp_problems(20)[0])


def test_f_a_scored_file_without_a_stamp_is_refused_for_cells_and_report(tree):
    _stamp_all()
    run_m4.stamp_path(20, 1).unlink()
    assert any("run 1" in p and "without a stamp" in p for p in run_m4.stamp_problems(20)[0])
    with pytest.raises(SystemExit, match="may not be used together"):
        run_m4.verified_stamps(20)


def test_f_report_refuses_a_cell_whose_logs_came_from_an_older_scored_file(tree):
    rng = np.random.default_rng(1)
    for r in m4.RUNS:
        dev._write_cell(20, "floor", r, W[0], rng)
    runs = {r: run_m4._load_run(20, "floor", r, False) for r in m4.RUNS}
    assert run_m4.cell_state(runs, 20)[0] == "ok"
    pd.DataFrame({"decision_date": dev.WEEKS, "symbol": "S0", "score": rng.normal(0, 1, len(dev.WEEKS))}).to_parquet(
        run_m4.scored_path(20, 2))                                       # --score --force of run 2 without --impact
    state, why = run_m4.cell_state(runs, 20)
    assert state == "REFUSED" and "run 2" in why


def test_f_a_refused_or_incomplete_cell_never_reaches_the_go_table_as_GO(tree):
    rng = np.random.default_rng(2)
    for r in (0, 1, 2, 3):
        dev._write_cell(20, "floor", r, dev.WEEKS[10], rng, shift=0.05)
    ev = run_m4.evaluate_cell({r: run_m4._load_run(20, "floor", r, False) for r in m4.RUNS}, 20, "floor", True, 20)
    assert ev["state"] == "INCOMPLETE" and all(a["go"]["status"] == "INCOMPLETE" for a in ev["arms"].values())


# ---------------------------------------------------------------------------------------------------------------- (b) tuning boundary
def test_b_the_tuner_gets_exactly_the_37_inputs_and_only_rows_before_fold_0s_test_start(tree, monkeypatch):
    dev._tune_world(monkeypatch, poison=False)
    cols = list(m4_inputs_cols := ["x", "late_only"])

    def features(df, s, mechanics=False):                                # like the real builder: inputs plus the age columns
        panel = df[["decision_date", "symbol"]].assign(x=1.0, late_only=1.0, delivery_age_sessions=1.0, fno_oi_age_sessions=2.0)
        return panel, cols
    monkeypatch.setattr(run_m4, "_features", features)
    seen = {}

    def spy(grid, factory, panel, lab, fold, sessions, seed):
        seen.update(cols=list(panel.columns), pmax=pd.to_datetime(panel["decision_date"]).max(),
                    lmax=pd.to_datetime(lab["decision_date"]).max(), test_start=fold.test_start)
        return {}
    monkeypatch.setattr(bl, "choose_hyperparameters", spy)
    run_m4.run_tune(20, force=True)
    assert seen["cols"] == ["decision_date", "symbol", *m4_inputs_cols]
    assert seen["pmax"] < seen["test_start"] and seen["lmax"] < seen["test_start"]
