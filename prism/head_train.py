"""R27-P3 head training pieces (PRISM_PREREG A1.1 steps 4-5): the ridge warm start and the ListNet loss. Pure functions; no labels are read here."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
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
    X = np.vstack([d.labelled(d.x).cpu().numpy() for d in train_dates]).astype(np.float64)          # masked candidates are not in the ridge fit
    y = np.concatenate([d.labelled(d.gain).cpu().numpy() for d in train_dates]).astype(np.float64)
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
import os  # noqa: E402
import random  # noqa: E402
from contextlib import contextmanager  # noqa: E402
from pathlib import Path  # noqa: E402

from prism import lineage  # noqa: E402
from prism.rgat import HeadModel  # noqa: E402

LR, WEIGHT_DECAY, EPOCHS, CLIP = 1e-3, 1e-4, 30, 1.0
RUNS, MODELS_PER_RUN = 5, 5


@dataclass
class DateList:
    """One date's candidate list: features (n, d), gain (n,) (None at prediction time), edges {type: (2, E)}. `mask` (n,) is True for the labelled
    candidates, the only ones the loss reads; the others stay graph nodes and their gain is NaN. None means every candidate is labelled."""
    x: "torch.Tensor"
    gain: "torch.Tensor | None"
    edges: dict
    mask: "torch.Tensor | None" = None
    day: object = None                   # the decision date, for messages
    names: tuple | None = None           # x's column names, for messages

    def labelled(self, t: "torch.Tensor") -> "torch.Tensor":
        return t if self.mask is None else t[self.mask]


def check_finite(d: DateList) -> None:
    """Every node's x, labelled or not: a NaN in an unlabelled node reaches its neighbours and ends in NaN weights behind a finite loss."""
    bad = (~torch.isfinite(d.x)).nonzero()
    if len(bad):
        node, col = bad[0].tolist()
        feature = d.names[col] if d.names else f"column {col}"
        raise ValueError(f"non-finite x on {d.day}: feature {feature} of node {node} ({len(bad)} value(s)); impute before, never inside")


def check_weights(models: list) -> None:
    for m in models:
        for name, value in m.state_dict().items():
            if not torch.isfinite(value).all():
                raise ValueError(f"the model has a non-finite weight ({name}): it is not saved or used")


CUBLAS_VAR, CUBLAS_VALUE = "CUBLAS_WORKSPACE_CONFIG", ":4096:8"


@contextmanager
def deterministic(device: "torch.device"):
    """Strict deterministic algorithms (an operation without one raises), then the caller's setting back, also after an error. On CUDA the workspace
    variable must already be set, by the entry point, before CUDA starts: without it two runs of one seed give different scores."""
    if device.type == "cuda" and os.environ.get(CUBLAS_VAR) != CUBLAS_VALUE:
        raise ValueError(f"set {CUBLAS_VAR}={CUBLAS_VALUE} before CUDA starts: without it the head is not reproducible on CUDA")
    was, warn_only = torch.are_deterministic_algorithms_enabled(), torch.is_deterministic_algorithms_warn_only_enabled()
    torch.use_deterministic_algorithms(True)
    try:
        yield
    finally:
        torch.use_deterministic_algorithms(was, warn_only=warn_only)


def train_model(dates: list, relations: tuple, seed: int, warm: WarmStart | None = None, epochs: int = EPOCHS) -> HeadModel:
    """One model: AdamW (lr 1e-3, wd 1e-4), `epochs` passes, dates shuffled by `seed` each epoch, one step per date, clip 1.0, NO early stopping."""
    if not dates:
        raise ValueError("no training dates")
    devices = {str(t.device) for d in dates for t in (d.x, d.gain, d.mask) if t is not None}
    if len(devices) > 1:
        raise ValueError(f"the training dates must sit on one device, got {sorted(devices)}")
    for d in dates:
        check_finite(d)
    with deterministic(dates[0].x.device):
        return _fit(dates, relations, seed, warm, epochs)


def _fit(dates: list, relations: tuple, seed: int, warm, epochs: int) -> HeadModel:
    torch.manual_seed(seed)
    rng = random.Random(seed)
    start = {} if warm is None else {"ridge_coef": warm.coef, "ridge_intercept": warm.intercept, "x_mean": warm.mean, "x_std": warm.std}
    model = HeadModel(dates[0].x.shape[1], tuple(relations), **start).to(dates[0].x.device)          # built on the CPU (same start on any device), then moved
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
            loss = listnet_loss(d.labelled(model(d.x, d.edges)), d.labelled(d.gain))      # every node is scored, the labelled ones are ranked
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), CLIP)
            opt.step()
    check_weights([model])
    model.eval()
    return model


def train_run(dates: list, relations: tuple, run: int, **kw) -> list:
    """One run = MODELS_PER_RUN models with seeds 5r .. 5r+4."""
    return [train_model(dates, relations, MODELS_PER_RUN * run + k, **kw) for k in range(MODELS_PER_RUN)]


@torch.no_grad()
def predict(models: list, d: DateList) -> "torch.Tensor":
    """A run's score for a date: the mean of its models' scores. The date is taken to the models' device and the scores come back on the date's."""
    check_finite(d)
    device = next(models[0].parameters()).device
    with deterministic(device):
        return torch.stack([m.eval()(d.x.to(device), d.edges) for m in models]).mean(0).to(d.x.device)


def write_head_manifest(*, weights_path, models: list, relations: tuple, run: int, fold, cutoff, parent_manifest, input_files,
                        eligible_count: int, max_window_end, code_commit: str, config_hash: str, imputer=None, winsor=None,
                        corr_knn_direction: str | None = None) -> Path:
    """Save one run's models and write a lineage manifest chained to the fold's encoder manifest (N14); it names the edge types used. `imputer` and
    `winsor` are the training fold's (head_features): saved beside the weights and hashed in the manifest; load_preprocessing refuses a head without."""
    if (imputer is None) != (winsor is None):
        raise ValueError("the imputer and the winsor bounds are saved together or not at all")
    if "corr_knn" in relations and corr_knn_direction not in CORR_DIRECTIONS:
        raise ValueError(f"a head with corr_knn records its training direction, one of {CORR_DIRECTIONS}; got {corr_knn_direction!r}")
    if "corr_knn" not in relations and corr_knn_direction is not None:
        raise ValueError("a corr_knn direction without corr_knn among the edge types")
    check_weights(models)
    weights_path = Path(weights_path)
    torch.save([m.state_dict() for m in models], weights_path)
    out = lineage.write_manifest(weights_path=weights_path, fold=fold, cutoff=cutoff, parent_manifest=parent_manifest, input_files=input_files,
                                 eligible_count=eligible_count, max_window_end=max_window_end, code_commit=code_commit, config_hash=config_hash,
                                 seed=MODELS_PER_RUN * run)
    rec = json.loads(out.read_text(encoding="utf-8"))
    rec.update({"deterministic_algorithms": True, "cublas_workspace_config": os.environ.get(CUBLAS_VAR)})
    rec.update({"kind": "prism_head", "edge_types": sorted(relations), "run": run, "seeds": [MODELS_PER_RUN * run + k for k in range(MODELS_PER_RUN)]})
    if corr_knn_direction is not None:
        rec["corr_knn_direction"] = corr_knn_direction
    if imputer is not None:
        prep = Path(str(weights_path) + PREP_SUFFIX)
        prep.write_text(json.dumps({"columns": list(imputer.columns), "medians": imputer.medians, "winsor_lo": winsor.lo, "winsor_hi": winsor.hi,
                                    "empty": list(imputer.empty)},
                                   sort_keys=True, indent=2), encoding="utf-8")
        rec.update({"preprocessing_file": prep.name, "preprocessing_sha256": lineage.sha256_file(prep)})
    out.write_text(json.dumps(rec, sort_keys=True, indent=2), encoding="utf-8")
    return out


PREP_SUFFIX = ".prep.json"


def load_preprocessing(manifest_path) -> tuple:
    """(Imputer, Winsor) as saved with a head, for inference. A missing record or a changed file is refused: nothing is refitted."""
    from prism.head_features import Imputer, Winsor
    manifest_path = Path(manifest_path)
    rec = json.loads(manifest_path.read_text(encoding="utf-8"))
    if "preprocessing_file" not in rec:
        raise lineage.LineageError(f"{manifest_path.name} records no imputer and winsor bounds: the head cannot be used for inference")
    prep = manifest_path.parent / rec["preprocessing_file"]
    if not prep.is_file() or lineage.sha256_file(prep) != rec["preprocessing_sha256"]:
        raise lineage.LineageError("the saved imputer and winsor bounds are missing or changed")
    d = json.loads(prep.read_text(encoding="utf-8"))
    return Imputer(tuple(d["columns"]), d["medians"], tuple(d.get("empty", ()))), Winsor(d["winsor_lo"], d["winsor_hi"])


def head_prediction_list(manifest_path, day, x: dict, edges_of_day: dict, *, traded: set, relations: tuple | None = None,
                         corr_knn_direction: str | None = None, names: tuple | None = None) -> tuple:
    """(DateList, symbols, Imputer, Winsor) for scoring with a saved head: the edge types, the corr_knn direction and the preprocessing come from its
    manifest. A caller may state them; a different value is refused."""
    rec = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    saved, direction = tuple(rec["edge_types"]), rec.get("corr_knn_direction")
    if relations is not None and set(relations) != set(saved):
        raise ValueError(f"the head was trained with edge types {sorted(saved)}, asked with {sorted(relations)}")
    if corr_knn_direction is not None and corr_knn_direction != direction:
        raise ValueError(f"the head was trained with corr_knn direction {direction!r}, asked with {corr_knn_direction!r}")
    imputer, winsor = load_preprocessing(manifest_path)
    d, symbols = prediction_list(day, x, edges_of_day, saved, traded=traded, corr_knn_direction=direction, names=names)
    return d, symbols, imputer, winsor


def training_rows(labels, horizon: int, *, train_start, val_start, sessions, embargo: int = lineage.EMBARGO_SESSIONS):
    """N11 / N14: the label rows of one horizon that a head may train on: decisions in [train_start, val_start) whose label_end_date is strictly before
    the session `embargo` sessions before val_start, as B1 (vanta/baselines.py). The purge is vanta.walkforward.purge_training_rows, on the label's
    REAL end date; an empty end date is dropped. Keyword-only, so a test start cannot be passed by position. labels: decision_date, symbol, horizon,
    label_end_date."""
    from vanta.walkforward import purge_training_rows          # here, not at the top: that module loads the regime code, which the head never uses

    day = pd.to_datetime(labels["decision_date"])
    window = labels[(labels["horizon"] == horizon) & (day >= pd.Timestamp(train_start)) & (day < pd.Timestamp(val_start))]
    return purge_training_rows(window, val_start, embargo, sessions)


CORR_DIRECTIONS = ("source_to_target", "target_to_source")


def node_edges(edges_of_day: dict, pos: dict, relations: tuple, corr_knn_direction: str | None, day) -> dict:
    """{type: (2, E)} among the nodes in `pos`, for training and prediction, as stored (prism.rgat.mirrored makes the undirected types pass both
    ways). corr_knn has no default direction (owner item D-10)."""
    if set(edges_of_day) != set(relations):
        raise ValueError(f"edge types on {day} are {sorted(edges_of_day)}, the model's are {sorted(relations)}: a type is never added or faked")
    if "corr_knn" in relations and corr_knn_direction not in CORR_DIRECTIONS:
        raise ValueError(f"corr_knn needs a stated direction, one of {CORR_DIRECTIONS} (owner item D-10); got {corr_knn_direction!r}")
    out = {}
    for r in relations:
        pairs = [(pos[a], pos[b]) for a, b in edges_of_day[r] if a in pos and b in pos]
        if r == "corr_knn" and corr_knn_direction == "target_to_source":
            pairs = [(b, a) for a, b in pairs]
        out[r] = torch.tensor(pairs, dtype=torch.long).reshape(-1, 2).T
    return out


def prediction_list(day, x: dict, edges_of_day: dict, relations: tuple, *, traded: set, corr_knn_direction: str | None = None,
                    names: tuple | None = None) -> tuple:
    """(DateList without gains, its symbols) for one decision date: nodes are the symbols with features on `day` AND a price bar that day, edges only
    among them. Nothing of another date is read."""
    day = _one_date(day)
    x = _by_date(x, lambda k: (_one_date(k[0]), k[1]), "feature")                     # two keys of one day and symbol are refused, as in training
    at = {s: v for (d, s), v in x.items() if d == day and s in traded}
    symbols = sorted(at)
    if not symbols:
        raise ValueError(f"no candidate with features and a price bar on {day}")
    pos = {s: i for i, s in enumerate(symbols)}
    d = DateList(torch.from_numpy(np.stack([at[s] for s in symbols])), None, node_edges(edges_of_day, pos, relations, corr_knn_direction, day), None,
                 day, names)
    check_finite(d)
    return d, symbols


def _one_date(d):
    """Every decision-date key as a datetime.date, so that a date, a datetime and a pd.Timestamp of one day are the same key."""
    return pd.Timestamp(d).date()


def _by_date(mapping: dict, key, what: str) -> dict:
    out = {key(k): v for k, v in mapping.items()}
    if len(out) != len(mapping):
        raise ValueError(f"two {what} keys are the same date: one would silently replace the other")
    return out


def training_lists(labels, *, horizon: int, train_start, val_start, sessions, x: dict, edges: dict, relations: tuple, traded: dict,
                   embargo: int = lineage.EMBARGO_SESSIONS, corr_knn_direction: str | None = None, names: tuple | None = None) -> list:
    """The head's training input, one DateList per decision date. labels has one row per candidate of each date and carries `gain`; x is
    {(decision_date, symbol): features}, edges is {decision_date: {type: [(src symbol, dst symbol), ...]}}. Every candidate with features (a complete
    window) is a node with its edges, as at scoring time (A1.2): a label known only later may not change the graph at T. Only the PURGED rows with a
    finite gain are labelled (mask); the others carry a NaN gain. A date with no labelled candidate disappears. Decision dates of labels, x and edges
    are read as one date type; labelled rows of which NONE finds a feature are an error (the keys do not match), never an empty result."""
    labels = labels.assign(decision_date=pd.Series([_one_date(d) for d in labels["decision_date"]], index=labels.index, dtype=object))
    x = _by_date(x, lambda k: (_one_date(k[0]), k[1]), "feature")
    edges = _by_date(edges, _one_date, "edge")
    traded = _by_date(traded, _one_date, "traded")
    purged = training_rows(labels, horizon, train_start=train_start, val_start=val_start, sessions=sessions, embargo=embargo)
    matured = set(zip(purged["decision_date"], purged["symbol"]))
    usable = [(d, s) for d, s, g in zip(purged["decision_date"], purged["symbol"], purged["gain"]) if np.isfinite(g)]
    if usable and not any(k in x for k in usable):
        raise ValueError(f"{len(usable)} labelled rows find no feature in x: the keys do not match the labels' (decision_date, symbol)")
    out = []
    for day, g in labels[labels["horizon"] == horizon].groupby("decision_date", sort=True):
        bars = traded.get(day)
        g = g[[(day, s) in x and (bars is None or s in bars) for s in g["symbol"]]].sort_values("symbol", kind="stable")
        symbols = list(g["symbol"])
        pos = {s: i for i, s in enumerate(symbols)}
        if len(pos) != len(symbols):
            raise ValueError(f"duplicate rows for one symbol on {day}")
        gain = g["gain"].to_numpy(np.float32)
        mask = np.array([(day, s) in matured for s in symbols], bool) & np.isfinite(gain)
        if not mask.any():
            continue
        if bars is None:
            raise ValueError(f"no traded set for {day}: a node needs a price bar on the day, as at scoring")
        d = DateList(torch.from_numpy(np.stack([x[(day, s)] for s in symbols])), torch.from_numpy(np.where(mask, gain, np.float32("nan"))),
                     node_edges(edges[day], pos, relations, corr_knn_direction, day), torch.from_numpy(mask), day, names)
        check_finite(d)
        out.append(d)
    return out
