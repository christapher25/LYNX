"""R27-P3, A1.6: N14 label maturity, truncation, no LLM/KG/regime in the decision path, no zero-filled candidates. Synthetic only."""
from __future__ import annotations

import re
import subprocess
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

try:                                         # CI has no torch: collect, and skip every test by name
    import torch
    from prism import head_features as H, head_train as T, rgat as G
    from prism.model import PrismEncoder
except ImportError:
    torch = H = T = G = PrismEncoder = None

pytestmark = pytest.mark.skipif(torch is None, reason="torch is not installed (CI installs requirements/base.txt only)")
ROOT = Path(__file__).resolve().parents[2]
SESS = [d.date() for d in pd.bdate_range("2018-01-01", "2024-12-31")]


# N11 / N14: the head trains on purged ROWS. The sessions are business days; test start at session 100 with a 60-session embargo, so limit = session 40
CAL = SESS[:200]
TEST_START, LIMIT = CAL[100], CAL[40]


def _labels(rows):
    """rows: (decision session index, symbol, horizon, label_end session index or None, gain)"""
    return pd.DataFrame([(CAL[d], s, h, pd.NaT if e is None else pd.Timestamp(CAL[e]), g) for d, s, h, e, g in rows],
                        columns=["decision_date", "symbol", "horizon", "label_end_date", "gain"])


def _inputs(labels, rels=("same_sector",)):
    x = {(d, s): np.full(3, float(i), np.float32) for i, (d, s) in enumerate(zip(labels["decision_date"], labels["symbol"]))}
    edges = {d: {r: [] for r in rels} for d in labels["decision_date"]}
    return x, edges


def _kept(labels):
    return sorted(T.training_rows(labels, 20, train_start=CAL[0], val_start=TEST_START, sessions=CAL)["symbol"])


def test_n11_a_suspended_symbol_whose_label_ends_late_is_purged_though_its_date_is_old_enough():
    lab = _labels([(10, "OK", 20, 30, 1.0), (10, "SUSPENDED", 20, 90, 1.0)])
    assert _kept(lab) == ["OK"]


def test_n11_the_limit_is_strict_and_an_empty_end_date_is_never_matured():
    lab = _labels([(10, "BEFORE", 20, 39, 1.0), (10, "ON", 20, 40, 1.0), (10, "AFTER", 20, 41, 1.0), (10, "EMPTY", 20, None, 1.0)])
    assert CAL[40] == LIMIT and _kept(lab) == ["BEFORE"]
    with pytest.raises(ValueError, match="fewer than"):
        T.training_rows(lab, 20, train_start=CAL[0], val_start=CAL[10], sessions=CAL)                                             # never a silently shorter embargo


def _lists(labels, x, edges, rels=("same_sector",)):
    return T.training_lists(labels, horizon=20, train_start=CAL[0], val_start=TEST_START, sessions=CAL, x=x, edges=edges, relations=rels, traded={d: {s for _, s in x} for d, _ in x})


def _date_inputs(b_end=90, b_gain=2.0):
    """Session 10: A and C labelled, B's label ends at b_end, D has no gain. Session 11: nothing labelled. One h=5 row."""
    lab = _labels([(10, "A", 20, 30, 1.0), (10, "B", 20, b_end, b_gain), (10, "C", 20, 31, 3.0), (10, "D", 20, 30, np.nan),
                   (11, "A", 20, None, 4.0), (10, "A", 5, 15, 9.0)])
    x, edges = _inputs(lab)
    x = {k: np.random.default_rng(sum(map(ord, k[1]))).normal(size=3).astype(np.float32) for k in x}
    edges[CAL[10]]["same_sector"] = [("A", "C"), ("C", "A"), ("A", "B"), ("B", "C"), ("D", "A")]
    return lab, x, edges


def test_n14_a_purged_or_gainless_candidate_stays_in_the_graph_and_leaves_only_the_loss():
    d, = _lists(*_date_inputs())                                                            # session 11 has no labelled candidate: it disappears
    assert d.x.shape == (4, 3) and d.mask.tolist() == [True, False, True, False]            # A, B (purged), C, D (no gain); the h=5 row is not a node
    assert d.gain[d.mask].tolist() == [1.0, 3.0] and torch.isnan(d.gain[~d.mask]).all()     # a masked gain is never carried, never filled
    assert d.edges["same_sector"].tolist() == [[0, 2, 0, 1, 3], [2, 0, 1, 2, 0]]


def test_a_late_label_never_changes_the_graph_of_its_date():
    purged, = _lists(*_date_inputs(b_end=90))
    matured, = _lists(*_date_inputs(b_end=30))
    torch.testing.assert_close(purged.x, matured.x, atol=0, rtol=0)
    torch.testing.assert_close(purged.edges["same_sector"], matured.edges["same_sector"], atol=0, rtol=0)
    assert purged.mask.tolist() == [True, False, True, False] and matured.mask.tolist() == [True, True, True, False]


def test_n14_a_purged_rows_gain_changes_no_loss_and_no_weight_and_the_ridge_ignores_it():
    one, two = _lists(*_date_inputs(b_gain=2.0)), _lists(*_date_inputs(b_gain=500.0))
    flags = np.zeros(3, bool)
    ws, ws2 = T.fit_warm_start(one, flags), T.fit_warm_start(two, flags)
    lab_x = one[0].x[one[0].mask].numpy().astype(np.float64)                                # exactly the two labelled rows
    coef, b = T.fit_ridge((lab_x - lab_x.mean(0)) / lab_x.std(0), np.array([1.0, 3.0]))
    np.testing.assert_allclose(ws.coef, coef, rtol=1e-6)
    np.testing.assert_array_equal(ws.coef, ws2.coef)
    assert ws.intercept == pytest.approx(b) and ws.intercept == ws2.intercept
    m1, m2 = (T.train_model(d, ("same_sector",), 0, warm=ws, epochs=3) for d in (one, two))
    for k, v in m1.state_dict().items():
        torch.testing.assert_close(v, m2.state_dict()[k], atol=0, rtol=0)


def test_the_loss_reads_only_the_labelled_candidates_and_the_model_sees_every_node():
    d, = _lists(*_date_inputs())
    seen = []
    orig = T.listnet_loss
    T.listnet_loss = lambda s, g, *a, **k: (seen.append((s.shape[0], g.tolist())), orig(s, g, *a, **k))[1]
    try:
        T.train_model([d], ("same_sector",), 0, epochs=1)
    finally:
        T.listnet_loss = orig
    assert seen == [(2, [1.0, 3.0])]


def test_a_symbol_without_a_window_is_absent_and_a_missing_edge_type_is_never_faked():
    lab, x, edges = _date_inputs()
    del x[(CAL[10], "C")]
    d, = _lists(lab, x, edges)
    assert d.x.shape[0] == 3 and d.gain[d.mask].tolist() == [1.0]
    assert d.edges["same_sector"].tolist() == [[0, 2], [1, 0]]                              # A, B, D: the edges touching C are gone
    with pytest.raises(ValueError, match="edge types"):
        _lists(lab, x, edges, rels=("same_sector", "corr_knn"))


def test_scores_at_T_are_identical_with_future_rows_appended():
    """End to end: encoder -> z -> x -> R-GAT head. Rows after T (changed or appended) change nothing about the score at T."""
    from prism import corpus
    torch.manual_seed(0)
    enc = PrismEncoder()
    rng = np.random.default_rng(0)
    n = 450
    d = (np.datetime64("2019-01-01") + np.arange(n)).astype("datetime64[D]")
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    s = corpus.build_series(d, c * 0.999, c * 1.01, c * 0.99, c, rng.integers(1000, 5000, n).astype(float), name="S0")
    v = s.values.copy()
    v[301:] = rng.normal(0, 5, v[301:].shape)
    s2 = corpus.Series(s.name, v, s.dates)
    T = pd.Timestamp(s.dates[300])
    imp = H.fit_imputer(pd.DataFrame({"a": [1.0, 2.0, 3.0]}), ["a"])
    head = G.HeadModel(256 + 2, ("same_sector",), ridge_coef=np.random.default_rng(1).normal(size=258)).eval()
    with torch.no_grad():
        head.graph_out.weight.normal_()
    scores = []
    for ser in (s, s2):
        z, ok = H.encode_z(enc, {"S0": ser}, [("S0", T)])
        x, _ = H.build_x(z, ok, pd.DataFrame({"a": [2.0]}), imp)
        scores.append(head(torch.from_numpy(x), {"same_sector": torch.zeros(2, 0, dtype=torch.long)}).detach())
    torch.testing.assert_close(scores[0], scores[1], atol=0, rtol=0)


def _imports_of(path: Path) -> set:
    return set(re.findall(r"^\s*(?:from|import)\s+([\w.]+)", path.read_text(encoding="utf-8"), re.M))


def test_the_head_modules_import_no_llm_kg_or_regime_code_and_use_no_event_features():
    files = [ROOT / "prism" / f for f in ("head_features.py", "head_train.py", "rgat.py")] + [ROOT / "scripts" / "prism_head.py"]
    banned = re.compile(r"(^|\.)(llm|kg|regime|vanta|hmm|events?)($|\.)", re.I)
    for f in files:
        # one exception (LEAD, round 1): the shared N11 purge, imported inside training_rows only; it gates nothing
        bad = {m for m in _imports_of(f) if banned.search(m) and not (f.name == "head_train.py" and m == "vanta.walkforward")}
        assert not bad, (f.name, bad)
    code = "import sys; import prism.head_features, prism.head_train, prism.rgat; " \
           "bad = [m for m in sys.modules if m.split('.')[0] in ('llm','kg','regime','vanta')]; print(bad)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT)
    assert out.stdout.strip() == "[]", out.stdout + out.stderr


def test_scores_are_identical_when_the_llm_and_kg_modules_cannot_be_imported(tmp_path):
    (tmp_path / "kg.py").write_text("raise ImportError('blocked')\n")
    (tmp_path / "llm.py").write_text("raise ImportError('blocked')\n")
    code = ("import torch, numpy as np; from prism import rgat as G; torch.manual_seed(0);"
            "m = G.HeadModel(8, ('same_sector',), ridge_coef=np.arange(8.)).eval();"
            "x = torch.arange(40.).reshape(5, 8) / 10; e = {'same_sector': torch.tensor([[0, 1], [1, 2]])};"
            "print(m(x, e).detach().tolist())")
    env_a, env_b = dict(__import__("os").environ), dict(__import__("os").environ, PYTHONPATH=str(tmp_path))
    a = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT, env=env_a)
    b = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT, env=env_b)
    assert a.returncode == 0 and a.stdout == b.stdout and a.stdout.strip()


def test_no_regime_gating_in_the_scores_and_the_feature_columns_carry_no_event_or_regime_names():
    src = (ROOT / "prism" / "head_features.py").read_text(encoding="utf-8") + (ROOT / "prism" / "rgat.py").read_text(encoding="utf-8")
    assert not re.search(r"regime|gating|event_|llm|sentiment", src, re.I)


def test_a_candidate_without_a_full_window_is_absent_never_zero_filled():
    imp = H.fit_imputer(pd.DataFrame({"a": [1.0, 2.0, 3.0]}), ["a"])
    z = np.full((3, 256), np.nan, np.float32); z[0], z[2] = 1.0, 2.0
    x, keep = H.build_x(z, np.array([True, False, True]), pd.DataFrame({"a": [1.0, 2.0, 3.0]}), imp)
    assert list(keep) == [True, False, True] and x.shape[0] == 2 and np.isfinite(x).all() and (x[:, :256] != 0).all()


# ---- TESTER r1 F1: one date type on entry, and never a silently empty training set --------------------------------
def _retyped(key_type, labels, x, edges):
    from datetime import datetime
    make = {"date": lambda d: d, "datetime": lambda d: datetime(d.year, d.month, d.day), "timestamp": pd.Timestamp}[key_type]
    lab = labels.assign(decision_date=pd.Series([make(d) for d in labels["decision_date"]], index=labels.index, dtype=object))
    return lab, {(make(d), s): v for (d, s), v in x.items()}, {make(d): v for d, v in edges.items()}


@pytest.mark.parametrize("labels_as", ["date", "datetime", "timestamp"])
@pytest.mark.parametrize("keys_as", ["date", "datetime", "timestamp"])
def test_date_datetime_and_timestamp_keys_give_identical_lists(labels_as, keys_as):
    lab, x, edges = _date_inputs()
    want, = _lists(lab, x, edges)
    lab2 = _retyped(labels_as, lab, x, edges)[0]
    _, x2, edges2 = _retyped(keys_as, lab, x, edges)
    got, = _lists(lab2, x2, edges2)
    torch.testing.assert_close(got.x, want.x, atol=0, rtol=0)
    torch.testing.assert_close(got.edges["same_sector"], want.edges["same_sector"], atol=0, rtol=0)
    assert got.mask.tolist() == want.mask.tolist() and got.gain[got.mask].tolist() == want.gain[want.mask].tolist()


@pytest.mark.parametrize("which", ["x", "edges"])
def test_two_keys_that_collapse_into_one_date_are_refused(which):
    lab, x, edges = _date_inputs()
    if which == "x":
        x[(pd.Timestamp(CAL[10]), "A")] = x[(CAL[10], "A")]
    else:
        edges[pd.Timestamp(CAL[10])] = edges[CAL[10]]
    with pytest.raises(ValueError, match="same date"):
        _lists(lab, x, edges)


def test_labelled_rows_that_find_no_feature_at_all_are_an_error_not_an_empty_list():
    lab, x, edges = _date_inputs()
    with pytest.raises(ValueError, match="no feature"):
        _lists(lab, {(CAL[50], s): v for (_, s), v in x.items()}, edges)
    with pytest.raises(ValueError, match="no feature"):
        _lists(lab, {}, edges)
