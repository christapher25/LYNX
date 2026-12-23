"""P3b TESTER: training and prediction build the same graph, the window's edges, what a saved head restores, duplicate keys. Synthetic only."""
from datetime import date, datetime

import numpy as np
import pandas as pd
import pytest
import torch

from prism import head_features as F
from prism import head_train as T
from prism.rgat import mirrored
from tests.test_P3b import CAL, LAB, TRAIN_START, VAL_START, labels, manifest_kw, vmodel, xs

RELS = ("same_sector", "corr_knn")


def graph(day):
    return {"same_sector": [("A", "B"), ("B", "A")], "corr_knn": [("C", "D"), ("A", "Z")]}


@pytest.mark.parametrize("direction", T.CORR_DIRECTIONS)
def test_training_and_prediction_build_the_same_list_for_one_day(direction):
    x = xs()
    tr = T.training_lists(LAB, horizon=20, train_start=TRAIN_START, val_start=VAL_START, sessions=CAL, x=x,
                          edges={CAL[30]: graph(0), CAL[31]: graph(0)}, relations=RELS, corr_knn_direction=direction,
                          traded={CAL[30]: set("ABCD"), CAL[31]: set("ABCD")})[0]
    pr, symbols = T.prediction_list(CAL[30], x, graph(0), RELS, traded=set("ABCD"), corr_knn_direction=direction)
    assert symbols == list("ABCD") and torch.equal(pr.x, tr.x) and pr.gain is None
    assert all(torch.equal(pr.edges[r], tr.edges[r]) for r in RELS)
    assert pr.edges["corr_knn"].tolist() == ([[2], [3]] if direction == "source_to_target" else [[3], [2]])


def test_a_symbol_without_a_bar_that_day_is_no_node_and_moves_no_score():
    x = xs()
    with_d, _ = T.prediction_list(CAL[30], x, {"same_sector": [("A", "D"), ("B", "C")]}, ("same_sector",), traded=set("ABC"))
    without, symbols = T.prediction_list(CAL[30], {k: v for k, v in x.items() if k[1] != "D"}, {"same_sector": [("B", "C")]}, ("same_sector",),
                                         traded=set("ABC"))
    m = vmodel()
    assert symbols == list("ABC") and torch.equal(T.predict([m], with_d), T.predict([m], without))


def test_a_date_with_no_traded_candidate_is_refused():
    with pytest.raises(ValueError, match="no candidate"):
        T.prediction_list(CAL[30], xs(), {"same_sector": []}, ("same_sector",), traded=set())


def test_two_feature_keys_of_one_day_and_symbol_are_refused_at_prediction():
    x = xs()
    x[(pd.Timestamp(CAL[30]), "A")] = np.full(3, 99.0, np.float32)
    with pytest.raises(ValueError):
        T.prediction_list(CAL[30], x, {"same_sector": []}, ("same_sector",), traded=set("ABCD"))


def test_the_window_includes_train_start_and_excludes_val_start_and_the_day_before():
    lab = labels([(19, "BEFORE", 20, 25, 1.0), (20, "FIRST", 20, 25, 1.0), (200, "VAL", 20, 25, 1.0)])      # end dates old enough on purpose
    kept = T.training_rows(lab, 20, train_start=TRAIN_START, val_start=VAL_START, sessions=CAL)
    assert kept["symbol"].tolist() == ["FIRST"]
    as_times = lab.assign(decision_date=pd.to_datetime(lab["decision_date"]))
    assert T.training_rows(as_times, 20, train_start=TRAIN_START, val_start=VAL_START, sessions=CAL)["symbol"].tolist() == ["FIRST"]


def test_fitted_preprocessing_comes_back_equal_and_transforms_the_same(tmp_path):
    g = np.random.default_rng(1)
    train = pd.DataFrame(g.normal(size=(50, 3)).astype(np.float32), columns=["rsi", "atr", "obv"])
    train.iloc[::7, 1] = np.nan
    imputer, winsor = F.fit_imputer(train, ["rsi", "atr", "obv"]), F.fit_winsor(g.normal(size=50).astype(np.float32))
    imp, win = T.load_preprocessing(T.write_head_manifest(models=[vmodel()], imputer=imputer, winsor=winsor, **manifest_kw(tmp_path)))
    pd.testing.assert_frame_equal(imp.transform(train), imputer.transform(train))
    assert imp.columns == imputer.columns and win == winsor


def test_mirroring_leaves_the_stored_edges_and_directed_types_alone():
    stored = {"same_sector": torch.tensor([[0, 0], [1, 1]]), "supply": torch.tensor([[0, 0], [1, 1]])}
    seen = mirrored(stored)
    assert seen["same_sector"].tolist() == [[0, 1], [1, 0]] and seen["supply"] is stored["supply"]
    assert stored["same_sector"].tolist() == [[0, 0], [1, 1]]


def test_a_stock_without_a_bar_is_left_out_of_training_exactly_as_at_scoring():
    x, edges = xs(), {"same_sector": [("A", "B"), ("B", "C")]}                        # B has features and a label but no bar on day 30
    tr = T.training_lists(LAB, horizon=20, train_start=TRAIN_START, val_start=VAL_START, sessions=CAL, x=x, edges={CAL[30]: edges, CAL[31]: edges},
                          relations=("same_sector",), traded={pd.Timestamp(CAL[30]): set("ACD"), CAL[31]: set("ABCD")})[0]
    pr, symbols = T.prediction_list(CAL[30], x, edges, ("same_sector",), traded=set("ACD"))
    assert symbols == list("ACD") and torch.equal(tr.x, pr.x) and torch.equal(tr.edges["same_sector"], pr.edges["same_sector"])
    assert tr.mask.tolist() == [True, True, False] and tr.gain[:2].tolist() == [0.0, 2.0]          # the gains stay with their stocks


@pytest.mark.parametrize("direction", T.CORR_DIRECTIONS)
def test_scoring_from_a_saved_head_takes_the_direction_from_the_manifest_and_refuses_the_other(tmp_path, direction):
    imputer = F.fit_imputer(pd.DataFrame({"rsi": [1.0, 2.0]}), ["rsi"])
    man = T.write_head_manifest(models=[vmodel(RELS)], imputer=imputer, winsor=F.Winsor(-1.0, 1.0), corr_knn_direction=direction,
                                **{**manifest_kw(tmp_path), "relations": RELS})
    d, symbols, imp, win = T.head_prediction_list(man, CAL[30], xs(), graph(0), traded=set("ABCD"))
    assert d.edges["corr_knn"].tolist() == ([[2], [3]] if direction == "source_to_target" else [[3], [2]]) and imp == imputer
    other = next(v for v in T.CORR_DIRECTIONS if v != direction)
    for kw in ({"corr_knn_direction": other}, {"relations": ("same_sector",)}):
        with pytest.raises(ValueError, match="trained with"):
            T.head_prediction_list(man, CAL[30], xs(), graph(0), traded=set("ABCD"), **kw)


@pytest.mark.skipif(not torch.cuda.is_available(), reason="needs a CUDA device")
def test_on_cuda_mirrored_training_repeats_bit_for_bit_and_scores_match_the_cpu(monkeypatch):
    monkeypatch.setenv(T.CUBLAS_VAR, T.CUBLAS_VALUE)
    g = torch.Generator().manual_seed(3)
    pairs = torch.randint(0, 40, (2, 120), generator=g)
    edges = {"same_sector": torch.cat([pairs, pairs.flip(0)], 1), "corr_knn": torch.randint(0, 40, (2, 80), generator=g)}
    x, gain = torch.randn(40, 3, generator=g), torch.randn(40, generator=g)
    on = lambda dev: T.DateList(x.to(dev), gain.to(dev), {r: e.to(dev) for r, e in edges.items()})          # noqa: E731
    a, b = (T.train_model([on("cuda")] * 4, RELS, 0, epochs=3) for _ in range(2))
    assert all(torch.equal(v, b.state_dict()[k]) for k, v in a.state_dict().items())
    cuda = T.predict([a], on("cuda"))
    assert cuda.device.type == "cuda" and torch.allclose(cuda.cpu(), T.predict([a.cpu()], on("cpu")), atol=1e-4)
