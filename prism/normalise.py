"""Per-window normalisation and the 20-of-50 mask (PRISM_PREREG 1.2). float32, one window and one mask at a time."""
from __future__ import annotations

import numpy as np

N_PATCHES = 50
PATCH = 5
N_MASKED = 20
CLIP = 5.0
STD_FLOOR = 1e-6


def draw_mask(rng: np.random.Generator) -> np.ndarray:
    m = np.zeros(N_PATCHES, bool)
    m[rng.choice(N_PATCHES, size=N_MASKED, replace=False)] = True
    return m


def normalise_window(window: np.ndarray, mask: np.ndarray | None):
    """window (250, 6): 5 values and the volume-missing flag. mask (50,) bool, True = masked patch; None = inference.

    Returns (x, loss): x is (250, 6) float32 (5 normalised values clipped to [-5, 5] and the flag, set to 1 on every row
    when the whole window's volume is flagged); loss is (250, 5) bool, True where masked and not a missing volume.
    Statistics (population std, floor 1e-6) come from unmasked patches only, are applied to the whole window.
    """
    w = np.asarray(window, dtype=np.float32)
    if w.shape != (N_PATCHES * PATCH, 6):
        raise ValueError(f"window must be (250, 6), got {w.shape}")
    masked = np.zeros(N_PATCHES, bool) if mask is None else np.asarray(mask, bool)
    unm = np.repeat(~masked, PATCH)
    if not unm.any():
        raise ValueError("every patch is masked: there is nothing to take statistics from")
    x = w.copy()
    for c in range(4):
        mu = w[unm, c].mean(dtype=np.float64)
        sd = max(float(w[unm, c].std(dtype=np.float64)), STD_FLOOR)
        x[:, c] = np.clip((w[:, c] - mu) / sd, -CLIP, CLIP)
    flag = w[:, 5] >= 0.5
    use = unm & ~flag
    if use.any():
        mu = w[use, 4].mean(dtype=np.float64)
        sd = max(float(w[use, 4].std(dtype=np.float64)), STD_FLOOR)
        x[:, 4] = np.clip((w[:, 4] - mu) / sd, -CLIP, CLIP)
        x[flag, 4] = 0.0
        vol_flag = flag
    else:                                                  # no unmasked day has volume: the whole window's volume is missing
        x[:, 4] = 0.0
        x[:, 5] = 1.0
        vol_flag = np.ones(len(w), bool)
    loss = np.zeros((len(w), 5), bool)
    loss[np.repeat(masked, PATCH)] = True
    loss[vol_flag, 4] = False
    return x.astype(np.float32), loss
