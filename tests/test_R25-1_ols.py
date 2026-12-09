"""R25-1: M1's v4 gate fit must not depend on the CPU. np.polyfit (LAPACK/OpenBLAS) rounded differently on different CI runners and flipped the
strict `bound > 0` at the threshold row. The fit is now closed-form, centred, with math.fsum (correctly rounded, so order- and CPU-independent).
No test expectation of the existing suite is changed."""
import importlib.util
import sys
from fractions import Fraction
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from vanta import m1

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests" / "invariants" / "vanta"))
_spec = importlib.util.spec_from_file_location("r25_m1_tests", ROOT / "tests" / "invariants" / "vanta" / "test_vanta_m1.py")
M1T = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(M1T)


def exact_ols(x, y):
    n = len(x)
    fx, fy = [Fraction(float(v)) for v in x], [Fraction(float(v)) for v in y]
    xm, ym = sum(fx) / n, sum(fy) / n
    sxx = sum((a - xm) ** 2 for a in fx)
    sxy = sum((a - xm) * (b - ym) for a, b in zip(fx, fy))
    slope = sxy / sxx
    return slope, ym - slope * xm


# ---------------------------------------------------------------------------------------------------------------- exactness
def test_the_fit_equals_exact_ols_bit_for_bit_on_dyadic_data():
    rng = np.random.default_rng(7)
    found = 0
    for _ in range(6000):
        n = int(rng.choice([4, 8, 16]))                                             # a power of two keeps the means exact
        x = rng.integers(-6, 7, n) / 2.0                                            # integers and halves
        y = rng.integers(-9, 10, n) / 2.0
        if np.ptp(x) == 0:
            continue
        slope, icpt = exact_ols(x, y)
        s, i = m1.ols_fsum(x, y)
        assert s == float(slope), (x, y)                                            # one correctly rounded division of exact sums
        d = slope.denominator
        if d & (d - 1) == 0:                                                        # a dyadic slope: the intercept is exact too
            assert i == float(icpt), (x, y)
            found += 1
    assert found >= 30


def test_the_v4_bound_design_gives_slope_one_intercept_zero_and_threshold_bound_exactly_zero():
    x = np.array([0.0, 0.0, 1.0, 1.0])
    y = np.array([-1.0, 1.0, 0.0, 2.0])
    assert m1.ols_fsum(x, y) == (1.0, 0.0)
    T = pd.Timestamp("2024-06-03")
    r = M1T._v4(m1, [2.5, 1.5, 1.0, 0.5], M1T._cal(T), T)
    assert list(r["bound"]) == [1.5, 0.5, 0.0, -0.5] and list(r["published"]) == [True, True, False, False]   # exact, no tolerance
    assert list(r["fitted"]) == [2.5, 1.5, 1.0, 0.5]


def test_a_constant_x_gives_slope_zero_and_the_mean_of_y():
    import math
    y = np.array([0.1, 0.2, 0.3])
    assert m1.ols_fsum(np.array([2.0, 2.0, 2.0]), y) == (0.0, math.fsum(y) / 3)


def test_the_fit_is_close_to_numpys_on_ordinary_data():
    rng = np.random.default_rng(3)
    x, y = rng.normal(size=50), rng.normal(size=50)
    s, i = m1.ols_fsum(x, y)
    ps, pi = np.polyfit(x, y, 1)
    assert abs(s - ps) < 1e-12 and abs(i - pi) < 1e-12


# ---------------------------------------------------------------------------------------------------------------- order independence
def _cal(T, scores, ys):
    d = T - pd.Timedelta(weeks=3)
    rows = [(d, f"S{k}", 5, float(s), M1T.MODEL, "f1", True, [1, 0, 0], "h", float(y), d + pd.Timedelta(days=6), M1T.FILTER)
            for k, (s, y) in enumerate(zip(scores, ys))]
    return pd.DataFrame(rows, columns=["decision_date", "symbol", "horizon", "score", "model_version", "fold_id", "is_oos", "regime_posterior",
                                       "hmm_version", "y_net", "matured_at", "candidate_filter_version"])


def test_200_row_permutations_give_bit_identical_fits_and_bounds():
    rng = np.random.default_rng(11)
    n = 40
    scores = rng.normal(size=n) * 10.0 ** rng.integers(-3, 9, n)                     # magnitudes where a plain sum depends on the order
    ys = rng.normal(size=n) * 10.0 ** rng.integers(-4, 6, n)
    T = pd.Timestamp("2024-06-03")
    cands = [3.0, 1.0, -2.0, 0.5, 100.0]
    base = M1T._v4(m1, cands, _cal(T, scores, ys), T)
    s0, i0 = m1.ols_fsum(scores, ys)
    for k in range(200):
        p = np.random.default_rng(1000 + k).permutation(n)
        r = M1T._v4(m1, cands, _cal(T, scores[p], ys[p]), T)
        assert r["fitted"].tolist() == base["fitted"].tolist() and r["bound"].tolist() == base["bound"].tolist(), k
        assert list(r["published"]) == list(base["published"]), k
        assert m1.ols_fsum(scores[p], ys[p]) == (s0, i0), k


def test_a_plain_sum_would_depend_on_the_row_order_on_this_data():
    """The permutation test has teeth: on the same data a naive sum in row order changes with the order."""
    rng = np.random.default_rng(11)
    n = 40
    scores = rng.normal(size=n) * 10.0 ** rng.integers(-3, 9, n)
    sums = {float(np.sum(scores[np.random.default_rng(1000 + k).permutation(n)] ** 2)) for k in range(200)}
    assert len(sums) > 1


# ---------------------------------------------------------------------------------------------------------------- structural
def test_v4_gate_reconstruction_makes_no_lapack_or_blas_call(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("a LAPACK/BLAS routine was called in the v4 fit")
    for target in ("polyfit", "dot", "matmul", "vdot", "inner", "cov", "corrcoef"):
        monkeypatch.setattr(np, target, boom)
    for name in ("lstsq", "solve", "inv", "pinv", "svd", "qr", "eig", "eigh", "norm"):
        monkeypatch.setattr(np.linalg, name, boom)
    monkeypatch.setitem(sys.modules, "scipy", None)                                   # an import of scipy now raises ImportError
    monkeypatch.setitem(sys.modules, "scipy.linalg", None)
    T = pd.Timestamp("2024-06-03")
    r = M1T._v4(m1, [2.5, 1.5, 1.0, 0.5], M1T._cal(T), T)
    assert list(r["published"]) == [True, True, False, False]


def test_the_module_source_has_no_polyfit_in_the_v4_gate():
    import inspect
    src = inspect.getsource(m1.v4_gate_reconstruction) + inspect.getsource(m1.ols_fsum)
    assert "polyfit" not in src and "linalg" not in src and "scipy" not in src and "fsum" in src


def test_the_toy_uses_no_polyfit_either():
    src = (ROOT / "tests" / "invariants" / "vanta" / "vanta_toys_m1.py").read_text(encoding="utf-8")
    assert "polyfit" not in src and "fsum" in src
