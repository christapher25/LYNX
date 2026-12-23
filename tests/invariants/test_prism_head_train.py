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
                                input_files=[enc], eligible_count=1, max_window_end=date(2020, 12, 30), code_commit="c", config_hash="h",
                                corr_knn_direction="source_to_target")    # a synthetic value, not the answer to D-10
    rec = json.loads(hm.read_text())
    assert rec["edge_types"] == ["corr_knn", "same_sector"] and rec["seeds"] == [0, 1, 2, 3, 4] and rec["kind"] == "prism_head"
    assert rec["parent_manifest_sha256"] == lineage.sha256_file(em)
    sessions = [d.date() for d in __import__("pandas").bdate_range("2019-01-01", "2023-12-31")]
    lineage.verify_chain(hm, date(2022, 1, 3), sessions)                                  # the chain verifies end to end
    enc.write_bytes(b"tampered")
    with pytest.raises(lineage.LineageError):
        lineage.verify_chain(hm, date(2022, 1, 3), sessions)


# ---- A1.7 C2: ridge features standardised with TRAINING-fold constants, missing flags left 0/1 --------------------
FLAGS = np.array([False, False, False, True, False])


def _scaled_lists(n_dates=5, n=20, seed=3):
    """Five columns on very different scales; column 3 is a 0/1 missing flag and column 4 is constant."""
    g = np.random.default_rng(seed)
    out = []
    for _ in range(n_dates):
        x = np.column_stack([g.normal(100, 50, n), g.normal(0, 0.01, n), g.normal(-5, 3, n), g.integers(0, 2, n).astype(float), np.full(n, 7.0)])
        y = 0.01 * x[:, 0] + 20 * x[:, 1] + 0.5 * x[:, 3] + g.normal(0, 0.1, n)
        out.append(T.DateList(torch.from_numpy(x.astype(np.float32)), torch.from_numpy(y.astype(np.float32)),
                              {"same_sector": torch.from_numpy(g.integers(0, n, (2, 30)))}))
    return out


def test_the_warm_start_standardises_every_column_but_the_flags_with_training_fold_constants():
    ds = _scaled_lists()
    ws = T.fit_warm_start(ds, FLAGS)
    X = np.vstack([d.x.numpy() for d in ds]).astype(np.float64)
    np.testing.assert_allclose(ws.mean[:3], X[:, :3].mean(0), rtol=1e-6)
    np.testing.assert_allclose(ws.std[:3], X[:, :3].std(0), rtol=1e-6)
    assert ws.mean[3] == 0.0 and ws.std[3] == 1.0                                   # the flag is not standardised
    assert ws.mean[4] == 7.0 and ws.std[4] == 1.0                                   # a constant column is only centred, never divided by zero
    y = np.concatenate([d.gain.numpy() for d in ds])
    coef, b = T.fit_ridge((X - ws.mean) / ws.std, y)                                # the ridge itself is fitted on the standardised features
    np.testing.assert_allclose(ws.coef, coef, rtol=1e-6)
    assert ws.intercept == pytest.approx(b)


def test_step_zero_scores_equal_the_standardised_ridge_scores_on_training_and_unseen_dates():
    ds, unseen = _scaled_lists(), _scaled_lists(n_dates=1, seed=9)[0]
    ws = T.fit_warm_start(ds, FLAGS)
    m = T.train_model(ds, ("same_sector",), 0, warm=ws, epochs=0)
    for d in (ds[0], unseen):
        want = (d.x.numpy().astype(np.float64) - ws.mean) / ws.std @ ws.coef + ws.intercept
        np.testing.assert_allclose(m(d.x, d.edges).detach().numpy(), want, rtol=1e-4, atol=1e-4)


def test_the_constants_come_from_the_training_fold_only_and_are_saved_unchanged_with_the_weights():
    ds, test_date = _scaled_lists(), _scaled_lists(n_dates=1, seed=9)[0]
    ws = T.fit_warm_start(ds, FLAGS)
    m = T.train_model(ds, ("same_sector",), 0, warm=ws, epochs=2)
    test_date.x[0, 0] = 1e6
    m(test_date.x, test_date.edges)                                                  # scoring a test date moves nothing
    again = T.fit_warm_start(ds, FLAGS)
    np.testing.assert_array_equal(again.mean, ws.mean)
    np.testing.assert_array_equal(again.std, ws.std)
    state = m.state_dict()
    torch.testing.assert_close(state["x_mean"], torch.from_numpy(ws.mean).float())   # same constants at inference: they travel in the saved weights
    torch.testing.assert_close(state["x_std"], torch.from_numpy(ws.std).float())
    ds[0].x[0, 0] += 1000.0
    assert T.fit_warm_start(ds, FLAGS).mean[0] != ws.mean[0]                         # and a TRAINING value does move them


# ---- round 4 (owner D-1): the R-GAT reads x standardised with the same training-fold constants ----------------------
def _seen_by_both_paths(model, d):
    seen = {}
    hooks = [model.rgat.register_forward_pre_hook(lambda mod, args: seen.__setitem__("graph", args[0].clone())),
             model.linear.register_forward_pre_hook(lambda mod, args: seen.__setitem__("ridge", args[0].clone()))]
    out = model(d.x, d.edges)
    for h in hooks:
        h.remove()
    return seen, out


def _fitted(ds, epochs=0):
    ws = T.fit_warm_start(ds, FLAGS)
    return ws, T.train_model(ds, ("same_sector",), 0, warm=ws, epochs=epochs)


def test_both_paths_receive_the_same_standardised_values():
    ds = _scaled_lists(n_dates=2)
    ws, m = _fitted(ds)
    seen, _ = _seen_by_both_paths(m, ds[0])
    want = torch.from_numpy(((ds[0].x.numpy().astype(np.float64) - ws.mean) / ws.std).astype(np.float32))
    torch.testing.assert_close(seen["graph"], want, rtol=1e-5, atol=1e-5)
    torch.testing.assert_close(seen["graph"], seen["ridge"], atol=0, rtol=0)


def test_a_feature_scaled_by_1000_gives_the_same_graph_input():
    plain, scaled = _scaled_lists(n_dates=2), _scaled_lists(n_dates=2)
    for d in scaled:
        d.x[:, 0] *= 1000.0
    a, _ = _seen_by_both_paths(_fitted(plain)[1], plain[0])
    b, _ = _seen_by_both_paths(_fitted(scaled)[1], scaled[0])
    torch.testing.assert_close(a["graph"], b["graph"], rtol=1e-4, atol=1e-4)


def test_a_test_date_changes_no_constant_and_a_constant_feature_is_only_centred():
    ds, test_date = _scaled_lists(n_dates=2), _scaled_lists(n_dates=1, seed=9)[0]
    ws, m = _fitted(ds, epochs=2)
    before = (m.x_mean.clone(), m.x_std.clone())
    test_date.x[:, 0] = 1e6
    test_date.x[:, 4] = 9.0                                                        # constant 7 in the training fold
    seen, _ = _seen_by_both_paths(m.eval(), test_date)
    torch.testing.assert_close((m.x_mean, m.x_std), before, atol=0, rtol=0)
    assert ws.std[4] == 1.0 and torch.equal(seen["graph"][:, 4], torch.full((test_date.x.shape[0],), 2.0))


def test_constants_come_from_labelled_training_rows_only():
    ds = _scaled_lists(n_dates=2)
    mask = torch.ones(ds[0].x.shape[0], dtype=torch.bool)
    mask[0] = False
    masked = [T.DateList(d.x.clone(), d.gain.clone(), d.edges, mask) for d in ds]
    for d in masked:
        d.x[0, 0] = 1e6                                                            # an unlabelled node
    np.testing.assert_allclose(T.fit_warm_start(masked, FLAGS).mean[0], np.vstack([d.x[mask].numpy() for d in masked])[:, 0].mean(), rtol=1e-6)


def test_a_missing_value_stays_missing_through_the_standardisation():
    ds = _scaled_lists(n_dates=2)
    _, m = _fitted(ds)
    d = _scaled_lists(n_dates=1, seed=9)[0]
    d.x[3, 1] = float("nan")
    seen, out = _seen_by_both_paths(m, d)
    assert torch.isnan(seen["graph"]).nonzero().tolist() == [[3, 1]] == torch.isnan(seen["ridge"]).nonzero().tolist()
    assert torch.isnan(out[3])                                                     # nothing is filled in on either path


# ---- round 2: the model follows the data's device (LEAD's GPU smoke crashed) --------------------------------------
def test_the_model_is_moved_to_the_datas_device_before_the_optimiser_is_built(monkeypatch):
    ds, _ = _lists(n_dates=2)
    order = []
    orig_to, orig_opt = T.HeadModel.to, torch.optim.AdamW
    monkeypatch.setattr(T.HeadModel, "to", lambda self, *a, **k: (order.append(("to", torch.device(a[0]))), orig_to(self, *a, **k))[1])
    monkeypatch.setattr(torch.optim, "AdamW", lambda *a, **k: (order.append(("optimiser", None)), orig_opt(*a, **k))[1])
    T.train_model(ds, ("same_sector", "corr_knn"), 0, epochs=1)
    assert order == [("to", ds[0].x.device), ("optimiser", None)]


@pytest.mark.parametrize("field", ["x", "gain", "mask"])
def test_dates_on_different_devices_are_refused_with_a_clear_message(field):
    ds, _ = _lists(n_dates=2)
    ds[0].mask = ds[1].mask = torch.ones(10, dtype=torch.bool)
    setattr(ds[1], field, getattr(ds[1], field).to("meta"))
    with pytest.raises(ValueError, match="one device"):
        T.train_model(ds, ("same_sector", "corr_knn"), 0, epochs=1)


@pytest.mark.skipif(torch is None or not torch.cuda.is_available(), reason="no CUDA device")
def test_training_and_prediction_work_with_the_data_on_cuda_and_a_date_on_the_cpu(monkeypatch):
    monkeypatch.setenv(T.CUBLAS_VAR, T.CUBLAS_VALUE)
    ds, _ = _lists(n_dates=2)
    on_gpu = [T.DateList(d.x.cuda(), d.gain.cuda(), {r: e.cuda() for r, e in d.edges.items()}, torch.ones(10, dtype=torch.bool).cuda()) for d in ds]
    m = T.train_model(on_gpu, ("same_sector", "corr_knn"), 0, epochs=1)
    assert {p.device.type for p in m.parameters()} == {"cuda"} and m.x_mean.device.type == "cuda"
    here, there = T.predict([m], ds[0]), T.predict([m], on_gpu[0])
    assert here.device.type == "cpu" and there.device.type == "cuda"
    torch.testing.assert_close(here, there.cpu())


# ---- round 3: the same seed gives the same scores on CUDA (TESTER) -------------------------------------------------
def _flags():
    return torch.are_deterministic_algorithms_enabled(), torch.is_deterministic_algorithms_warn_only_enabled()


@pytest.mark.parametrize("before", [(False, False), (True, True)])
def test_training_and_prediction_are_strictly_deterministic_and_the_callers_setting_comes_back(monkeypatch, before):
    ds, _ = _lists(n_dates=1)
    was = _flags()
    seen = []
    orig = T.listnet_loss
    monkeypatch.setattr(T, "listnet_loss", lambda *a, **k: (seen.append(_flags()), orig(*a, **k))[1])
    try:
        torch.use_deterministic_algorithms(before[0], warn_only=before[1])
        m = T.train_model(ds, ("same_sector", "corr_knn"), 0, epochs=1)
        assert seen == [(True, False)] and _flags() == before
        hook = m.register_forward_pre_hook(lambda *a: seen.append(_flags()))
        T.predict([m], ds[0])
        hook.remove()
        assert seen[-1] == (True, False) and _flags() == before
        monkeypatch.setattr(T, "listnet_loss", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
        with pytest.raises(RuntimeError, match="boom"):
            T.train_model(ds, ("same_sector", "corr_knn"), 0, epochs=1)
        assert _flags() == before                                                  # restored after an error too
    finally:
        torch.use_deterministic_algorithms(was[0], warn_only=was[1])


@pytest.mark.parametrize("value", [None, ":16:8"])
def test_cuda_is_refused_without_the_workspace_setting(monkeypatch, value):
    monkeypatch.delenv(T.CUBLAS_VAR, raising=False) if value is None else monkeypatch.setenv(T.CUBLAS_VAR, value)
    before = _flags()
    with pytest.raises(ValueError, match="CUBLAS_WORKSPACE_CONFIG"):
        with T.deterministic(torch.device("cuda")):
            pass
    assert _flags() == before and T.CUBLAS_VALUE == ":4096:8"
    with T.deterministic(torch.device("cpu")):                                     # the CPU needs no variable
        assert _flags() == (True, False)


@pytest.mark.skipif(torch is None or not torch.cuda.is_available(), reason="no CUDA device")
def test_on_cuda_one_seed_gives_bit_identical_weights_and_scores_and_another_seed_differs():
    import os
    import subprocess
    import sys
    from pathlib import Path
    code = """
import torch
from prism import head_train as T
g = torch.Generator().manual_seed(0)
ds = []
for _ in range(8):
    x = torch.randn(200, 40, generator=g)
    e = {r: torch.randint(0, 200, (2, 800), generator=g) for r in ("same_sector", "corr_knn")}
    ds.append(T.DateList(x.cuda(), torch.randn(200, generator=g).cuda(), {k: v.cuda() for k, v in e.items()}))
a, b, c = (T.train_model(ds, ("same_sector", "corr_knn"), s, epochs=3) for s in (1, 1, 2))
assert all(torch.equal(v, b.state_dict()[k]) for k, v in a.state_dict().items()), "weights differ"
assert torch.equal(T.predict([a], ds[0]), T.predict([b], ds[0])), "scores differ"
assert not torch.equal(T.predict([a], ds[0]), T.predict([c], ds[0])), "seeds do not differ"
print("identical")
"""
    env = dict(os.environ, CUBLAS_WORKSPACE_CONFIG=":4096:8")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=Path(__file__).resolve().parents[2], env=env, timeout=240)
    assert out.stdout.strip() == "identical", out.stderr[-1500:]
