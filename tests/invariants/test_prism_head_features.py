"""R27-P3 slice A: node features. The head's A1.6 constants tests: training-fold-only statistics, no zero-filled z, the window ends at T."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from prism import corpus

try:                                         # CI has no torch: collect, and skip every test by name
    import torch
    from prism import head_features as H
    from prism.model import PrismEncoder
except ImportError:
    torch = H = PrismEncoder = None

pytestmark = pytest.mark.skipif(torch is None, reason="torch is not installed (CI installs requirements/base.txt only)")


def _series(n=400, seed=0, start="2019-01-01"):
    rng = np.random.default_rng(seed)
    d = (np.datetime64(start) + np.arange(n)).astype("datetime64[D]")
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    return corpus.build_series(d, c * 0.999, c * 1.01, c * 0.99, c, rng.integers(1000, 5000, n).astype(float), name=f"S{seed}")


# ---- imputation and winsorisation: training fold only ---------------------------------------------------------
def test_imputation_medians_change_with_a_training_value_and_not_with_a_test_value():
    train = pd.DataFrame({"a": [1.0, 2.0, 3.0, np.nan], "b": [10.0, 20.0, 30.0, 40.0]})
    test = pd.DataFrame({"a": [np.nan, 1000.0], "b": [np.nan, -5.0]})
    imp = H.fit_imputer(train, ["a", "b"])
    out = imp.transform(test)
    assert out["a"].iloc[0] == 2.0 and out["b"].iloc[0] == 25.0
    assert list(out["a_missing"]) == [1.0, 0.0] and list(out["b_missing"]) == [1.0, 0.0]
    t2 = train.copy()
    t2.loc[0, "a"] = 100.0
    assert H.fit_imputer(t2, ["a", "b"]).medians["a"] != imp.medians["a"]                 # a TRAINING value moves it
    assert H.fit_imputer(train, ["a", "b"]).medians == imp.medians                          # a test value cannot: it is not an input to fit


def test_a_column_with_no_training_value_is_an_error_not_a_zero():
    with pytest.raises(ValueError, match="no median"):
        H.fit_imputer(pd.DataFrame({"a": [np.nan, np.nan]}), ["a"])


def test_the_flag_is_one_exactly_where_the_input_was_missing_and_the_filled_value_is_the_median():
    imp = H.fit_imputer(pd.DataFrame({"a": [1.0, 3.0, 5.0]}), ["a"])
    out = imp.transform(pd.DataFrame({"a": [np.nan, 7.0]}))
    assert list(out["a"]) == [3.0, 7.0] and list(out["a_missing"]) == [1.0, 0.0]


def test_winsor_bounds_come_from_the_training_gain_only():
    rng = np.random.default_rng(0)
    train = rng.normal(0, 1, 1000)
    w = H.fit_winsor(train)
    assert w.lo == pytest.approx(np.percentile(train, 2)) and w.hi == pytest.approx(np.percentile(train, 98))
    test = np.array([-50.0, 0.0, 50.0, np.nan])
    got = w.apply(test)
    assert got[0] == w.lo and got[1] == 0.0 and got[2] == w.hi and np.isnan(got[3])
    assert H.fit_winsor(train) == w                                                       # unchanged by anything about the test values
    train2 = train.copy()
    train2[0] = 1e6
    assert H.fit_winsor(train2) != w


def test_gain_is_y_over_atr_times_root_h_and_nan_where_it_cannot_be_computed():
    g = H.gain([0.04, 0.04, np.nan, 0.04], [0.02, 0.0, 0.02, np.nan], 4)
    assert g[0] == pytest.approx(0.04 / (0.02 * 2)) and np.isnan(g[1:]).all()


# ---- z -------------------------------------------------------------------------------------------------------
def test_the_window_ends_on_T_inclusive_and_never_on_T_plus_1():
    s = _series()
    T = pd.Timestamp(s.dates[300])
    assert H.window_end_row(s, T) == 300
    assert H.window_end_row(s, T) != 301
    assert H.window_end_row(s, pd.Timestamp(s.dates[248])) is None and H.window_end_row(s, pd.Timestamp(s.dates[249])) == 249
    assert H.window_end_row(s, pd.Timestamp("2030-01-01")) is None                        # T not a row of the series


def test_a_gap_or_a_nan_price_inside_the_window_means_no_window():
    s = _series()
    d = s.dates.copy()
    d[200:] += np.timedelta64(40, "D")                                                                         # a 40-day jump inside the window ending at row 300
    gapped = corpus.Series(s.name, s.values, d)
    assert H.window_end_row(gapped, pd.Timestamp(d[300])) is None
    v = s.values.copy()
    v[280, 0] = np.nan
    assert H.window_end_row(corpus.Series(s.name, v, s.dates), pd.Timestamp(s.dates[300])) is None


def test_z_is_the_mean_of_the_50_unmasked_tokens_and_a_missing_window_is_nan_never_zero():
    torch.manual_seed(0)
    model = PrismEncoder()
    s = _series()
    pairs = [("S0", pd.Timestamp(s.dates[300])), ("S0", pd.Timestamp(s.dates[100])), ("NOPE", pd.Timestamp(s.dates[300]))]
    z, ok = H.encode_z(model, {"S0": s}, pairs)
    assert z.shape == (3, 256) and list(ok) == [True, False, False]
    assert np.isnan(z[1]).all() and np.isnan(z[2]).all() and np.isfinite(z[0]).all()
    from prism import normalise, windows
    x, _ = normalise.normalise_window(s.values[300 - 249:301].astype(np.float32), None)
    with torch.no_grad():
        want = model.eval().encode(torch.from_numpy(x)[None], None).mean(dim=1)[0].numpy()
    np.testing.assert_allclose(z[0], want, atol=1e-5)


def test_z_ignores_everything_after_T():
    torch.manual_seed(0)
    model = PrismEncoder()
    s = _series(n=450)
    T = pd.Timestamp(s.dates[300])
    v = s.values.copy()
    v[301:] = np.random.default_rng(1).normal(0, 5, v[301:].shape)
    z1, _ = H.encode_z(model, {"S0": s}, [("S0", T)])
    z2, _ = H.encode_z(model, {"S0": corpus.Series(s.name, v, s.dates)}, [("S0", T)])
    np.testing.assert_array_equal(z1, z2)


def test_a_symbol_without_a_window_is_dropped_from_x_not_zero_filled():
    train = pd.DataFrame({"a": [1.0, 2.0, 3.0]})
    imp = H.fit_imputer(train, ["a"])
    z = np.array([[1.0] * 256, [np.nan] * 256, [2.0] * 256], np.float32)
    ok = np.array([True, False, True])
    x, keep = H.build_x(z, ok, pd.DataFrame({"a": [np.nan, 5.0, 7.0]}), imp)
    assert x.shape == (2, 256 + 2) and list(keep) == [True, False, True] and np.isfinite(x).all()
    assert x[0, 256] == 2.0 and x[0, 257] == 1.0 and x[1, 256] == 7.0                    # imputed median, its flag, the real value


def test_the_flag_mask_marks_exactly_the_missing_flag_columns_of_x():
    panel = pd.DataFrame({"a": [1.0, np.nan], "b": [np.nan, 5.0]})
    imp = H.fit_imputer(pd.DataFrame({"a": [2.0, 4.0], "b": [3.0, 3.0]}), ["a", "b"])
    x, _ = H.build_x(np.full((2, 256), 0.5, np.float32), np.array([True, True]), panel, imp)
    mask = H.flag_mask(imp)
    assert mask.shape == (x.shape[1],) and mask.sum() == 2
    np.testing.assert_array_equal(x[:, mask], [[0.0, 1.0], [1.0, 0.0]])
