"""R27-P3 slice B1: ridge warm start and ListNet loss."""
from __future__ import annotations

import json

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


# ---- slice C: training loop ------------------------------------------------------------------------------------
def _lists(n_dates=6, n=10, d=8, seed=0, rels=("same_sector", "corr_knn")):
    g = torch.Generator().manual_seed(seed)
    w = torch.randn(d, generator=g)
    out = []
    for _ in range(n_dates):
        x = torch.randn(n, d, generator=g)
        out.append(T.DateList(x, x @ w + 0.1 * torch.randn(n, generator=g), {r: torch.randint(0, n, (2, 15), generator=g) for r in rels}))
    return out, w


def test_training_is_deterministic_per_seed_and_differs_across_seeds():
    ds, _ = _lists()
    a, b, c = (T.train_model(ds, ("same_sector", "corr_knn"), s, epochs=3) for s in (1, 1, 2))
    x = ds[0]
    torch.testing.assert_close(a(x.x, x.edges), b(x.x, x.edges))
    assert not torch.allclose(a(x.x, x.edges), c(x.x, x.edges))


def test_the_loss_falls_and_the_ranking_is_learned_on_a_learnable_target():
    ds, w = _lists(n_dates=12)
    base = T.train_model(ds, ("same_sector", "corr_knn"), 0, epochs=0)
    fit = T.train_model(ds, ("same_sector", "corr_knn"), 0, epochs=30)
    ls = lambda m: float(sum(T.listnet_loss(m(d.x, d.edges), d.gain).detach() for d in ds) / len(ds))
    assert ls(fit) < ls(base) - 0.05


def test_the_frozen_hyperparameters_are_used_and_there_is_no_early_stopping():
    assert (T.LR, T.WEIGHT_DECAY, T.EPOCHS, T.CLIP, T.RUNS, T.MODELS_PER_RUN) == (1e-3, 1e-4, 30, 1.0, 5, 5)
    ds, _ = _lists(n_dates=2)
    calls = []
    orig = torch.optim.AdamW.step
    torch.optim.AdamW.step = lambda self, *a, **k: (calls.append(1), orig(self, *a, **k))[1]
    try:
        T.train_model(ds, ("same_sector", "corr_knn"), 0)
    finally:
        torch.optim.AdamW.step = orig
    assert len(calls) == 30 * 2                                 # every epoch, every date, whatever the loss did


def test_the_gradient_is_clipped_to_one():
    ds, _ = _lists(n_dates=1)
    ds[0].gain = ds[0].gain * 1000.0
    norms = []
    orig = torch.nn.utils.clip_grad_norm_
    torch.nn.utils.clip_grad_norm_ = lambda p, m, *a, **k: (norms.append(m), orig(p, m, *a, **k))[0]
    try:
        T.train_model(ds, ("same_sector", "corr_knn"), 0, epochs=1)
    finally:
        torch.nn.utils.clip_grad_norm_ = orig
    assert norms == [1.0]


def test_dates_are_shuffled_by_seed_not_taken_in_calendar_order():
    ds, _ = _lists(n_dates=8)
    seen = {}
    for seed in (0, 1):
        order = []
        orig = T.listnet_loss
        T.listnet_loss = lambda s, g, *a, _o=order, **k: (_o.append(float(g.sum())), orig(s, g, *a, **k))[1]
        try:
            T.train_model(ds, ("same_sector", "corr_knn"), seed, epochs=1)
        finally:
            T.listnet_loss = orig
        seen[seed] = order
    cal = [float(d.gain.sum()) for d in ds]
    assert sorted(seen[0]) == sorted(cal) and seen[0] != cal and seen[0] != seen[1]


def test_a_run_is_five_models_with_seeds_5r_to_5r_plus_4_and_its_score_is_their_mean():
    ds, _ = _lists(n_dates=2)
    models = T.train_run(ds, ("same_sector", "corr_knn"), 2, epochs=1)
    assert len(models) == 5
    ref = T.train_model(ds, ("same_sector", "corr_knn"), 12, epochs=1)                  # run 2, model 2 has seed 12
    torch.testing.assert_close(models[2](ds[0].x, ds[0].edges), ref(ds[0].x, ds[0].edges))
    s = T.predict(models, ds[0])
    torch.testing.assert_close(s, torch.stack([m(ds[0].x, ds[0].edges) for m in models]).mean(0))


def test_the_head_manifest_chains_to_the_encoder_manifest_and_names_the_edge_types(tmp_path):
    from datetime import date
    from prism import lineage
    enc = tmp_path / "enc.pt"; enc.write_bytes(b"w")
    em = lineage.write_manifest(weights_path=enc, fold=2022, cutoff=date(2021, 1, 1), parent_manifest=None, input_files=[enc], eligible_count=1,
                                max_window_end=date(2020, 12, 30), code_commit="c", config_hash="h", seed=0)
    ds, _ = _lists(n_dates=1)
    rels = ("same_sector", "corr_knn")
    models = T.train_run(ds, rels, 0, epochs=1)
    hm = T.write_head_manifest(weights_path=tmp_path / "head.pt", models=models, relations=rels, run=0, fold=2022, cutoff=date(2021, 1, 1), parent_manifest=em,
                                input_files=[enc], eligible_count=1, max_window_end=date(2020, 12, 30), code_commit="c", config_hash="h")
    rec = json.loads(hm.read_text())
    assert rec["edge_types"] == ["corr_knn", "same_sector"] and rec["seeds"] == [0, 1, 2, 3, 4] and rec["kind"] == "prism_head"
    assert rec["parent_manifest_sha256"] == lineage.sha256_file(em)
    sessions = [d.date() for d in __import__("pandas").bdate_range("2019-01-01", "2023-12-31")]
    lineage.verify_chain(hm, date(2022, 1, 3), sessions)                                  # the chain verifies end to end
    enc.write_bytes(b"tampered")
    with pytest.raises(lineage.LineageError):
        lineage.verify_chain(hm, date(2022, 1, 3), sessions)
