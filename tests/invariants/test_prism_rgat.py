"""R27-P3 slice B2: the R-GAT in plain PyTorch."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

try:                                         # CI has no torch: collect, and skip every test by name
    import torch
    from prism import rgat as G
except ImportError:
    torch = G = None

pytestmark = pytest.mark.skipif(torch is None, reason="torch is not installed (CI installs requirements/base.txt only)")

REL3 = ("same_sector", "same_promoter_group", "corr_knn")
REL4 = REL3 + ("index_comembership",)


def _edges(rels, n=12, seed=0, e=30):
    g = torch.Generator().manual_seed(seed)
    return {r: torch.randint(0, n, (2, e), generator=g) for r in rels}


def _x(n=12, d=20, seed=0):
    return torch.randn(n, d, generator=torch.Generator().manual_seed(seed))


def test_frozen_architecture_values():
    assert (G.HIDDEN, G.HEADS, G.LAYERS, G.DROPOUT) == (64, 4, 2, 0.2)
    m = G.RGAT(20, REL3)
    assert len(m.layers) == 2 and m.layers[0].heads == 4 and m.layers[0].hd == 16
    assert isinstance(m.layers[0].drop, torch.nn.Dropout) and m.layers[0].drop.p == 0.2
    assert isinstance(m.layers[0].norm, torch.nn.LayerNorm)


def test_attention_over_the_incoming_edges_of_each_node_sums_to_one_per_head():
    layer = G.RGATLayer(20, REL3).eval()
    x, edges = _x(), _edges(REL3)
    for r in REL3:
        alpha, _ = layer.attention(x, edges[r], r)
        for node in range(12):
            inc = edges[r][1] == node
            if inc.any():
                torch.testing.assert_close(alpha[inc].sum(0), torch.ones(4), atol=1e-5, rtol=0)
    assert G.segment_softmax(torch.zeros(0, 4), torch.zeros(0, dtype=torch.long), 5).shape == (0, 4)


def test_a_node_with_no_edges_gets_only_its_own_path_and_a_message_changes_only_its_destination_node():
    torch.manual_seed(0)
    layer = G.RGATLayer(20, ("a",)).eval()
    with torch.no_grad():
        layer.w["a"].weight.normal_(std=1.0)                       # make the graph path large so the effect is visible
    x = _x()
    none = layer(x, {"a": torch.zeros(2, 0, dtype=torch.long)})
    one = layer(x, {"a": torch.tensor([[3], [5]])})                # message 3 -> 5
    changed = (one - none).abs().sum(1) > 1e-6
    assert list(changed.nonzero().flatten()) == [5]


def test_scores_are_permutation_equivariant():
    torch.manual_seed(0)
    m = G.HeadModel(20, REL3, ridge_coef=np.random.default_rng(0).normal(size=20)).eval()
    with torch.no_grad():
        m.graph_out.weight.normal_()
    x, edges = _x(), _edges(REL3)
    perm = torch.randperm(12, generator=torch.Generator().manual_seed(1))
    inv = torch.argsort(perm)
    s = m(x, edges)
    s2 = m(x[perm], {r: inv[e] for r, e in edges.items()})
    torch.testing.assert_close(s2, s[perm], atol=1e-5, rtol=1e-5)


def test_one_relation_specific_weight_per_edge_type_and_three_types_run_when_the_fourth_is_absent():
    n3, n4 = sum(p.numel() for p in G.RGAT(20, REL3).parameters()), sum(p.numel() for p in G.RGAT(20, REL4).parameters())
    assert n4 > n3
    m = G.RGAT(20, REL3).eval()
    assert m(_x(), _edges(REL3)).shape == (12, 64)
    for r in REL3:
        assert r in m.layers[0].w and r in m.layers[0].a_src and r in m.layers[0].a_dst


def test_an_extra_or_a_missing_edge_type_is_an_error_never_added_or_faked():
    m = G.RGAT(20, REL3).eval()
    with pytest.raises(ValueError, match="never added or faked"):
        m(_x(), _edges(REL4))
    with pytest.raises(ValueError, match="never added or faked"):
        m(_x(), _edges(REL3[:2]))
    with pytest.raises(ValueError, match="inside the list"):
        m(_x(), {**_edges(REL3), "corr_knn": torch.tensor([[0], [99]])})


def test_the_graph_adds_almost_nothing_at_initialisation_identity_like():
    torch.manual_seed(0)
    m = G.RGAT(64, REL3).eval()
    x = _x(d=64)
    with torch.no_grad():
        with_graph = m(x, _edges(REL3))
        without = m(x, {r: torch.zeros(2, 0, dtype=torch.long) for r in REL3})
    rel = (with_graph - without).norm() / without.norm()
    assert float(rel) < 0.1


def test_warm_start_scores_equal_the_ridge_scores_exactly_at_step_zero():
    rng = np.random.default_rng(0)
    w, b = rng.normal(size=20), 0.7
    m = G.HeadModel(20, REL3, ridge_coef=w, ridge_intercept=b).eval()
    x = _x()
    s = m(x, _edges(REL3))
    np.testing.assert_allclose(s.detach().numpy(), x.numpy().astype(np.float64) @ w + b, atol=1e-5)
    assert float(m.graph_out.weight.abs().sum()) == 0.0


def test_gradients_reach_the_relation_weights_once_the_graph_path_is_open():
    torch.manual_seed(0)
    m = G.HeadModel(20, REL3, ridge_coef=np.zeros(20))
    with torch.no_grad():
        m.graph_out.weight.normal_()
    m.train()
    m(_x(), _edges(REL3)).sum().backward()
    for r in REL3:
        assert m.rgat.layers[0].w[r].weight.grad is not None and float(m.rgat.layers[0].w[r].weight.grad.abs().sum()) > 0


def test_same_seed_same_scores_different_seed_different_scores_dropout_included():
    def run(seed):
        torch.manual_seed(seed)
        m = G.HeadModel(20, REL3, ridge_coef=np.ones(20))
        with torch.no_grad():
            m.graph_out.weight.fill_(0.5)
        m.train()
        return m(_x(), _edges(REL3)).detach()
    torch.testing.assert_close(run(0), run(0))
    assert not torch.allclose(run(0), run(1))


def test_no_torch_geometric_and_no_other_graph_package_is_used():
    src = (Path(__file__).resolve().parents[2] / "prism" / "rgat.py").read_text(encoding="utf-8")
    import re
    imports = re.findall(r"^\s*(?:from|import)\s+([\w.]+)", src, re.M)
    assert set(imports) <= {"__future__", "torch"}, imports
