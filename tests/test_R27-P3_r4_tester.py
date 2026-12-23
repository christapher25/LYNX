"""R27-P3 round 4 (owner D-1), TESTER: saved constants, end-to-end fold separation, missing values on the graph path, CUDA with a warm start."""
import sys
from pathlib import Path

import numpy as np
import pytest

torch = pytest.importorskip("torch")

sys.path.insert(0, str(Path(__file__).parent / "invariants"))
from prism import head_train as T  # noqa: E402
from prism.rgat import HeadModel  # noqa: E402
from test_prism_head_a16 import CAL, TEST_START, _labels  # noqa: E402
from test_prism_head_train import FLAGS, _scaled_lists  # noqa: E402

REL = ("same_sector",)


def _graph_input(model, d):
    seen = []
    hook = model.rgat.register_forward_pre_hook(lambda mod, args: seen.append(args[0].clone()))
    model(d.x, d.edges)
    hook.remove()
    return seen[0]


def test_test_period_features_move_no_constant_from_the_label_table_to_the_model():
    rows = [(d, s, 20, d + 20, float(i)) for d in (10, 11) for i, s in enumerate("ABCD")] + [(150, s, 20, 170, 9.0) for s in "ABCD"]
    lab = _labels(rows)

    def constants(test_value):
        x = {(d, s): np.array([i, i * 2.0 + k, 5.0], np.float32) for k, d in enumerate((CAL[10], CAL[11])) for i, s in enumerate("ABCD")}
        x.update({(CAL[150], s): np.full(3, test_value, np.float32) for s in "ABCD"})
        edges = {d: {"same_sector": [("A", "B")]} for d in (CAL[10], CAL[11], CAL[150])}
        ds = T.training_lists(lab, horizon=20, train_start=CAL[0], val_start=TEST_START, sessions=CAL, x=x, edges=edges, relations=REL, traded={d: set("ABCD") for d, _ in x})
        ws = T.fit_warm_start(ds, np.zeros(3, bool))
        return len(ds), ws.mean, ws.std

    a, b = constants(0.0), constants(1e9)
    assert a[0] == b[0] == 2
    np.testing.assert_array_equal(a[1], b[1])
    np.testing.assert_array_equal(a[2], b[2])


def test_saved_weights_carry_the_constants_and_a_reloaded_model_predicts_the_same(tmp_path):
    ds = _scaled_lists(n_dates=2)
    models = [T.train_model(ds, REL, 0, warm=T.fit_warm_start(ds, FLAGS), epochs=2)]
    path = tmp_path / "w.pt"
    torch.save([m.state_dict() for m in models], path)
    state = torch.load(path, weights_only=True)[0]
    back = HeadModel(ds[0].x.shape[1], REL)
    back.load_state_dict(state)                                                    # strict: x_mean and x_std must be in the file
    new = _scaled_lists(n_dates=1, seed=11)[0]
    assert torch.equal(T.predict([back], new), T.predict(models, new)) and torch.equal(back.x_std, models[0].x_std)


def test_the_missing_flags_reach_the_graph_as_zero_and_one():
    ds = _scaled_lists(n_dates=2)
    m = T.train_model(ds, REL, 0, warm=T.fit_warm_start(ds, FLAGS), epochs=1)
    assert torch.equal(_graph_input(m, ds[0])[:, 3], ds[0].x[:, 3])


def test_a_missing_value_reaches_only_the_nodes_that_hear_it_and_is_never_a_number():
    ds = _scaled_lists(n_dates=2)
    m = T.train_model(ds, REL, 0, warm=T.fit_warm_start(ds, FLAGS), epochs=1)
    d = _scaled_lists(n_dates=1, seed=9)[0]
    d.x[0, 1] = float("nan")
    d.edges = {"same_sector": torch.tensor([[0, 1], [1, 2]])}                       # 0 -> 1 -> 2: two layers carry it two steps
    out = m(d.x, d.edges)                                                          # P3b: predict() refuses a NaN (LEAD)
    assert torch.isnan(out).nonzero().flatten().tolist() == [0, 1, 2]


def test_predict_refuses_that_same_input():
    ds = _scaled_lists(n_dates=2)
    m = T.train_model(ds, REL, 0, warm=T.fit_warm_start(ds, FLAGS), epochs=1)
    d = _scaled_lists(n_dates=1, seed=9)[0]
    d.x[0, 1] = float("nan")
    d.edges = {"same_sector": torch.tensor([[0, 1], [1, 2]])}
    with pytest.raises(ValueError, match="non-finite x"):
        T.predict([m], d)


def test_a_missing_value_in_an_unlabelled_node_never_ends_in_nan_weights():
    d = _scaled_lists(n_dates=1)[0]
    mask = torch.ones(d.x.shape[0], dtype=torch.bool)
    mask[0] = False
    d.x[0, 1] = float("nan")
    one = T.DateList(d.x, d.gain, {"same_sector": torch.zeros((2, 0), dtype=torch.long)}, mask)
    try:
        m = T.train_model([one], REL, 0, epochs=1)
    except ValueError:
        return                                                                     # a loud refusal would do
    assert all(torch.isfinite(p).all() for p in m.parameters())


@pytest.mark.skipif(not torch.cuda.is_available(), reason="no CUDA device")
def test_cuda_warm_start_reads_the_same_standardised_x_on_the_device(monkeypatch):
    monkeypatch.setenv(T.CUBLAS_VAR, T.CUBLAS_VALUE)
    cpu = _scaled_lists(n_dates=2)
    ws = T.fit_warm_start(cpu, FLAGS)
    dev = [T.DateList(d.x.cuda(), d.gain.cuda(), {k: v.cuda() for k, v in d.edges.items()}) for d in cpu]
    assert np.array_equal(T.fit_warm_start(dev, FLAGS).mean, ws.mean)
    m = T.train_model(dev, REL, 0, warm=ws, epochs=2)
    assert m.x_mean.is_cuda and torch.equal(m.x_std.cpu(), torch.tensor(ws.std, dtype=torch.float32))
    want = (cpu[0].x - torch.tensor(ws.mean, dtype=torch.float32)) / torch.tensor(ws.std, dtype=torch.float32)
    torch.testing.assert_close(_graph_input(m.eval(), dev[0]).cpu(), want)
    assert torch.equal(T.predict([m], cpu[0]), T.predict([m], cpu[0])) and torch.isfinite(T.predict([m], cpu[0])).all()
