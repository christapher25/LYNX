"""TESTER checks of R25-2 (the floating-point audit). They test the audit's METHOD: whether +-4 ulp perturbation of an output can show a flip
that a real CPU difference could cause. Synthetic data, tiny CatBoost models in tmp dirs; nothing here touches real data.

`min_margins` is also meant for LEAD's real-data run: it reports how far every strict comparison of the gate sits from its threshold, which is
the evidence that makes 'zero flips at 4 ulps' mean something (a margin of 1e-6 cannot be crossed by a 1e-15 perturbation)."""
import math
from unittest import mock

import numpy as np
import pandas as pd
import pytest

from tests import fp_perturb as P
from vanta import gate as G
from vanta import m2

WORLD = P.make_world(n_weeks=62, n_symbols=250, seed=11)
DATES = list(pd.DatetimeIndex(sorted(WORLD["decision_date"].unique()))[-3:])
ULP = 2.0 ** -52


def min_margins(cands, dates, **kw) -> dict:
    """Smallest relative distance of each strict comparison of the gate from its threshold, over every decision of the arms:
    ess_floor: |ESS - floor| / floor; bh_line: |p_(k) - q k / m| / (q k / m) over the sorted p-values; stress: |p2 - 0.5| / 0.5."""
    out = {"ess_floor": math.inf, "bh_line": math.inf, "stress": math.inf}
    real_ess, real_bh = G.kish_ess, G.bh_select
    floor = kw.get("ess_floor", m2.ESS_FLOOR)

    def ess(w):
        e = real_ess(w)
        if np.isfinite(e):
            out["ess_floor"] = min(out["ess_floor"], abs(e - floor) / floor)
        return e

    def bh(pvals, q):
        p = np.sort(np.asarray(pvals, float))
        if len(p):
            line = q * np.arange(1, len(p) + 1) / len(p)
            out["bh_line"] = min(out["bh_line"], float(np.min(np.abs(p - line) / line)))
        return real_bh(pvals, q)

    with mock.patch.object(G, "kish_ess", ess), mock.patch.object(G, "bh_select", bh):
        m2.run_m2_arms(cands, dates, **kw)
    for d in dates:
        pis = np.array([list(x) for x in cands.loc[cands["decision_date"] == d, "regime_posterior"]], float)
        out["stress"] = min(out["stress"], float(np.min(np.abs(pis[:, 2] - m2.STRESS_ABSTAIN_P)) / m2.STRESS_ABSTAIN_P))
    return out


def test_the_margins_of_the_synthetic_world_are_many_orders_above_a_four_ulp_perturbation():
    """Why 'zero flips' is expected and tells little by itself: every strict comparison is far from its threshold. This is the number to compare
    with 4 ulps (about 9e-16 relative); LEAD can call `min_margins` on the real inputs to turn 'no flip seen' into 'no comparison within X'."""
    mm = min_margins(WORLD, DATES)
    assert all(np.isfinite(v) for v in mm.values()), mm
    assert min(mm.values()) > 1e6 * 4 * ULP, mm


def test_min_margins_sees_a_comparison_placed_exactly_on_the_threshold():
    ess = float(m2.run_m2_arms(WORLD, DATES[:1])["a"]["effective_n"].iloc[0])
    mm = min_margins(WORLD, DATES[:1], ess_floor=ess)
    assert mm["ess_floor"] < 1e-15


# ---------------------------------------------------------------------------------------------------------------- does the harness reach every call site
def test_the_exp_perturbation_reaches_both_gate_py_and_m2_py():
    calls = {"gate": 0, "m2": 0}
    real = np.exp
    for name, mod in (("gate", G), ("m2", m2)):
        class Counting(P._NpProxy):
            def exp(self, x, _n=name):
                calls[_n] += 1
                return super().exp(x)
        with mock.patch.object(mod, "np", Counting(np.random.default_rng(0), 4)):
            pass
    class CountG(P._NpProxy):
        def exp(self, x):
            calls["gate"] += 1
            return super().exp(x)

    class CountM(P._NpProxy):
        def exp(self, x):
            calls["m2"] += 1
            return super().exp(x)
    with mock.patch.object(G, "np", CountG(np.random.default_rng(0), 4)), mock.patch.object(m2, "np", CountM(np.random.default_rng(0), 4)):
        m2.run_m2_arms(WORLD, DATES[:1])
    assert calls["gate"] > 0 and calls["m2"] > 0, calls
    assert np.exp is real


def test_the_pvalue_and_ess_perturbations_are_actually_called_in_a_run():
    seen = {"p": 0, "ess": 0}
    real_p, real_e = G.conformal_pvalues, G.kish_ess

    def p(*a, **k):
        seen["p"] += 1
        return real_p(*a, **k)

    def e(w):
        seen["ess"] += 1
        return real_e(w)
    with mock.patch.object(G, "conformal_pvalues", p), mock.patch.object(G, "kish_ess", e):
        m2.run_m2_arms(WORLD, DATES[:1])
    assert seen["p"] > 0 and seen["ess"] > 0, seen


# ---------------------------------------------------------------------------------------------------------------- what the harness cannot model
def test_a_feature_on_a_catboost_border_is_safe_against_float64_ulps_but_not_against_float32_steps():
    """The b1 perturbation moves a finished output by 4 ulps. The other channel is upstream: a FEATURE next to a quantisation border can change a
    split, and then b1 jumps by a whole leaf (a rank, a p-value and the cap cut can all change). Checked on CatBoost 1.2.10: the border is exactly
    0.5, and a float64 nudge of 4 ulps of a feature sitting ON it does not change the prediction at all (CatBoost compares float32 values), while
    one float32 step does, by a leaf of about 5. So the channel exists only for feature differences of float32 size (about 1e-7 relative), far
    above what a CPU difference in a float64 feature computation produces; a float64 value within 4 ulps of a float32 rounding midpoint AND of a
    border is the residual (about 1e-8 per feature value, times the chance of a border there). The audit's harness does not model this channel."""
    cb = pytest.importorskip("catboost")
    rng = np.random.default_rng(0)
    x = rng.choice([0.0, 1.0], size=400)
    X = np.c_[x, rng.normal(size=400)]
    y = 5.0 * x + rng.normal(0, 0.1, 400)
    m = cb.CatBoostRegressor(iterations=30, depth=2, learning_rate=0.3, verbose=0, thread_count=1, random_seed=1, allow_writing_files=False)
    m.fit(X, y)
    on = np.array([[0.5, 0.0]])
    base = m.predict(on)[0]
    f64 = np.array([[v, 0.0] for v in [0.5]] + [[float(np.nextafter(np.float64(0.5), np.inf)), 0.0]])
    for _ in range(3):
        f64 = np.vstack([f64, [[float(np.nextafter(np.float64(f64[-1, 0]), np.inf)), 0.0]]])
    assert np.array_equal(m.predict(f64), np.full(len(f64), base))                  # four float64 ulps up: no change
    f32_up = np.array([[float(np.nextafter(np.float32(0.5), np.float32(np.inf))), 0.0]])
    assert abs(m.predict(f32_up)[0] - base) > 1.0                                   # one float32 step up: a whole leaf


def test_INFO_conformal_pvalues_depend_on_the_order_of_the_calibration_rows_at_the_last_bit():
    """INFO. `cumsum` of loser weights in the (stable) sort order and `w.sum()` are order-dependent sums: the same calibration rows in another
    row order give p-values that differ in the last bit (about 1e-16 here). It is not a CPU effect (the order is fixed by the data), and it only
    matters at an exact BH-line hit, but it is the same class as the R25-1 fit, which was made order-independent with fsum."""
    rng = np.random.default_rng(0)
    n = 3000
    s = np.round(rng.uniform(0, 1, n) * 40) / 40
    y = rng.normal(0, 0.05, n)
    w = np.exp(-rng.integers(0, 52, n) / 26.0) * rng.uniform(0.5, 1, n)
    t = np.round(rng.uniform(0, 1, 50) * 40) / 40
    base = G.conformal_pvalues(s, y, w, t)
    diff = 0
    for k in range(10):
        perm = np.random.default_rng(k).permutation(n)
        got = G.conformal_pvalues(s[perm], y[perm], w[perm], t)
        diff += int((got != base).sum())
        assert np.max(np.abs(got - base)) < 1e-15
    assert diff > 0


def test_a_perturbation_of_tied_percentile_scores_never_changes_the_p_value_of_equal_scores():
    """Equal scores must get equal p-values on any CPU: the p-value is a function of the score only. (A random per-element perturbation would
    break this, which is why the harness perturbs p-values AFTER they are computed and not the scores.)"""
    rng = np.random.default_rng(3)
    s = np.round(rng.uniform(0, 1, 500) * 20) / 20
    y = rng.normal(0, 0.05, 500)
    w = rng.uniform(0.2, 1, 500)
    t = np.array([0.3, 0.3, 0.3, 0.7, 0.7])
    p = G.conformal_pvalues(s, y, w, t)
    assert p[0] == p[1] == p[2] and p[3] == p[4]


def test_nudge_leaves_non_finite_values_and_exact_zero_weights_sane():
    rng = np.random.default_rng(0)
    out = P.nudge(np.array([np.inf, -np.inf, np.nan, 1.0]), rng, 4)
    assert np.isnan(out[2]) and out[3] != 1.0
    assert out[0] > 1e308 and out[1] < -1e308                                       # an infinity may step down to just under the largest float
    z = P.nudge(np.array([0.0]), rng, 4)
    assert abs(z[0]) < 1e-300                                                       # a zero weight moves to a denormal (possibly negative): harmless here


def test_perturbed_exp_installs_one_proxy_in_gate_py_and_one_in_m2_py_and_both_are_used():
    made = []

    class Spy(P._NpProxy):
        def __init__(self, rng, ulps):
            super().__init__(rng, ulps)
            self.calls = 0
            made.append(self)

        def exp(self, x):
            self.calls += 1
            return super().exp(x)
    with mock.patch.object(P, "_NpProxy", Spy), P.perturbed("exp", 0):
        m2.run_m2_arms(WORLD, DATES[:1])
    assert len(made) == 2 and all(p.calls > 0 for p in made), [p.calls for p in made]
    assert G.np is np and m2.np is np                                               # both modules restored
