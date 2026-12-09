"""R25-2 harness (not a test module): perturb one floating-point operation of the decision path by a few ulps and count how many decisions flip.
LEAD runs `count_flips` on stored real-data inputs; tests/test_R25-2_fp_audit.py runs it on a synthetic world. Nothing here is imported by the product."""
from __future__ import annotations

import contextlib
from types import SimpleNamespace
from unittest import mock

import numpy as np
import pandas as pd

from vanta import gate as G
from vanta import m2


def nudge(a, rng, ulps: int = 4):
    """`a` with every element moved by `ulps` representable steps, up or down at random (scalars too)."""
    x = np.array(a, dtype=float, copy=True)
    up = rng.random(x.shape) < 0.5 if x.shape else bool(rng.random() < 0.5)
    for _ in range(ulps):
        x = np.where(up, np.nextafter(x, np.inf), np.nextafter(x, -np.inf))
    return x if np.shape(a) else float(x)


class _NpProxy:
    """numpy with `exp` replaced by a perturbed exp (SIMD exp can differ by CPU in the last digits)."""

    def __init__(self, rng, ulps):
        self._rng, self._ulps = rng, ulps

    def exp(self, x):
        return nudge(np.exp(x), self._rng, self._ulps)

    def __getattr__(self, name):
        return getattr(np, name)


@contextlib.contextmanager
def perturbed(op: str, seed: int = 0, ulps: int = 4):
    """op: 'exp' (np.exp in gate.py and m2.py), 'ess' (the Kish sums), 'pvalue' (the conformal p-value sums), 'b1' (the model mean) or 'none'."""
    rng = np.random.default_rng(seed)
    if op == "none":
        yield
    elif op == "exp":
        with mock.patch.object(G, "np", _NpProxy(rng, ulps)), mock.patch.object(m2, "np", _NpProxy(rng, ulps)):
            yield
    elif op == "ess":
        real = G.kish_ess
        with mock.patch.object(G, "kish_ess", lambda w: nudge(real(w), rng, ulps)):
            yield
    elif op == "pvalue":
        real = G.conformal_pvalues
        with mock.patch.object(G, "conformal_pvalues", lambda *a, **k: np.clip(nudge(real(*a, **k), rng, ulps), 0.0, 1.0)):
            yield
    else:
        raise ValueError(op)


def make_world(n_weeks=70, n_symbols=250, seed=0):
    """A synthetic candidate table with everything m2.run_m2_arms needs: weekly b1, outcomes that mature one week later, a regime posterior."""
    rng = np.random.default_rng(seed)
    dates = pd.date_range("2025-01-03", periods=n_weeks, freq="7D")
    parts = []
    for d in dates:
        b1 = rng.normal(0, 1, n_symbols)
        pi = rng.dirichlet([2, 2, 1])
        parts.append(pd.DataFrame({"decision_date": d, "symbol": [f"S{i:04d}" for i in range(n_symbols)], "horizon": 20, "b1": b1,
                                   "y_net": 0.004 * b1 + rng.normal(0, 0.05, n_symbols), "fill_status": "FILLED",
                                   "matured_at": d + pd.Timedelta(days=7), "regime_posterior": [list(pi)] * n_symbols, "hmm_version": "v1"}))
    return pd.concat(parts, ignore_index=True)


def _decisions(cands, dates, **kw):
    logs = m2.run_m2_arms(cands, dates, **kw)
    cols = ["decision_date", "symbol", "published", "abstained", "age_only_fallback"]
    return {arm: logs[arm][[c for c in cols if c in logs[arm]]].reset_index(drop=True) for arm in logs}


def count_flips(cands, dates, op: str, *, seeds=range(3), ulps: int = 4, **kw) -> dict:
    """{arm: number of (date, symbol) decisions, abstentions or fallback flags that differ from the unperturbed run, summed over the seeds}."""
    base = _decisions(cands, dates, **kw)
    flips = {arm: 0 for arm in base}
    for s in seeds:
        with perturbed(op, s, ulps):
            got = _decisions(cands, dates, **kw)
        for arm in base:
            a, b = base[arm], got[arm]
            for c in ("published", "abstained", "age_only_fallback"):
                if c in a:
                    flips[arm] += int((a[c].to_numpy() != b[c].to_numpy()).sum())
    return flips


def perturb_inputs(cands, op: str, seed=0, ulps=4):
    """Inputs perturbed rather than an operation: 'b1' (today's model mean for every row) or 'pi' (the regime posterior of every row)."""
    rng = np.random.default_rng(seed)
    c = cands.copy()
    if op == "b1":
        c["b1"] = nudge(c["b1"].to_numpy(float), rng, ulps)
    elif op == "pi":
        c["regime_posterior"] = [list(nudge(np.asarray(p, float), rng, ulps)) for p in c["regime_posterior"]]
    else:
        raise ValueError(op)
    return c


def count_input_flips(cands, dates, op: str, *, seeds=range(3), ulps: int = 4, **kw) -> dict:
    base = _decisions(cands, dates, **kw)
    flips = {arm: 0 for arm in base}
    for s in seeds:
        got = _decisions(perturb_inputs(cands, op, s, ulps), dates, **kw)
        for arm in base:
            for c in ("published", "abstained", "age_only_fallback"):
                if c in base[arm]:
                    flips[arm] += int((base[arm][c].to_numpy() != got[arm][c].to_numpy()).sum())
    return flips
