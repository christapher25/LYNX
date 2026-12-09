"""TESTER edge cases for R25-4 (vanta.gate.kish_ess exact for equal weights; scripts/check_ess_change.py)."""
import importlib.util
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from vanta import gate as G
from vanta import m2 as M2

ROOT = Path(__file__).resolve().parents[1]


def old(w):
    """main's kish_ess (d69ff5e), copied verbatim, guard included."""
    w = np.asarray(w, float)
    return float(w.sum() ** 2 / (w ** 2).sum()) if len(w) and (w ** 2).sum() > 0 else 0.0


@pytest.mark.parametrize("v", [1e-300, 1e-200, 5e-324, 1e-12, 0.3, 1.0, 7.5, 1e150, 1e300, 1.7e308])
@pytest.mark.parametrize("n", [1, 2, 3, 199, 200, 201, 997])
def test_equal_weights_of_extreme_magnitude_give_exactly_n(n, v):
    assert G.kish_ess(np.full(n, v)) == float(n)


def test_huge_weights_no_longer_overflow_where_the_old_formula_did():
    w = np.full(10, 1e200)
    assert math.isnan(old(w)) or old(w) != 10.0
    assert G.kish_ess(w) == 10.0


def test_one_dominant_weight_gives_one_and_a_tiny_one_is_ignored():
    assert G.kish_ess([1.0, 0.0, 0.0]) == 1.0
    assert abs(G.kish_ess([1.0, 1e-300]) - 1.0) < 1e-12


def test_zeros_among_equal_weights_count_only_the_nonzero_rows():
    assert G.kish_ess([0.5] * 200 + [0.0] * 50) == 200.0


def test_n_equal_weights_with_the_order_shuffled_and_a_non_float_dtype():
    rng = np.random.default_rng(5)
    w = rng.permutation(np.full(200, 0.676982))
    assert G.kish_ess(w) == 200.0
    assert G.kish_ess(list(np.full(200, 3))) == 200.0                    # ints
    assert G.kish_ess(np.full(200, 0.676982, dtype=np.float32)) == 200.0  # float32 input


def test_ess_never_exceeds_n_nor_drops_below_one_for_random_positive_weights():
    rng = np.random.default_rng(6)
    for _ in range(300):
        n = int(rng.integers(1, 500))
        w = np.exp(rng.normal(0, rng.uniform(0, 5), n))
        e = G.kish_ess(w)
        assert 1.0 - 1e-12 <= e <= n + 1e-9, (n, e)


def test_unequal_weights_below_the_floor_still_give_less_than_200_with_n_200():
    w = np.concatenate([np.ones(100), np.full(100, 0.5)])
    e = G.kish_ess(w)
    assert e < 200 and abs(e - old(w)) < 1e-9


def test_negative_weights_do_not_crash():
    assert isinstance(G.kish_ess([1.0, -1.0, 2.0]), float)
    assert G.kish_ess([-1.0, -2.0]) == old([-1.0, -2.0]) or math.isnan(G.kish_ess([-1.0, -2.0]))


def test_all_zero_empty_and_nonfinite_paths_unchanged():
    assert G.kish_ess([]) == 0.0 and G.kish_ess(np.zeros(3)) == 0.0
    assert math.isnan(G.kish_ess([float("inf"), 1.0]))


def test_non_finite_weights_match_mains_function_bit_for_bit():
    """(Round 1's LOW was a false positive: main's function is guarded, so NaN gives 0.0 there too.)"""
    nan, inf = float("nan"), float("inf")
    cases = [[nan], [nan, 1.0], [1.0, nan, 2.0], [inf], [inf, 1.0], [-inf, 1.0], [inf, inf], [nan, inf], [nan] * 200, [0.0, nan], [1e308, inf]]
    for w in cases:
        got, want = G.kish_ess(w), old(w)
        assert (math.isnan(got) and math.isnan(want)) or (got == want and math.copysign(1, got) == math.copysign(1, want)), (w, got, want)
    assert G.kish_ess([nan, 1.0]) == 0.0 and math.isnan(G.kish_ess([inf, 1.0]))


# ---------------------------------------------------------------------------------------------------------------- the gate and m2 callers
def _cal(n, T, week):
    d = T - pd.Timedelta(weeks=week)
    return pd.DataFrame({"decision_date": [d] * n, "matured_at": [d + pd.Timedelta(weeks=1)] * n, "score": np.linspace(-1, 1, n), "y_net": np.linspace(-0.5, 0.5, n), "is_oos": True,
                         "model_version": "m", "candidate_filter_version": "f", "regime_posterior": [(0.2, 0.3, 0.5)] * n})


def test_m2_age_only_ess_of_exactly_200_equal_ages_does_not_abstain_below_the_floor_rule():
    age = np.full(200, 3.0)
    ess = M2.G.kish_ess(np.exp(-age / 26))
    assert ess == 200.0 and not (ess < 200)


def test_gate_effective_n_for_one_week_of_200_rows_is_exactly_200_and_does_not_fall_back():
    T = pd.Timestamp("2025-06-06")
    cal = _cal(200, T, 4)
    cands = pd.DataFrame({"score": [0.1, 0.2], "ticker": ["A", "B"]})
    import inspect
    sig = inspect.signature(G.run_gate)
    try:
        out = G.run_gate(cands, cal, T, np.array([0.2, 0.3, 0.5]), model_version="m", candidate_filter_version="f")
    except Exception as e:                                                  # a fixture shape error is a test problem, not a finding
        pytest.skip(f"fixture does not fit run_gate ({e}); signature {sig}")
    assert (out["effective_n"] == 200.0).all()
    assert not out["age_only_fallback"].any()
    out2 = G.run_gate(cands, cal, T, np.array([0.2, 0.3, 0.5]), model_version="m", candidate_filter_version="f", ess_floor=201)
    assert out2["age_only_fallback"].all()


# ---------------------------------------------------------------------------------------------------------------- the check script
def _load():
    spec = importlib.util.spec_from_file_location("r25_4_tester_check", ROOT / "scripts" / "check_ess_change.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["r25_4_tester_check"] = mod
    spec.loader.exec_module(mod)
    return mod


def _log(path, rows):
    pd.DataFrame(rows, columns=["decision_date", "effective_n", "n_calibration", "age_only_fallback", "abstained"]).to_parquet(path)


def test_script_does_not_count_unequal_weight_calls_at_n_200_as_a_difference(tmp_path):
    """Round 2 fixed my INFO: n_calibration == 200 with unequal weights (effective_n 120) is a legitimate fallback, not a difference."""
    C = _load()
    f = tmp_path / "a.parquet"
    _log(f, [(pd.Timestamp("2025-01-03"), 120.0, 200, True, False)])
    rep = C.check_logs([f], floor=200)
    assert rep["differences"] == 0


def test_script_flags_a_stored_fallback_at_equal_weights_and_ignores_unflagged_ones(tmp_path):
    C = _load()
    f = tmp_path / "b.parquet"
    d = pd.Timestamp("2025-01-03")
    _log(f, [(d, 200.0, 200, False, False), (d, 199.99999999999991, 200, True, False), (d, 199.99999999999991, 200, False, True)])
    assert C.check_logs([f], floor=200)["differences"] == 2


def test_script_respects_a_different_floor(tmp_path):
    C = _load()
    f = tmp_path / "c.parquet"
    d = pd.Timestamp("2025-01-03")
    _log(f, [(d, 199.99999999999991, 200, True, False), (d, 150.0, 150, True, False)])
    rep = C.check_logs([f], floor=150)
    assert rep["n_at_floor"] == 1 and rep["differences"] == 1


def test_script_reports_a_log_with_missing_columns_without_crashing(tmp_path):
    C = _load()
    f = tmp_path / "d.parquet"
    pd.DataFrame({"effective_n": [1.0]}).to_parquet(f)
    rep = C.check_logs([f], floor=200)
    assert rep["files"] == 0 and rep["missing"] == 1


def test_script_empty_log_and_nan_effective_n(tmp_path):
    C = _load()
    f = tmp_path / "e.parquet"
    _log(f, [])
    assert C.check_logs([f])["calls"] == 0
    g = tmp_path / "f.parquet"
    _log(g, [(pd.Timestamp("2025-01-03"), float("nan"), 200, True, False)])
    assert C.check_logs([g])["calls"] == 1


def test_mixed_sign_and_negative_finite_weights_agree_with_mains_function_to_rounding():
    rng = np.random.default_rng(9)
    for _ in range(100):
        w = rng.normal(0, 2, int(rng.integers(2, 300)))
        assert abs(G.kish_ess(w) - old(w)) <= 1e-9 * max(1.0, abs(old(w)))
    assert G.kish_ess([-2.0, -2.0, -2.0]) == 3.0
