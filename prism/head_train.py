"""R27-P3 head training pieces (PRISM_PREREG A1.1 steps 4-5): the ridge warm start and the ListNet loss. Pure functions; no labels are read here."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import torch

RIDGE_ALPHA = 10.0          # fixed, no search (A1.1 step 4)
TEMPERATURE = 1.0           # fixed (A1.1 step 5)


def fit_ridge(X: np.ndarray, y: np.ndarray, alpha: float = RIDGE_ALPHA) -> tuple[np.ndarray, float]:
    """Ridge of y on X with an UNPENALISED intercept, features as given (fit_warm_start standardises before calling this). Returns (coef, intercept).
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


@dataclass(frozen=True)
class WarmStart:
    """The ridge fitted on standardised features, with the constants that standardised them (A1.7 C2). All from the training fold."""
    coef: np.ndarray
    intercept: float
    mean: np.ndarray
    std: np.ndarray


def fit_warm_start(train_dates: list, flags: np.ndarray) -> WarmStart:
    """Standardisation constants and ridge of the gain on the standardised x, from the TRAINING fold's dates only. `flags` marks the missing-flag
    columns (head_features.flag_mask): they keep mean 0 and std 1. A column that is constant in the training fold is centred and left unscaled."""
    X = np.vstack([d.x.cpu().numpy() for d in train_dates]).astype(np.float64)
    y = np.concatenate([d.gain.cpu().numpy() for d in train_dates]).astype(np.float64)
    flags = np.asarray(flags, bool)
    if flags.shape != (X.shape[1],):
        raise ValueError(f"the flag mask has shape {flags.shape}, x has {X.shape[1]} columns")
    constant = X.min(axis=0) == X.max(axis=0)                      # not std == 0: rounding leaves a tiny std on some constant columns
    mean = np.where(flags, 0.0, X.mean(axis=0))
    std = np.where(flags | constant, 1.0, X.std(axis=0))
    coef, intercept = fit_ridge((X - mean) / std, y)
    return WarmStart(coef, intercept, mean, std)


def listnet_loss(scores: torch.Tensor, gain: torch.Tensor, temperature: float = TEMPERATURE) -> torch.Tensor:
    """Plackett-Luce top-1 cross entropy within ONE decision date's candidate list: -sum softmax(gain/T) * log_softmax(scores/T).
    A NaN in either is an error (a candidate without a gain is not in the list: the caller drops it)."""
    if scores.shape != gain.shape or scores.ndim != 1 or scores.numel() == 0:
        raise ValueError("scores and gain must be 1-D lists of the same non-zero length")
    if not (torch.isfinite(scores).all() and torch.isfinite(gain).all()):
        raise ValueError("ListNet needs finite scores and gains")
    target = torch.softmax(gain / temperature, dim=0)
    return -(target * torch.log_softmax(scores / temperature, dim=0)).sum()


# ---- training loop (A1.1 step 6) --------------------------------------------------------------------------------
import json  # noqa: E402
import random  # noqa: E402
from pathlib import Path  # noqa: E402

from prism import lineage  # noqa: E402
from prism.rgat import HeadModel  # noqa: E402

LR, WEIGHT_DECAY, EPOCHS, CLIP = 1e-3, 1e-4, 30, 1.0
RUNS, MODELS_PER_RUN = 5, 5


@dataclass
class DateList:
    """One date's candidate list: features (n, d), gain (n,) (None at prediction time), edges {type: (2, E)}."""
    x: "torch.Tensor"
    gain: "torch.Tensor | None"
    edges: dict


def train_model(dates: list, relations: tuple, seed: int, warm: WarmStart | None = None, epochs: int = EPOCHS) -> HeadModel:
    """One model: AdamW (lr 1e-3, wd 1e-4), `epochs` passes, dates shuffled by `seed` each epoch, one step per date, clip 1.0, NO early stopping."""
    if not dates:
        raise ValueError("no training dates")
    torch.manual_seed(seed)
    rng = random.Random(seed)
    start = {} if warm is None else {"ridge_coef": warm.coef, "ridge_intercept": warm.intercept, "x_mean": warm.mean, "x_std": warm.std}
    model = HeadModel(dates[0].x.shape[1], tuple(relations), **start)
    opt = torch.optim.AdamW(model.parameters(), lr=LR, weight_decay=WEIGHT_DECAY)
    model.train()
    for _ in range(epochs):
        order = list(range(len(dates)))
        rng.shuffle(order)
        for i in order:
            d = dates[i]
            if d.gain is None:
                raise ValueError("a training date has no gain")
            opt.zero_grad(set_to_none=True)
            loss = listnet_loss(model(d.x, d.edges), d.gain)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), CLIP)
            opt.step()
    model.eval()
    return model


def train_run(dates: list, relations: tuple, run: int, **kw) -> list:
    """One run = MODELS_PER_RUN models with seeds 5r .. 5r+4."""
    return [train_model(dates, relations, MODELS_PER_RUN * run + k, **kw) for k in range(MODELS_PER_RUN)]


@torch.no_grad()
def predict(models: list, d: DateList) -> "torch.Tensor":
    """A run's score for a date: the mean of its models' scores."""
    return torch.stack([m.eval()(d.x, d.edges) for m in models]).mean(0)


def write_head_manifest(*, weights_path, models: list, relations: tuple, run: int, fold, cutoff, parent_manifest, input_files,
                        eligible_count: int, max_window_end, code_commit: str, config_hash: str) -> Path:
    """Save one run's models and write a lineage manifest chained to the fold's encoder manifest (N14); it names the edge types used."""
    weights_path = Path(weights_path)
    torch.save([m.state_dict() for m in models], weights_path)
    out = lineage.write_manifest(weights_path=weights_path, fold=fold, cutoff=cutoff, parent_manifest=parent_manifest, input_files=input_files,
                                 eligible_count=eligible_count, max_window_end=max_window_end, code_commit=code_commit, config_hash=config_hash,
                                 seed=MODELS_PER_RUN * run)
    rec = json.loads(out.read_text(encoding="utf-8"))
    rec.update({"kind": "prism_head", "edge_types": sorted(relations), "run": run, "seeds": [MODELS_PER_RUN * run + k for k in range(MODELS_PER_RUN)]})
    out.write_text(json.dumps(rec, sort_keys=True, indent=2), encoding="utf-8")
    return out


def matured_dates(dates, horizon: int, sessions, test_start, embargo: int = lineage.EMBARGO_SESSIONS) -> list:
    """N14: the dates a head may train on for a fold whose test starts at `test_start`: those whose h-session label has matured STRICTLY before the
    session `embargo` sessions before the test start. `dates` are session dates; a date whose label would mature beyond the calendar is not matured."""
    from bisect import bisect_left
    sessions = list(sessions)
    i = bisect_left(sessions, test_start)
    if i < embargo:
        raise ValueError("calendar too short to place the embargo")
    limit = sessions[i - embargo]
    out = []
    for d in dates:
        j = bisect_left(sessions, d)
        if j >= len(sessions) or sessions[j] != d:
            raise ValueError(f"{d} is not a session")
        if j + horizon < len(sessions) and sessions[j + horizon] < limit:
            out.append(d)
    return out
