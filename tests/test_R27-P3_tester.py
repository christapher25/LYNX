"""R27-P3 TESTER: edge cases of the head's features, warm start, R-GAT, loss, manifest and CLI. Synthetic only, CPU, nothing under data/."""
from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

torch = pytest.importorskip("torch")
from prism import corpus, head_features as H, head_train as T, lineage, rgat as G, windows   # noqa: E402

SESS = [d.date() for d in pd.bdate_range("2018-01-01", "2022-12-31")]


def _series(n=400, start="2019-01-01", gap_at=None, gap_days=0, name="S0"):
    d = (np.datetime64(start) + np.arange(n)).astype("datetime64[D]")
    if gap_at is not None:
        d = d.copy()
        d[gap_at:] += gap_days
    c = 100 * np.exp(np.cumsum(np.random.default_rng(0).normal(0, 0.01, n)))
    return corpus.build_series(d, c * 0.999, c * 1.01, c * 0.99, c, np.full(n, 1000.0), name=name)


def test_a_window_needs_exactly_250_rows_ending_on_a_row_of_the_series():
    s = _series()
    assert H.window_end_row(s, s.dates[248]) is None and H.window_end_row(s, s.dates[249]) == 249
    assert H.window_end_row(s, s.dates[-1] + np.timedelta64(1, "D")) is None          # delisted: the decision date is after the last row
    assert H.window_end_row(s, s.dates[0] - np.timedelta64(1, "D")) is None


def test_a_holiday_between_rows_has_no_window_and_no_neighbouring_day_is_used():
    s = _series(n=300)
    keep = np.arange(len(s.dates)) != 270
    cut = corpus.Series(s.name, s.values[keep], s.dates[keep])
    assert H.window_end_row(cut, s.dates[270]) is None


def test_a_long_gap_inside_the_window_drops_the_candidate_but_one_before_it_does_not():
    s = _series(n=400, gap_at=100, gap_days=windows.GAP_DAYS + 5)
    assert H.window_end_row(s, s.dates[300]) is None and H.window_end_row(s, s.dates[-1]) == len(s.dates) - 1


def test_a_nan_price_inside_the_window_drops_the_candidate():
    s = _series(n=300)
    v = s.values.copy()
    v[100, 2] = np.nan
    bad = corpus.Series(s.name, v, s.dates)
    assert H.window_end_row(bad, s.dates[280]) is None


def test_encode_z_with_no_usable_pair_returns_all_nan_and_never_calls_the_encoder():
    class Boom:
        def eval(self):
            return self

        def encode(self, *a):
            raise AssertionError("called")
    z, ok = H.encode_z(Boom(), {}, [("MISSING", pd.Timestamp("2020-01-01"))])
    assert not ok.any() and np.isnan(z).all()


def test_flag_mask_marks_exactly_the_flag_columns_build_x_emits():
    imp = H.fit_imputer(pd.DataFrame({"a": [1.0, 3.0], "b": [10.0, 20.0]}), ["a", "b"])
    z = np.full((1, 256), 0.5, np.float32)
    x, _ = H.build_x(z, np.array([True]), pd.DataFrame({"a": [np.nan], "b": [7.0]}), imp)
    assert x[0, H.flag_mask(imp)].tolist() == [1.0, 0.0] and x[0, 256:].tolist() == [2.0, 1.0, 7.0, 0.0]


@pytest.mark.parametrize("atr", [0.0, -1.0, np.nan, np.inf])
def test_gain_is_nan_for_an_unusable_atr_and_winsor_keeps_it_nan(atr):
    g = H.gain([0.1], [atr], 20)
    assert np.isnan(g).all() and np.isnan(H.Winsor(-1, 1).apply(g)).all()


def test_warm_start_on_one_row_and_on_a_constant_column_stays_finite():
    one = [T.DateList(torch.tensor([[1.0, 2.0]]), torch.tensor([0.5]), {})]
    w = T.fit_warm_start(one, np.array([False, False]))
    assert np.isfinite(w.coef).all() and w.std.tolist() == [1.0, 1.0] and w.intercept == pytest.approx(0.5)


def _edges(pairs):
    return {"same_sector": torch.tensor(pairs, dtype=torch.long).T if pairs else torch.zeros(2, 0, dtype=torch.long)}


def test_a_node_with_no_path_to_a_changed_node_keeps_its_score_and_order_of_candidates_does_not_matter():
    torch.manual_seed(0)
    m = G.HeadModel(4, ("same_sector",)).eval()
    with torch.no_grad():
        m.graph_out.weight.normal_()
        x = torch.randn(5, 4)
        e = _edges([[0, 1], [1, 2]])
        base = m(x, e)
        x2 = x.clone()
        x2[0] += 5
        moved = m(x2, e)
        assert torch.equal(base[3:], moved[3:]) and not torch.isclose(base[1], moved[1])         # 0 -> 1 carries the message
        perm = torch.tensor([4, 2, 0, 3, 1])
        inv = torch.argsort(perm)
        e2 = {"same_sector": inv[e["same_sector"]]}
        torch.testing.assert_close(m(x[perm], e2), base[perm])


@pytest.mark.parametrize("bad", [[[0, 5]], [[-1, 0]]])
def test_an_edge_outside_the_candidate_list_is_refused(bad):
    m = G.HeadModel(4, ("same_sector",)).eval()
    with pytest.raises(ValueError, match="node indices"):
        m(torch.zeros(5, 4), _edges(bad))


def test_one_candidate_with_no_edges_scores_and_has_zero_listnet_gradient():
    m = G.HeadModel(4, ("same_sector",))
    s = m(torch.ones(1, 4), _edges([]))
    assert s.shape == (1,) and torch.isfinite(s).all()
    T.listnet_loss(s, torch.tensor([3.0])).backward()
    assert float(m.linear.weight.grad.abs().sum()) == pytest.approx(0.0, abs=1e-6)


def test_training_refuses_no_dates_and_a_date_without_a_gain():
    with pytest.raises(ValueError, match="no training dates"):
        T.train_model([], ("same_sector",), 0)
    with pytest.raises(ValueError, match="no gain"):
        T.train_model([T.DateList(torch.zeros(3, 4), None, _edges([]))], ("same_sector",), 0, epochs=1)


def test_the_head_manifest_chains_to_the_encoder_and_a_changed_weight_file_breaks_it(tmp_path):
    enc = tmp_path / "enc.pt"
    enc.write_bytes(b"enc")
    cut = SESS[SESS.index(date(2021, 1, 1)) - 60]
    kw = dict(fold="f", cutoff=cut, eligible_count=1, max_window_end=date(2020, 6, 1), code_commit="c", config_hash="h")
    parent = lineage.write_manifest(weights_path=enc, parent_manifest=None, input_files=[enc], seed=0, **kw)
    models = [G.HeadModel(4, ("same_sector",))]
    man = T.write_head_manifest(weights_path=tmp_path / "head.pt", models=models, relations=("same_sector",), run=2, parent_manifest=parent, input_files=[enc], **kw)
    lineage.verify_chain(man, date(2021, 1, 1), SESS)
    with pytest.raises(lineage.LineageError):
        lineage.verify_chain(man, date(2020, 6, 1), SESS)                              # the same head is too late for an earlier fold
    enc.write_bytes(b"changed")
    with pytest.raises(lineage.LineageError):
        lineage.verify_chain(man, date(2021, 1, 1), SESS)


@pytest.mark.parametrize("argv", [[], ["--i-am-lead"], ["--smoke", "--edge-types", "same_sector,same_sector"], ["--smoke", "--edge-types", ""],
                                  ["--smoke", "--edge-types", "co_mention"]])
def test_every_refused_command_exits_2_and_creates_nothing(argv, tmp_path, capsys):
    from scripts import prism_head
    assert prism_head.main(argv + ["--out-root", str(tmp_path / "out")]) == 2
    assert not (tmp_path / "out").exists()


def test_attention_is_shared_among_the_edges_into_a_node_not_the_edges_out_of_it():
    torch.manual_seed(0)
    layer = G.RGATLayer(4, ("same_sector",)).eval()
    alpha, _ = layer.attention(torch.randn(3, 4), torch.tensor([[0, 1], [2, 2]]), "same_sector")      # 0 -> 2 and 1 -> 2
    torch.testing.assert_close(alpha.sum(0), torch.ones(G.HEADS))


# ---- round 1: purge on the real label end date -----------------------------------------------------------------
CAL = SESS[:200]
START = CAL[100]                                                   # embargo 60: the limit is session 40


def _labels(rows, as_timestamp=False):
    conv = pd.Timestamp if as_timestamp else (lambda d: d)
    return pd.DataFrame([(conv(CAL[d]), s, h, pd.NaT if e is None else pd.Timestamp(CAL[e]), g) for d, s, h, e, g in rows],
                        columns=["decision_date", "symbol", "horizon", "label_end_date", "gain"])


def _lists(lab, x=None, rels=("same_sector",)):
    if x is None:
        x = {(d, s): np.full(3, ord(s[0]), np.float32) for d, s in zip(lab["decision_date"], lab["symbol"])}
    edges = {d: {r: [] for r in rels} for d in lab["decision_date"]}
    return T.training_lists(lab, horizon=20, test_start=START, sessions=CAL, x=x, edges=edges, relations=rels)


ROWS = [(10, "A", 20, 30, 1.0), (10, "B", 20, 39, np.inf), (10, "C", 20, 40, 3.0), (10, "D", 20, None, 4.0), (10, "E", 20, 39, 5.0),
        (120, "A", 20, 140, 6.0), (10, "A", 5, 150, 7.0)]


def test_only_matured_finite_rows_are_labelled_and_a_date_after_the_test_start_never_appears():
    d, = _lists(_labels(ROWS))
    assert d.x[:, 0].tolist() == [ord(c) for c in "ABCDE"] and d.mask.tolist() == [True, False, False, False, True]


@pytest.mark.parametrize("as_timestamp", [False, True])
def test_the_row_order_of_the_label_table_does_not_matter_and_both_date_types_work(as_timestamp):
    lab = _labels(ROWS, as_timestamp)
    a, = _lists(lab)
    b, = _lists(lab.iloc[::-1].reset_index(drop=True))
    assert torch.equal(a.x, b.x) and torch.equal(a.mask, b.mask) and torch.equal(a.gain[a.mask], b.gain[b.mask])


def test_two_rows_for_one_symbol_and_date_are_refused():
    with pytest.raises(ValueError, match="duplicate"):
        _lists(_labels([(10, "A", 20, 30, 1.0), (10, "A", 20, 90, 1.0)]))


def test_a_test_start_that_is_not_a_session_is_refused():
    with pytest.raises(ValueError, match="not in the session calendar"):
        T.training_rows(_labels(ROWS), 20, date(2018, 1, 6), CAL)


def test_a_date_with_one_labelled_candidate_still_trains_and_stays_finite():
    d, = _lists(_labels([(10, "A", 20, 30, 1.0), (10, "B", 20, 90, 2.0)]))
    model = T.train_model([d], ("same_sector",), 0, epochs=2)
    assert all(torch.isfinite(v).all() for v in model.state_dict().values())


def test_features_that_match_no_labelled_row_are_refused_not_silently_dropped():          # R27-P3 TESTER r1 F1
    lab = _labels([(10, "A", 20, 30, 1.0)], as_timestamp=True)
    with pytest.raises(ValueError, match="no feature"):
        _lists(lab, x={(CAL[11], "A"): np.zeros(3, np.float32)})


def test_a_matured_label_of_another_horizon_never_admits_the_same_candidate():
    d, = _lists(_labels([(10, "A", 20, 90, 1.0), (10, "A", 5, 15, 2.0), (10, "B", 20, 30, 3.0)]))
    assert d.mask.tolist() == [False, True]


# ---- round 3: one date type, strict determinism ----------------------------------------------------------------
def test_two_clock_times_of_one_day_in_the_feature_keys_are_refused():
    lab = _labels([(10, "A", 20, 30, 1.0)], as_timestamp=True)
    day = pd.Timestamp(CAL[10])
    with pytest.raises(ValueError, match="same date"):
        _lists(lab, x={(day, "A"): np.zeros(3, np.float32), (day + pd.Timedelta(hours=19), "A"): np.ones(3, np.float32)})


def test_a_datetime64_label_column_finds_date_keyed_features():
    lab = _labels([(10, "A", 20, 30, 1.0)])
    lab["decision_date"] = pd.to_datetime(lab["decision_date"])
    x = {(CAL[10], "A"): np.zeros(3, np.float32)}
    edges = {CAL[10]: {"same_sector": []}}
    d, = T.training_lists(lab, horizon=20, test_start=START, sessions=CAL, x=x, edges=edges, relations=("same_sector",))
    assert d.mask.tolist() == [True]


def test_a_failing_prediction_still_restores_the_callers_setting():
    model = G.HeadModel(4, ("same_sector",))
    was, warn_only = torch.are_deterministic_algorithms_enabled(), torch.is_deterministic_algorithms_warn_only_enabled()
    try:
        torch.use_deterministic_algorithms(False)                      # set it: an earlier test may have left it on
        with pytest.raises(ValueError):
            T.predict([model], T.DateList(torch.zeros(3, 4), None, {"other": torch.zeros(2, 0, dtype=torch.long)}))
        assert not torch.are_deterministic_algorithms_enabled()
    finally:
        torch.use_deterministic_algorithms(was, warn_only=warn_only)


def test_a_wrong_workspace_value_on_cuda_exits_2_creates_nothing_and_is_left_alone(monkeypatch, tmp_path):
    import os
    from scripts import prism_head
    monkeypatch.setattr(torch.cuda, "is_available", lambda: True)          # the refusal comes before anything touches CUDA
    monkeypatch.setenv("CUBLAS_WORKSPACE_CONFIG", ":16:8")
    assert prism_head.main(["--smoke", "--device", "cuda", "--out-root", str(tmp_path / "out")]) == 2
    assert not (tmp_path / "out").exists() and os.environ["CUBLAS_WORKSPACE_CONFIG"] == ":16:8"
