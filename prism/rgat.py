"""R27-P3: relational graph attention in PLAIN PyTorch (PRISM_PREREG A1.2). No torch_geometric or any other package.

2 layers, hidden 64, 4 heads, one relation-specific weight and attention vector per edge type, ELU, dropout 0.2, residual connections, layer norm,
identity-like initialisation (small relation weights, identity self path where the shapes allow). The edge types are fixed when the model is built
(O-5: a type that is absent is absent, never faked) and the forward pass accepts exactly those types: an extra or a missing key is an error.
Edges are (src, dst) index pairs of the date's candidate list; a message flows src -> dst. Undirected relations pass both directions.
"""
from __future__ import annotations

import torch
from torch import nn

HIDDEN = 64
HEADS = 4
LAYERS = 2
DROPOUT = 0.2
REL_INIT_STD = 0.01
UNDIRECTED = ("same_sector", "same_promoter_group", "index_comembership")      # stored once (src < dst); they pass messages both ways


def mirrored(edges: dict) -> dict:
    """The edges as messages: each undirected pair in both directions and counted once, however it was stored; a directed type as given. The one place
    this happens, for training and prediction alike."""
    out = {}
    for r, e in edges.items():
        if r in UNDIRECTED and e.numel() and e.ndim == 2 and e.shape[0] == 2:          # a malformed tensor goes on to the layer's own refusal
            e = torch.unique(torch.cat([e, e.flip(0)], dim=1), dim=1)
        out[r] = e
    return out


def segment_softmax(e: torch.Tensor, dst: torch.Tensor, n: int) -> torch.Tensor:
    """Softmax of e (E, H) over the edges that share a destination node."""
    if e.numel() == 0:
        return e
    mx = torch.full((n, e.shape[1]), float("-inf"), dtype=e.dtype, device=e.device).scatter_reduce(0, dst[:, None].expand_as(e), e, "amax", include_self=True)
    ex = torch.exp(e - mx[dst])
    den = torch.zeros((n, e.shape[1]), dtype=e.dtype, device=e.device).index_add_(0, dst, ex)
    return ex / den[dst]


class RGATLayer(nn.Module):
    def __init__(self, in_dim: int, relations: tuple, out_dim: int = HIDDEN, heads: int = HEADS, dropout: float = DROPOUT):
        super().__init__()
        if out_dim % heads:
            raise ValueError("out_dim must be a multiple of heads")
        self.relations, self.heads, self.hd = tuple(relations), heads, out_dim // heads
        self.w = nn.ModuleDict({r: nn.Linear(in_dim, out_dim, bias=False) for r in self.relations})
        self.a_src = nn.ParameterDict({r: nn.Parameter(torch.randn(heads, self.hd) * 0.1) for r in self.relations})
        self.a_dst = nn.ParameterDict({r: nn.Parameter(torch.randn(heads, self.hd) * 0.1) for r in self.relations})
        self.self_lin = nn.Linear(in_dim, out_dim)
        self.res = nn.Identity() if in_dim == out_dim else nn.Linear(in_dim, out_dim, bias=False)
        self.norm = nn.LayerNorm(out_dim)
        self.drop = nn.Dropout(dropout)
        for r in self.relations:
            nn.init.normal_(self.w[r].weight, std=REL_INIT_STD)               # identity-like start: the graph adds almost nothing at step 0
        with torch.no_grad():
            if in_dim == out_dim:
                self.self_lin.weight.copy_(torch.eye(out_dim))
            else:
                nn.init.orthogonal_(self.self_lin.weight)
            self.self_lin.bias.zero_()

    def attention(self, x: torch.Tensor, edge: torch.Tensor, r: str):
        """(alpha (E, H), h (N, H, hd)) for relation r: the attention each edge gives its message."""
        n = x.shape[0]
        h = self.w[r](x).view(n, self.heads, self.hd)
        src, dst = edge
        e = torch.nn.functional.leaky_relu((h[dst] * self.a_dst[r]).sum(-1) + (h[src] * self.a_src[r]).sum(-1), 0.2)
        return segment_softmax(e, dst, n), h

    def forward(self, x: torch.Tensor, edges: dict) -> torch.Tensor:
        if set(edges) != set(self.relations):
            raise ValueError(f"edge types {sorted(edges)} do not match the model's {sorted(self.relations)}: a type is never added or faked")
        n = x.shape[0]
        out = self.self_lin(x)
        for r in self.relations:
            edge = edges[r].to(x.device).long()
            if edge.numel() == 0:
                continue
            if edge.ndim != 2 or edge.shape[0] != 2 or int(edge.min()) < 0 or int(edge.max()) >= n:
                raise ValueError(f"edges of {r!r} must be (2, E) node indices inside the list of {n} candidates")
            alpha, h = self.attention(x, edge, r)
            msg = alpha[..., None] * h[edge[0]]
            out = out + torch.zeros((n, self.heads, self.hd), dtype=x.dtype, device=x.device).index_add_(0, edge[1], msg).reshape(n, -1)
        return self.drop(torch.nn.functional.elu(self.norm(out + self.res(x))))


class RGAT(nn.Module):
    def __init__(self, in_dim: int, relations: tuple, hidden: int = HIDDEN, heads: int = HEADS, layers: int = LAYERS, dropout: float = DROPOUT):
        super().__init__()
        self.layers = nn.ModuleList([RGATLayer(in_dim if i == 0 else hidden, relations, hidden, heads, dropout) for i in range(layers)])

    def forward(self, x: torch.Tensor, edges: dict) -> torch.Tensor:
        edges = mirrored(edges)
        for layer in self.layers:
            x = layer(x, edges)
        return x


class HeadModel(nn.Module):
    """z_i = (x_i - x_mean) / x_std; score_i = w . z_i + b + v . h_i with h = RGAT(z) (A1.1 step 4 as clarified in A1.7 C2 and owner decision D-1).
    w, b start from the ridge and v starts at ZERO, so the scores at step 0 are the ridge scores and ListNet then fine-tunes both paths. x_mean and
    x_std are the training fold's constants, saved with the weights: BOTH paths read the same z. A missing value stays missing: nothing is filled."""

    def __init__(self, in_dim: int, relations: tuple, ridge_coef=None, ridge_intercept: float = 0.0, x_mean=None, x_std=None, **kw):
        super().__init__()
        self.rgat = RGAT(in_dim, relations, **kw)
        self.linear = nn.Linear(in_dim, 1)
        self.graph_out = nn.Linear(HIDDEN, 1, bias=False)
        self.register_buffer("x_mean", torch.zeros(in_dim) if x_mean is None else torch.as_tensor(x_mean, dtype=torch.float32).clone())
        self.register_buffer("x_std", torch.ones(in_dim) if x_std is None else torch.as_tensor(x_std, dtype=torch.float32).clone())
        with torch.no_grad():
            self.graph_out.weight.zero_()
            self.linear.weight.zero_() if ridge_coef is None else self.linear.weight.copy_(torch.as_tensor(ridge_coef, dtype=self.linear.weight.dtype)[None])
            self.linear.bias.fill_(float(ridge_intercept))

    def forward(self, x: torch.Tensor, edges: dict) -> torch.Tensor:
        z = (x - self.x_mean) / self.x_std
        return (self.linear(z) + self.graph_out(self.rgat(z, edges))).squeeze(-1)
