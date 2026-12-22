"""P3b: non-finite inputs and weights refused, undirected links pass both ways, the training window is [train_start, val_start), the training
fold's medians and winsor bounds are saved with the weights, and nothing after T reaches a score at T. Synthetic data only."""
import json
from datetime import date

import numpy as np
import pandas as pd
import pytest
import torch

from prism import head_features as F
from prism import head_train as T
from prism import lineage
from prism.rgat import HeadModel, mirrored

CAL = [d.date() for d in pd.bdate_range("2018-01-01", periods=400)]
TRAIN_START, VAL_START = CAL[20], CAL[200]
REL = ("same_sector",)


def labels(rows):
    return pd.DataFrame([(CAL[d], s, h, pd.Timestamp(CAL[e]), g) for d, s, h, e, g in rows],
                        columns=["decision_date", "symbol", "horizon", "label_end_date", "gain"])


def lists(lab, x, edges=None, rels=REL, **kw):
    edges = edges or {d: {r: [] for r in rels} for d in {k[0] for k in x}}
    kw.setdefault("traded", {d: {s for e, s in x if e == d} for d, _ in x})
    return T.training_lists(lab, horizon=20, train_start=TRAIN_START, val_start=VAL_START, sessions=CAL, x=x, edges=edges, relations=rels, **kw)


def xs(days=(30, 31), syms="ABCD"):
    g = np.random.default_rng(0)
    return {(CAL[d], s): g.normal(size=3).astype(np.float32) for d in days for s in syms}


LAB = labels([(d, s, 20, d + 20, float(i) if s != "D" else np.nan) for d in (30, 31) for i, s in enumerate("ABCD")])     # D has no label


def vmodel(rels=REL):
    torch.manual_seed(0)
    m = HeadModel(3, rels).eval()
    with torch.no_grad():
        m.graph_out.weight.fill_(1.0)
    return m


# -------------------------------------------------------------------------------------------------------------- non-finite inputs
@pytest.mark.parametrize("bad", [np.nan, np.inf, -np.inf])
def test_a_non_finite_value_in_an_unlabelled_node_is_refused_with_the_date_and_feature(bad):
    x = xs()
    x[(CAL[31], "D")][2] = bad
    with pytest.raises(ValueError, match=f"{CAL[31]}.*atr"):
        lists(LAB, x, names=("z0", "rsi", "atr"))
    with pytest.raises(ValueError, match=f"{CAL[31]}.*column 2"):
        lists(LAB, x)


def test_training_and_prediction_refuse_a_hand_made_list_with_a_non_finite_value():
    d = lists(LAB, xs())[0]
    d.x[3, 1] = float("nan")
    with pytest.raises(ValueError, match="non-finite x"):
        T.train_model([d], REL, 0, epochs=1)
    with pytest.raises(ValueError, match="non-finite x"):
        T.predict([vmodel()], d)


def test_clean_input_is_unchanged_bit_for_bit():
    x = xs()
    d = lists(LAB, x)[0]
    assert torch.equal(d.x, torch.from_numpy(np.stack([x[(CAL[30], s)] for s in "ABCD"]))) and d.day == CAL[30]


# -------------------------------------------------------------------------------------------------------------- non-finite weights
def test_a_model_that_ends_with_a_non_finite_weight_is_refused(monkeypatch):
    def poison(params, clip):
        with torch.no_grad():
            list(params)[0].fill_(float("nan"))
    ds = lists(LAB, xs())[:1]
    monkeypatch.setattr(torch.optim.AdamW, "step", lambda self: self.param_groups[0]["params"][-1].data.fill_(float("nan")))
    with pytest.raises(ValueError, match="non-finite weight"):
        T.train_model(ds, REL, 0, epochs=1)


def manifest_kw(tmp_path):
    enc = tmp_path / "enc.pt"
    enc.write_bytes(b"enc")
    kw = dict(fold="f", cutoff=CAL[300], eligible_count=1, max_window_end=CAL[100], code_commit="c", config_hash="h")
    parent = lineage.write_manifest(weights_path=enc, parent_manifest=None, input_files=[enc], seed=0, **kw)
    return dict(weights_path=tmp_path / "head.pt", relations=REL, run=0, parent_manifest=parent, input_files=[enc], **kw)


def test_non_finite_weights_are_not_saved(tmp_path):
    m = vmodel()
    with torch.no_grad():
        m.linear.weight[0, 0] = float("inf")
    with pytest.raises(ValueError, match="non-finite weight"):
        T.write_head_manifest(models=[m], **manifest_kw(tmp_path))
    assert not (tmp_path / "head.pt").exists()


# -------------------------------------------------------------------------------------------------------------- undirected links
@pytest.mark.parametrize("rel", ["same_sector", "same_promoter_group", "index_comembership"])
def test_a_pair_stored_once_passes_messages_both_ways_and_is_not_counted_twice(rel):
    x = xs()
    def built(pairs):
        return lists(LAB, x, {CAL[30]: {rel: pairs}, CAL[31]: {rel: []}}, rels=(rel,))[0]
    none, once, both = built([]), built([("A", "B")]), built([("A", "B"), ("B", "A")])
    assert torch.equal(mirrored(once.edges)[rel], mirrored(both.edges)[rel]) and mirrored(once.edges)[rel].shape == (2, 2)
    assert torch.equal(T.predict([vmodel((rel,))], once), T.predict([vmodel((rel,))], both))
    m = vmodel((rel,))
    moved = T.predict([m], once) != T.predict([m], none)
    assert moved.tolist() == [True, True, False, False]


def test_corr_knn_needs_a_stated_direction_and_is_never_mirrored():
    x = xs()
    edges = {CAL[30]: {"corr_knn": [("A", "B")]}, CAL[31]: {"corr_knn": []}}
    with pytest.raises(ValueError, match="direction"):
        lists(LAB, x, edges, rels=("corr_knn",))
    with pytest.raises(ValueError, match="direction"):
        lists(LAB, x, edges, rels=("corr_knn",), corr_knn_direction="both")
    a = lists(LAB, x, edges, rels=("corr_knn",), corr_knn_direction="source_to_target")[0]
    b = lists(LAB, x, edges, rels=("corr_knn",), corr_knn_direction="target_to_source")[0]
    assert a.edges["corr_knn"].tolist() == [[0], [1]] and b.edges["corr_knn"].tolist() == [[1], [0]]


# -------------------------------------------------------------------------------------------------------------- the training window
def test_only_rows_of_the_training_window_are_labelled_and_the_purge_is_against_val_start():
    lab = labels([(19, "BEFORE", 20, 30, 1.0), (20, "FIRST", 20, 40, 1.0), (100, "LATE_END", 20, 150, 1.0), (100, "OK", 20, 139, 1.0),
                  (200, "VALIDATION", 20, 210, 1.0)])
    kept = T.training_rows(lab, 20, train_start=TRAIN_START, val_start=VAL_START, sessions=CAL)
    assert sorted(kept["symbol"]) == ["FIRST", "OK"]


def test_test_start_cannot_be_passed():
    with pytest.raises(TypeError):
        T.training_rows(LAB, 20, VAL_START, CAL)
    with pytest.raises(TypeError):
        T.training_lists(LAB, horizon=20, test_start=VAL_START, sessions=CAL, x=xs(), edges={}, relations=REL)


# -------------------------------------------------------------------------------------------------------------- saved preprocessing
def prep(extra=()):
    train = pd.DataFrame({"rsi": [1.0, 2.0, np.nan, 7.0], "atr": [3.0, 4.0, 5.0, 6.0]})
    return F.fit_imputer(train, ("rsi", "atr")), F.fit_winsor(np.array([-1.0, 0.0, 2.0, 5.0, *extra]))


def test_the_medians_and_bounds_are_saved_with_the_weights_and_hashed(tmp_path):
    imputer, winsor = prep()
    man = T.write_head_manifest(models=[vmodel()], imputer=imputer, winsor=winsor, **manifest_kw(tmp_path))
    assert T.load_preprocessing(man) == (imputer, winsor)
    rec = json.loads(man.read_text())
    path = tmp_path / rec["preprocessing_file"]
    assert rec["preprocessing_sha256"] == lineage.sha256_file(path)
    path.write_text(path.read_text().replace("2.0", "9.0"))
    with pytest.raises(lineage.LineageError):
        T.load_preprocessing(man)


def test_a_head_saved_without_them_cannot_be_used_for_inference_and_one_alone_is_refused(tmp_path):
    imputer, winsor = prep()
    with pytest.raises(ValueError, match="together"):
        T.write_head_manifest(models=[vmodel()], imputer=imputer, **manifest_kw(tmp_path))
    man = T.write_head_manifest(models=[vmodel()], **manifest_kw(tmp_path))
    with pytest.raises(lineage.LineageError):
        T.load_preprocessing(man)


# -------------------------------------------------------------------------------------------------------------- nothing after T
class Encoder:
    def eval(self):
        return self

    def encode(self, xb, mask):
        return xb[:, :50, :1].repeat(1, 1, 256) + xb.mean(dim=(1, 2))[:, None, None]


def series(n, seed):
    from prism.corpus import Series
    g = np.random.default_rng(seed)
    values = (100 + g.normal(size=(400, 6)).cumsum(axis=0)).astype(np.float32)[:n]
    return Series(name="S", dates=np.array([np.datetime64(d, "D") for d in CAL[:n]]), values=values)


def test_the_scores_at_t_do_not_change_when_later_prices_edges_and_labels_are_appended():
    day, symbols, val_start = CAL[390], "ABCD", CAL[340]

    def scores(last, later):
        data = {s: series(last, k) for k, s in enumerate(symbols)}
        pairs = [(s, d) for d in (CAL[260], CAL[262], day) for s in symbols]
        z, ok = F.encode_z(Encoder(), data, pairs)
        x = {(d, s): z[k, :3] for k, (s, d) in enumerate(pairs) if ok[k]}
        rows = [(d, s, 20, d + 10, float(k)) for d in (260, 262) for k, s in enumerate(symbols)]
        edges = {d: {"same_sector": [("A", "B"), ("C", "D")]} for d in (CAL[260], CAL[262], day)}
        if later:
            rows += [(345, s, 20, 365, 50.0) for s in symbols] + [(395, s, 20, 399, -50.0) for s in symbols]
            x.update({(CAL[399], s): np.full(3, 1e6, np.float32) for s in symbols})
            edges[CAL[399]] = {"same_sector": [("A", "C")]}
        ds = T.training_lists(labels(rows), horizon=20, train_start=TRAIN_START, val_start=val_start, sessions=CAL, x=x, edges=edges, relations=REL,
                              traded={d: set("ABC") for d, _ in x})
        model = T.train_model(ds, REL, 0, epochs=2)
        d, names = T.prediction_list(day, x, edges[day], REL, traded=set("ABC"))
        assert names == ["A", "B", "C"] and d.edges["same_sector"].tolist() == [[0], [1]]
        return T.predict([model], d)

    assert torch.equal(scores(391, False), scores(400, True))


def test_a_directed_type_is_not_mirrored():
    e = torch.tensor([[0], [1]])
    assert torch.equal(mirrored({"corr_knn": e})["corr_knn"], e)


def test_a_validation_year_row_with_a_wrong_early_end_date_is_still_refused():
    lab = labels([(20, "FIRST", 20, 40, 1.0), (200, "WRONG_END", 20, 100, 1.0)])                  # the purge alone would keep it
    kept = T.training_rows(lab, 20, train_start=TRAIN_START, val_start=VAL_START, sessions=CAL)
    assert list(kept["symbol"]) == ["FIRST"]


# -------------------------------------------------------------------------------------------------------------- round 2
def head(tmp_path, rels, **kw):
    imputer, winsor = prep()
    return T.write_head_manifest(models=[vmodel(rels)], imputer=imputer, winsor=winsor, **{**manifest_kw(tmp_path), "relations": rels, **kw})


def test_the_manifest_keeps_the_corr_knn_direction_and_requires_it_only_with_corr_knn(tmp_path):
    with pytest.raises(ValueError, match="direction"):
        head(tmp_path, ("corr_knn",))
    with pytest.raises(ValueError, match="direction"):
        head(tmp_path, ("corr_knn",), corr_knn_direction="both")
    with pytest.raises(ValueError, match="direction"):
        head(tmp_path, ("same_sector",), corr_knn_direction="source_to_target")
    assert not (tmp_path / "head.pt").exists()
    assert json.loads(head(tmp_path, ("corr_knn",), corr_knn_direction="target_to_source").read_text())["corr_knn_direction"] == "target_to_source"
    assert "corr_knn_direction" not in json.loads(head(tmp_path, ("same_sector",)).read_text())


def test_prediction_takes_direction_types_and_preprocessing_from_the_manifest(tmp_path):
    man = head(tmp_path, ("corr_knn",), corr_knn_direction="target_to_source")
    x, edges = xs(), {"corr_knn": [("A", "B")]}
    d, symbols, imputer, winsor = T.head_prediction_list(man, CAL[30], x, edges, traded=set("ABCD"))
    assert symbols == list("ABCD") and d.edges["corr_knn"].tolist() == [[1], [0]] and (imputer, winsor) == prep()
    same = T.head_prediction_list(man, CAL[30], x, edges, traded=set("ABCD"), corr_knn_direction="target_to_source", relations=("corr_knn",))
    assert torch.equal(same[0].x, d.x)
    with pytest.raises(ValueError, match="direction"):
        T.head_prediction_list(man, CAL[30], x, edges, traded=set("ABCD"), corr_knn_direction="source_to_target")
    with pytest.raises(ValueError, match="edge types"):
        T.head_prediction_list(man, CAL[30], x, edges, traded=set("ABCD"), relations=("same_sector",))


def test_training_and_prediction_see_the_same_nodes_and_edges_on_a_date():
    x = xs()
    edges = {d: {"same_sector": [("A", "B"), ("C", "D"), ("B", "C")]} for d in (CAL[30], CAL[31])}
    traded = {CAL[30]: set("ABD"), CAL[31]: set("ABCD")}                                          # C has features on day 30 but no bar
    first, second = lists(LAB, x, edges, traded=traded)
    d, symbols = T.prediction_list(CAL[30], x, edges[CAL[30]], REL, traded=traded[CAL[30]])
    assert symbols == ["A", "B", "D"] and torch.equal(first.x, d.x) and torch.equal(first.edges["same_sector"], d.edges["same_sector"])
    assert second.x.shape[0] == 4


def test_traded_is_required_and_a_date_without_it_is_refused():
    x = xs()
    edges = {d: {"same_sector": []} for d in (CAL[30], CAL[31])}
    with pytest.raises(TypeError):
        T.training_lists(LAB, horizon=20, train_start=TRAIN_START, val_start=VAL_START, sessions=CAL, x=x, edges=edges, relations=REL)
    with pytest.raises(ValueError, match="traded"):
        lists(LAB, x, edges, traded={CAL[30]: set("ABCD")})


def test_two_keys_of_one_day_and_symbol_are_refused_at_prediction():
    x = {**xs(), (pd.Timestamp(CAL[30]), "A"): np.zeros(3, np.float32)}
    with pytest.raises(ValueError, match="same date"):
        T.prediction_list(CAL[30], x, {"same_sector": []}, REL, traded=set("ABCD"))
