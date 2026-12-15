"""PRISM encoder (PRISM_PREREG 1.2): masked-patch reconstruction transformer, about 4.8 M parameters."""
from __future__ import annotations

import torch
from torch import nn

N_PATCHES = 50
PATCH_DAYS = 5
N_VALUES = 6
PATCH_DIM = PATCH_DAYS * N_VALUES      # 30
D_MODEL = 256
N_HEADS = 8
N_BLOCKS = 6
D_FF = 1024
DROPOUT = 0.1


class PrismEncoder(nn.Module):
    """Linear patch embedding 30 -> 256, learned positions (50), one learned mask token that replaces a masked patch's
    embedding, 6 pre-norm blocks (8 heads, FF 1024, GELU, dropout 0.1), final norm, linear head 256 -> 30 (pretraining only).
    The encoder sees all 50 positions; there is no separate decoder."""

    def __init__(self):
        super().__init__()
        self.embed = nn.Linear(PATCH_DIM, D_MODEL)
        self.pos = nn.Parameter(torch.zeros(1, N_PATCHES, D_MODEL))
        self.mask_token = nn.Parameter(torch.zeros(D_MODEL))
        layer = nn.TransformerEncoderLayer(D_MODEL, N_HEADS, D_FF, DROPOUT, activation="gelu", batch_first=True, norm_first=True)
        self.blocks = nn.TransformerEncoder(layer, N_BLOCKS, enable_nested_tensor=False)
        self.norm = nn.LayerNorm(D_MODEL)
        self.head = nn.Linear(D_MODEL, PATCH_DIM)
        nn.init.trunc_normal_(self.pos, std=0.02)
        nn.init.trunc_normal_(self.mask_token, std=0.02)

    def encode(self, x: torch.Tensor, mask: torch.Tensor | None = None) -> torch.Tensor:
        """x (B, 250, 6), mask (B, 50) bool True = masked. Returns the 50 output tokens (B, 50, 256)."""
        b = x.shape[0]
        tokens = self.embed(x.reshape(b, N_PATCHES, PATCH_DIM))
        if mask is not None:
            tokens = torch.where(mask.unsqueeze(-1), self.mask_token.to(tokens.dtype).expand_as(tokens), tokens)
        return self.norm(self.blocks(tokens + self.pos))

    def forward(self, x: torch.Tensor, mask: torch.Tensor | None = None) -> torch.Tensor:
        """Reconstruction (B, 250, 6) of every patch."""
        b = x.shape[0]
        return self.head(self.encode(x, mask)).reshape(b, N_PATCHES * PATCH_DAYS, N_VALUES)


def n_parameters(model: nn.Module) -> int:
    return sum(p.numel() for p in model.parameters())
