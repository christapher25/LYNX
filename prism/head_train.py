"""R27-P3 head training pieces (PRISM_PREREG A1.1 steps 4-5): the ridge warm start and the ListNet loss. Pure functions; no labels are read here."""
from __future__ import annotations

import numpy as np
import torch

RIDGE_ALPHA = 10.0          # fixed, no search (A1.1 step 4)
TEMPERATURE = 1.0           # fixed (A1.1 step 5)


def fit_ridge(X: np.ndarray, y: np.ndarray, alpha: float = RIDGE_ALPHA) -> tuple[np.ndarray, float]:
    """Ridge of y on X with an UNPENALISED intercept, features as given (no scaling here: the caller decides, and says so). Returns (coef, intercept).
    NaN anywhere is an error: imputation happens before, never inside."""
    X = np.asarray(X, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    if not (np.isfinite(X).all() and np.isfinite(y).all()):
        raise ValueError("ridge needs finite X and y (impute and drop before, never inside)")
    if X.ndim != 2 or len(X) != len(y) or len(X) == 0:
        raise ValueError("X must be (n, d) with n == len(y) > 0")
    xm, ym = X.mean(axis=0), y.mean()
    Xc, yc = X - xm, y - ym
    d = X.shape[1]
    coef = np.linalg.solve(Xc.T @ Xc + alpha * np.eye(d), Xc.T @ yc)
    return coef, float(ym - xm @ coef)


def listnet_loss(scores: torch.Tensor, gain: torch.Tensor, temperature: float = TEMPERATURE) -> torch.Tensor:
    """Plackett-Luce top-1 cross entropy within ONE decision date's candidate list: -sum softmax(gain/T) * log_softmax(scores/T).
    A NaN in either is an error (a candidate without a gain is not in the list: the caller drops it)."""
    if scores.shape != gain.shape or scores.ndim != 1 or scores.numel() == 0:
        raise ValueError("scores and gain must be 1-D lists of the same non-zero length")
    if not (torch.isfinite(scores).all() and torch.isfinite(gain).all()):
        raise ValueError("ListNet needs finite scores and gains")
    target = torch.softmax(gain / temperature, dim=0)
    return -(target * torch.log_softmax(scores / temperature, dim=0)).sum()
