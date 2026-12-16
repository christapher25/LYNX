"""R27-P3 slice B1: ridge warm start and ListNet loss."""
from __future__ import annotations

import numpy as np
import pytest

try:                                         # CI has no torch: collect, and skip every test by name
    import torch
    from prism import head_train as T
except ImportError:
    torch = T = None

pytestmark = pytest.mark.skipif(torch is None, reason="torch is not installed (CI installs requirements/base.txt only)")


def test_ridge_matches_the_closed_form_with_an_unpenalised_intercept():
    rng = np.random.default_rng(0)
    X = rng.normal(size=(200, 5)) * [1, 2, 3, 4, 5] + 10
    y = X @ [0.5, -1, 0, 2, 1] + 7 + rng.normal(0, 0.1, 200)
    coef, b = T.fit_ridge(X, y)
    Xa = np.hstack([X, np.ones((200, 1))])
    pen = np.diag([10.0] * 5 + [0.0])
    want = np.linalg.solve(Xa.T @ Xa + pen, Xa.T @ y)
    np.testing.assert_allclose(np.r_[coef, b], want, rtol=1e-8)
    assert T.RIDGE_ALPHA == 10.0


def test_ridge_shrinks_with_alpha_and_refuses_nan_and_bad_shapes():
    rng = np.random.default_rng(1)
    X, y = rng.normal(size=(50, 3)), rng.normal(size=50)
    assert np.linalg.norm(T.fit_ridge(X, y, 1e6)[0]) < np.linalg.norm(T.fit_ridge(X, y, 1e-6)[0])
    X2 = X.copy()
    X2[0, 0] = np.nan
    with pytest.raises(ValueError, match="finite"):
        T.fit_ridge(X2, y)
    with pytest.raises(ValueError):
        T.fit_ridge(X, y[:-1])


def test_listnet_equals_the_hand_computed_top1_cross_entropy():
    s, g = torch.tensor([1.0, 2.0, 0.5]), torch.tensor([0.0, 1.0, -1.0])
    p = torch.softmax(g, 0)
    q = torch.softmax(s, 0)
    want = -(p * torch.log(q)).sum()
    assert float(T.listnet_loss(s, g)) == pytest.approx(float(want))


def test_listnet_is_lowest_when_the_scores_order_like_the_gain_and_ignores_a_constant_shift():
    g = torch.tensor([0.0, 1.0, 2.0, 3.0])
    good, bad = g.clone(), torch.flip(g, [0])
    assert float(T.listnet_loss(good, g)) < float(T.listnet_loss(bad, g))
    assert float(T.listnet_loss(good + 100.0, g)) == pytest.approx(float(T.listnet_loss(good, g)))
    s = good.clone().requires_grad_(True)
    T.listnet_loss(s, g).backward()
    assert s.grad is not None and abs(float(s.grad.sum())) < 1e-6          # gradients of a list sum to zero


def test_listnet_refuses_nan_and_mismatched_lists_and_the_temperature_is_one():
    ok = torch.tensor([1.0, 2.0])
    with pytest.raises(ValueError, match="finite"):
        T.listnet_loss(ok, torch.tensor([1.0, float("nan")]))
    with pytest.raises(ValueError):
        T.listnet_loss(ok, torch.tensor([1.0, 2.0, 3.0]))
    assert T.TEMPERATURE == 1.0
