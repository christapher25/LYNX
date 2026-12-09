"""R25-4: vanta.gate.kish_ess is exact for equal weights (max-scale, then fsum) and independent of order; scripts/check_ess_change.py reports near-floor
calls of stored logs. The change merges only on the owner's OK (OWNER.md item T)."""
import importlib.util
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from vanta import gate as G

ROOT = Path(__file__).resolve().parents[1]


def old_kish(w):
    w = np.asarray(w, float)
    return float(w.sum() ** 2 / (w ** 2).sum()) if len(w) and (w ** 2).sum() > 0 else 0.0


def test_the_old_formula_on_200_equal_weights_of_0_676982_is_below_200_which_pins_the_bug():
    assert old_kish(np.full(200, 0.676982)) < 200


@pytest.mark.parametrize("n", list(range(1, 1001)))
def test_n_equal_weights_give_exactly_n(n):
    assert G.kish_ess(np.full(n, 0.676982)) == float(n)


def test_200_equal_weights_of_any_value_give_exactly_200_and_the_fallback_follows_the_strict_floor():
    rng = np.random.default_rng(0)
    for v in rng.uniform(1e-6, 5.0, 10_000):
        assert G.kish_ess(np.full(200, v)) == 200.0
    ess = G.kish_ess(np.full(200, 0.676982))
    assert not (ess < 200) and (ess < 201)


def test_scale_invariance_exact_for_powers_of_two_and_within_one_ulp_otherwise():
    rng = np.random.default_rng(1)
    w = rng.uniform(0.01, 1.0, 300)
    base = G.kish_ess(w)
    for c in (2.0 ** -20, 0.5, 2.0, 2.0 ** 30):
        assert G.kish_ess(c * w) == base
    for c in (0.3, 7.7, 1234.5):
        assert abs(G.kish_ess(c * w) - base) <= 2 * np.spacing(base)


def test_permutations_give_bit_identical_results():
    rng = np.random.default_rng(2)
    w = np.exp(rng.normal(0, 3, 500))
    base = G.kish_ess(w)
    for s in range(20):
        assert G.kish_ess(rng.permutation(w)) == base


def test_the_old_edge_cases_are_unchanged():
    assert G.kish_ess([]) == 0.0 and G.kish_ess(np.zeros(5)) == 0.0
    assert G.kish_ess([2.0]) == 1.0
    for bad in ([1.0, float("nan")], [1.0, float("inf")], [float("nan")]):                 # non-finite weights behave exactly as before
        got, want = G.kish_ess(bad), main_kish(bad)                         # R25-4 round 3: main's actual function (d69ff5e), guard included
        assert (math.isnan(got) and math.isnan(want)) or got == want, bad


def test_ordinary_weights_agree_with_the_old_formula_to_rounding():
    rng = np.random.default_rng(3)
    for _ in range(50):
        w = np.exp(rng.normal(0, 1, rng.integers(2, 400)))
        assert abs(G.kish_ess(w) - old_kish(w)) <= 1e-12 * old_kish(w)


# ---------------------------------------------------------------------------------------------------------------- the read-only check script
def _load():
    spec = importlib.util.spec_from_file_location("r25_4_check", ROOT / "scripts" / "check_ess_change.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["r25_4_check"] = mod
    spec.loader.exec_module(mod)
    return mod


def _log(path, rows):
    pd.DataFrame(rows, columns=["decision_date", "effective_n", "n_calibration", "age_only_fallback", "abstained"]).to_parquet(path)


def test_the_script_reports_near_floor_and_exact_floor_calls_and_flags_that_would_differ(tmp_path):
    C = _load()
    d = pd.Timestamp("2025-01-03")
    f = tmp_path / "log_h20_a.parquet"
    _log(f, [(d, 150.0, 150, True, False), (d, 199.99999999999991, 200, True, False), (d, 200.0, 200, False, False), (d, 450.0, 450, False, False)])
    rep = C.check_logs([f], floor=200)
    assert rep["files"] == 1 and rep["calls"] == 4 and rep["n_at_floor"] == 2 and rep["near_floor"] == 2
    assert rep["differences"] == 1                                         # the 199.999... row with n = 200: the new ESS is exactly 200, so no fallback


def test_the_script_writes_only_its_report_under_the_log_dir_and_touches_no_input(tmp_path):
    C = _load()
    f = tmp_path / "in" / "log.parquet"
    f.parent.mkdir()
    _log(f, [(pd.Timestamp("2025-01-03"), 300.0, 300, False, False)])
    before = f.read_bytes()
    out = C.run([str(f)], log_dir=tmp_path / "logs", floor=200)
    assert f.read_bytes() == before and out.parent == tmp_path / "logs" and out.read_text(encoding="utf-8")
    assert [p.name for p in (tmp_path / "in").iterdir()] == ["log.parquet"]


def test_the_script_reports_a_missing_file_instead_of_inventing_one(tmp_path):
    C = _load()
    rep = C.check_logs([tmp_path / "nope.parquet"], floor=200)
    assert rep["files"] == 0 and rep["missing"] == 1


def main_kish(w):
    """vanta/gate.py kish_ess exactly as on main d69ff5e (copied verbatim; the guard is part of today's behaviour:
    a NaN weight gives 0.0 because NaN > 0 is False, and [1, inf] gives NaN)."""
    w = np.asarray(w, float)
    with np.errstate(all="ignore"):
        return float(w.sum() ** 2 / (w ** 2).sum()) if len(w) and (w ** 2).sum() > 0 else 0.0


def _same(a, b):
    return (math.isnan(a) and math.isnan(b)) or (a == b and math.copysign(1, a) == math.copysign(1, b))


def test_a_nan_weight_gives_0_as_on_main_so_the_fallback_decision_is_unchanged():
    assert G.kish_ess([1.0, float("nan")]) == 0.0 and G.kish_ess([float("nan")]) == 0.0
    assert G.kish_ess([1.0, float("nan")]) < 200                          # ess < floor stays True


@pytest.mark.parametrize("bad", [[1.0, float("inf")], [float("inf"), float("inf")], [float("-inf"), 1.0]], ids=lambda b: "-".join(map(str, b)))
def test_inf_weights_give_nan_as_on_main(bad):
    assert math.isnan(G.kish_ess(bad)) and math.isnan(main_kish(bad))


@pytest.mark.parametrize("bad", [[1.0, float("nan")], [float("nan")], [1.0, float("inf")], [float("inf")], [1.0, float("-inf")],
                                 [float("inf"), float("inf")], [float("nan"), float("inf")], [2.0, 3.0, float("nan"), 1.0],
                                 [float("-inf"), 1.0, 2.0]], ids=lambda b: "-".join(map(str, b)))
def test_every_non_finite_input_matches_main_bit_for_bit(bad):
    assert _same(G.kish_ess(bad), main_kish(bad)), bad

def test_all_zero_and_empty_still_give_zero_through_the_finite_path():
    assert G.kish_ess(np.zeros(4)) == 0.0 and G.kish_ess([]) == 0.0


def test_the_unequal_weight_row_at_the_floor_is_not_counted_as_a_boundary_case(tmp_path):
    C = _load()
    d = pd.Timestamp("2025-01-03")
    f = tmp_path / "log_h20_u.parquet"
    _log(f, [(d, 120.0, 200, True, False), (d, 199.5, 200, True, False), (d, 199.99999999999991, 200, True, False)])
    rep = C.check_logs([f], floor=200)
    assert rep["n_at_floor"] == 1 and rep["differences"] == 1, rep           # only the equal-weight row is at the boundary
