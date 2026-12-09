"""R25-2: perturbation tests for the floating-point operations of the decision path (docs/vanta/FP_DETERMINISM.md). Each operation that reaches a
decision is moved by +-4 ulps (random sign per element) and the decisions of all arms are compared with the unperturbed run, on a synthetic world.
LEAD repeats the count on stored real-data inputs with tests/fp_perturb.py. Zero flips here is a measurement, not a proof: see the boundary tests."""
import math
import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from tests import fp_perturb as P
from vanta import forward_log as fl
from vanta import gate as G
from vanta import m1

ROOT = Path(__file__).resolve().parents[1]
WORLD = P.make_world(n_weeks=62, n_symbols=250, seed=11)
DATES = list(pd.DatetimeIndex(sorted(WORLD["decision_date"].unique()))[-3:])


def test_the_unperturbed_run_is_repeatable_so_a_flip_below_is_the_perturbation():
    assert P.count_flips(WORLD, DATES, "none", seeds=range(2)) == {a: 0 for a in ("a", "b", "c", "ungated")}


@pytest.mark.parametrize("op", ["exp", "ess", "pvalue"])
def test_four_ulp_perturbation_of_each_gate_operation_flips_no_decision_on_the_synthetic_world(op):
    flips = P.count_flips(WORLD, DATES, op, seeds=range(3))
    assert sum(flips.values()) == 0, flips


@pytest.mark.parametrize("op", ["b1", "pi"])
def test_four_ulp_perturbation_of_the_model_mean_and_the_regime_posterior_flips_no_decision(op):
    flips = P.count_input_flips(WORLD, DATES, op, seeds=range(3))
    assert sum(flips.values()) == 0, flips


def test_the_perturbation_really_changes_the_numbers_it_claims_to():
    rng = np.random.default_rng(0)
    x = np.array([0.1, 1.0, 12345.678])
    y = P.nudge(x, rng, 4)
    assert (y != x).all() and np.all(np.abs(y - x) <= 4 * np.spacing(np.abs(x)) + 0.0)
    with P.perturbed("exp", 1):
        assert not np.array_equal(G.regime_age_weights([1.0, 2.0], [[0.2, 0.3, 0.5]] * 2, [0.2, 0.3, 0.5], 26.0), np.exp(-np.array([1.0, 2.0]) / 26.0) * 1.0)
    assert G.regime_age_weights([1.0], [[0.2, 0.3, 0.5]], [0.2, 0.3, 0.5], 26.0)[0] == np.exp(-1 / 26.0)       # restored after the context


# ---------------------------------------------------------------------------------------------------------------- boundaries
def test_boundary_the_ess_floor_comparison_is_strict_so_an_ess_exactly_at_the_floor_can_flip_the_fallback():
    """Documents WHERE a flip is possible: only when the Kish ESS sits within a few ulps of the floor. With a floor of 200 and an ESS that is a sum
    of exponentials, the chance is of the order 1e-13 per decision. Removing it would need a rounding rule, which changes the pre-registered rule
    (NEEDS OWNER); nothing is changed because nothing flips on the measured data."""
    ess = float(P.m2.run_m2_arms(WORLD, DATES[:1])["a"]["effective_n"].iloc[0])
    at = P._decisions(WORLD, DATES[:1], ess_floor=ess)["a"]["age_only_fallback"].iloc[0]
    above = P._decisions(WORLD, DATES[:1], ess_floor=math.nextafter(ess, math.inf))["a"]["age_only_fallback"].iloc[0]
    assert bool(at) is False and bool(above) is True


def test_the_harness_does_see_a_flip_when_a_decision_sits_on_a_boundary():
    """Sensitivity of the measurement itself: with the floor set to the ESS exactly, a 4-ulp move of the ESS flips the fallback in some seeds."""
    ess = float(P.m2.run_m2_arms(WORLD, DATES[:1])["a"]["effective_n"].iloc[0])
    flips = P.count_flips(WORLD, DATES[:1], "ess", seeds=range(6), ess_floor=ess)
    assert flips["a"] > 0, flips


def test_boundary_a_p_value_exactly_on_the_bh_line_is_selected_and_one_ulp_above_it_is_not():
    q = 0.25
    assert G.bh_select(np.array([q]), q).tolist() == [True]
    assert G.bh_select(np.array([math.nextafter(q, 1.0)]), q).tolist() == [False]


# ---------------------------------------------------------------------------------------------------------------- the other operations
@pytest.mark.skipif(not hasattr(m1, "ols_fsum"), reason="ols_fsum arrives with R25-1 (row25/ci-fix); this branch starts from main")
def test_the_v4_reconstruction_fit_is_order_independent_after_r25_1_so_no_perturbation_applies():
    x = [0.1, 0.4, 0.7, 0.2, 0.9]
    y = [0.01, 0.02, -0.01, 0.0, 0.03]
    assert m1.ols_fsum(x, y) == m1.ols_fsum(list(reversed(x)), list(reversed(y)))


def test_newey_west_se_moves_by_rounding_only_and_is_not_on_the_forward_log_decision_path():
    rng = np.random.default_rng(3)
    x = rng.normal(0, 0.03, 120)
    base = m1.newey_west_se(x, 4)
    moved = m1.newey_west_se(np.nextafter(x, np.inf), 4)
    assert abs(moved - base) / base < 1e-12
    src = (ROOT / "vanta" / "forward_log.py").read_text(encoding="utf-8") + (ROOT / "scripts" / "run_forward_log.py").read_text(encoding="utf-8")
    assert "newey_west_se" not in src and "polyfit" not in src


# ---------------------------------------------------------------------------------------------------------------- hashes
PINNED_HASH_SITES = [
    'sha256_bytes(Path(path).read_bytes())',
    'sha256_bytes(json.dumps({k: v for k, v in line.items() if k != "line_hash"}, sort_keys=True).encode("utf-8"))',
    'sha256_bytes(_json_bytes({k: v for k, v in block.items() if k != "block_hash"}))',
    'sha256_bytes(data)',                                  # verification of a file read back; the writer's bytes just serialised (4 sites)
    'sha256_file(',                                        # file bytes (model files, manifest, scores, outcome files)
]


def test_every_hash_in_the_forward_log_is_of_bytes_written_once_never_of_a_recomputation():
    """Audit pin (R25-2 item 4): the hash call sites of vanta/forward_log.py. Each hashes either the serialised bytes of something written once
    (parquet or JSON) or the bytes of a file read back; none hashes a recomputed float. A new kind of site must be reviewed: a hash of a
    recomputation would make a CPU difference look like tampering."""
    lines = [l.strip() for l in (ROOT / "vanta" / "forward_log.py").read_text(encoding="utf-8").splitlines()
             if re.search(r"sha256_(bytes|file)\(", l) and not l.lstrip().startswith("def ")]
    assert len(lines) == 14
    for l in lines:
        assert any(site in l for site in PINNED_HASH_SITES), l
        assert "np." not in l and "float(" not in l and ".mean(" not in l and ".sum(" not in l, l


# ---------------------------------------------------------------------------------------------------------------- the regime filter's EM
def _hmm_features():
    from vanta import regime as R
    rng = np.random.default_rng(0)
    n = 600
    idx = pd.bdate_range("2019-01-01", periods=n)
    st = np.repeat(rng.integers(0, 3, n // 30 + 1), 30)[:n]
    return R, pd.DataFrame({c: rng.normal(st * 0.8, 1.0) for c in R.FEATURES}, index=idx), idx


def test_four_ulps_on_every_em_log_likelihood_change_neither_the_chosen_restart_nor_the_posterior():
    """The fit's strict comparisons are the EM stop (|ll - prev| < tol) and the best restart (argmax of the log-likelihoods). Both read the
    log-likelihood the E step returns; it is moved by 4 ulps in each call here."""
    from unittest import mock
    R, f, idx = _hmm_features()
    base = R.fit_hmm(f, idx[-1])
    pb = R.filter_posterior(base, f)
    real = R._e_step
    for seed in range(3):
        rng = np.random.default_rng(seed)

        def moved(pi, A, logb, rng=rng):
            g, x, ll = real(pi, A, logb)
            return g, x, float(P.nudge(ll, rng, 4))
        with mock.patch.object(R, "_e_step", moved):
            m = R.fit_hmm(f, idx[-1])
        assert int(np.argmax(m.restart_logliks)) == int(np.argmax(base.restart_logliks))
        assert np.abs(R.filter_posterior(m, f) - pb).max() < 1e-9, seed
