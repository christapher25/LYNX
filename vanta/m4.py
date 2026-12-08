"""VANTA Milestone M4 (Stage 13M repeated with working inputs): the M3 gate test on the 37 scale-free M4 inputs, 5 runs per cell, judged
on the seed mean.

Authority: docs/vanta/M4_PREREG.md (frozen; the contract), with docs/vanta/M3_PREREG.md for every rule it does not restate. Everything M3
fixes is imported from vanta.m3 / vanta.m2 / vanta.m1 / vanta.baselines and NOT redefined here: q, cap, tau, ESS floor, window, arms, the
grid, the selection rule, the realised-FDR and publication definitions, the weekly block bootstrap.

What M4 adds:
  * RUNS r = 0..4, each a 5-model CatBoost mean with model seeds 5r..5r+4 (run 0 = M3's seeds): 25 models per fold and horizon.
  * B1_M4_PARAMS_BY_HORIZON: tuned once per horizon on fold 0's inner split (M3 grid and rule, tuning seed 0) on the M4 inputs.
    PLACEHOLDERS until LEAD commits the tuned values; --score is refused while a horizon is a placeholder.
  * seed_mean_go: the five GO criteria on the mean over the 5 runs (section 4), the seed spread (reported, not judged) and the stricter
    mean of each run's own worst year (reported, NOT judged). Fewer than 5 runs: INCOMPLETE, never a verdict.
  * seed_mean_diff_bootstrap: criterion 5's 95% weekly block-bootstrap interval, the same weeks in every draw for all 5 runs (reported;
    criterion 5 is judged on the mean difference).

Readings confirmed by LEAD (2026-12-09): tolerance 1e-12 on the seed means of criteria 2, 3 and 4, none on 5; one filled trade is
defined, only zero filled trades makes criteria 2 and 5 fail; a cell whose runs have different judged weeks is refused.
Realised FDR is an empirical number, never a guarantee; q = 0.30 is an engineering target. Missing is missing: NaN is never zero.
"""

from __future__ import annotations

from typing import NamedTuple, Sequence

import numpy as np
import pandas as pd

from vanta import baselines as bl
from vanta import m1, m2, m3

# ---------------------------------------------------------------------------------------------------------------- frozen constants
Q, CAP, TAU_WEEKS, ESS_FLOOR, WINDOW_WEEKS = m3.Q, m3.CAP, m3.TAU_WEEKS, m3.ESS_FLOOR, m3.WINDOW_WEEKS
ARMS = m3.ARMS
IMPACTS = m3.IMPACTS
JUDGED_HORIZONS = m3.JUDGED_HORIZONS
ALL_HORIZONS = m3.ALL_HORIZONS
DATA_END = pd.Timestamp("2026-09-30")          # calendar, price bars and last decision date (M4_PREREG section 2.4)
RUNS = (0, 1, 2, 3, 4)
MODELS_PER_RUN = 5
FDR_LIMIT = m2.GO_FDR_THRESHOLD                 # 0.35 = q + 0.05
YEAR_FDR_LIMIT = m2.GO_YEAR_FDR_LIMIT           # 0.5
PUBLICATION_RATE = m2.GO_PUBLICATION_RATE       # 0.20
TOL = 1e-12                                     # on the seed means of criteria 2, 3 and 4 only
N_BOOT, BOOT_SEED = 2000, 11
MODEL_VERSION = "b1-hold@m4"
B1_M4_GRID = bl.B1_PARAM_GRID                   # the object itself: M3's grid, cannot drift

# Tuned once per horizon by `python -m scripts.run_m4 --tune --horizon H` (fold 0's inner split only, M3 grid and rule, tuning seed 0, M4
# inputs). PLACEHOLDERS (= the CatBoost template, which no grid entry equals) until LEAD copies data/processed/m4/b1m4_tuned_h{H}.json here
# and commits it BEFORE the first --score. Never changed after an out-of-sample result has been seen.
# TUNED 2026-12-09 (jobs m4_tune_h20 run 20261209_011759, m4_tune_h60 run 20261209_015415, m4_tune_h5 run 20261209_015601; fit
# [2010-01-04, 2014-01-01), evaluate [2014-01-01, 2015-01-01); no out-of-sample year seen by the tuner). Frozen.
B1_M4_PARAMS_BY_HORIZON: dict = {
    5: {**bl.B1_PARAMS, "depth": 6, "learning_rate": 0.08, "l2_leaf_reg": 10.0},
    20: {**bl.B1_PARAMS, "depth": 4, "learning_rate": 0.08, "l2_leaf_reg": 10.0},
    60: {**bl.B1_PARAMS, "depth": 6, "learning_rate": 0.08, "l2_leaf_reg": 3.0},
}


def run_seeds(r: int) -> tuple:
    """Model seeds of run r: 5r .. 5r + 4. Run 0 is M3's (0..4)."""
    if r not in RUNS:
        raise ValueError(f"run must be one of {RUNS}, got {r!r}")
    return tuple(range(MODELS_PER_RUN * r, MODELS_PER_RUN * r + MODELS_PER_RUN))


def m4_params(horizon: int) -> dict:
    if horizon not in B1_M4_PARAMS_BY_HORIZON:
        raise ValueError(f"no M4 B1 parameters for horizon {horizon!r}; horizons are {ALL_HORIZONS}")
    return B1_M4_PARAMS_BY_HORIZON[horizon]


def is_placeholder(horizon: int) -> bool:
    return m4_params(horizon) == bl.B1_PARAMS


def require_tuned(horizon: int, mechanics: bool = False) -> None:
    if not mechanics and is_placeholder(horizon):
        raise ValueError(f"B1_M4_PARAMS_BY_HORIZON[{horizon}] is still the placeholder template: run `python -m scripts.run_m4 --tune "
                         f"--horizon {horizon}`, record the result in vanta/m4.py and commit it before any --score run "
                         "(or use --mechanics-check)")


def is_judged(impact: str, horizon: int) -> bool:
    """Floor run at h = 20 and h = 60 (M3 rule, M4 unchanged). h = 5 and every zero run: reported, NOT JUDGED."""
    return m3.is_judged(impact, horizon)


# ---------------------------------------------------------------------------------------------------------------- one run
class RunSummary(NamedTuple):
    fdr: float                       # realised FDR over the judged window (NaN with no filled trade)
    n_filled: int
    n_losers: int
    fdr_by_year: dict                # {year: fdr}, only years with a filled published trade
    n_filled_by_year: dict
    publication_rate: float
    diff: float                      # net per published signal minus the ungated top 10's (NaN when either has no filled trade)


def run_summary(gated: pd.DataFrame, ungated: pd.DataFrame, decision_dates, first_judged_week) -> RunSummary:
    """One run's numbers on its judged weeks (decision_date >= first_judged_week), with M3's definitions (m1.realised_fdr,
    m1.fdr_by_year, m1.publication_rate over the scored weeks, filled published trades with a known outcome)."""
    f = pd.Timestamp(first_judged_week)
    lg, ug = gated[gated["decision_date"] >= f], ungated[ungated["decision_date"] >= f]
    dd = pd.DatetimeIndex(decision_dates)
    dd = dd[dd >= f]
    s = m1.realised_fdr(lg)
    by_year = m1.fdr_by_year(lg)
    a, b = m2._pub_filled(lg), m2._pub_filled(ug)
    n_by_year = {int(y): int(len(g)) for y, g in a.groupby(a["decision_date"].dt.year)}
    diff = float(a["y_net"].mean() - b["y_net"].mean()) if len(a) and len(b) else float("nan")
    return RunSummary(fdr=float(s["fdr"]), n_filled=int(s["n_filled"]), n_losers=int(s["n_losers"]), fdr_by_year=by_year,
                      n_filled_by_year=n_by_year, publication_rate=float(m1.publication_rate(lg, dd)), diff=diff)


# ---------------------------------------------------------------------------------------------------------------- the seed mean
def _spread(values: Sequence[float], passes: Sequence[bool]) -> dict:
    v = np.asarray(values, float)
    fin = v[np.isfinite(v)]
    return dict(values=[float(x) for x in v], min=float(fin.min()) if len(fin) else float("nan"),
                max=float(fin.max()) if len(fin) else float("nan"),
                std=float(np.std(fin, ddof=1)) if len(fin) > 1 else float("nan"), passes=int(sum(bool(p) for p in passes)))


def seed_mean_go(runs: Sequence[RunSummary], invariants_passed: bool) -> dict:
    """M4_PREREG section 4 for one cell. Criteria 2-5 on the mean over the 5 runs; criterion 3 per calendar year on the mean over the runs
    that have a filled published trade that year (a year with none is not judged); a run with no filled trade at all makes criteria 2 and 5
    fail. Reported, NOT judged: each criterion's 5 values, min, max, sample standard deviation and passes out of 5 (a run alone: c3 on its
    own worst year), and the mean of the runs' own worst years. Fewer than 5 runs: status INCOMPLETE and no criterion 2-5 verdict."""
    if len(runs) > len(RUNS):
        raise ValueError(f"{len(runs)} runs for one cell; M4 has exactly {len(RUNS)}")
    worst = [max(r.fdr_by_year.values()) if r.fdr_by_year else float("nan") for r in runs]
    spread = {
        "c2": _spread([r.fdr for r in runs], [np.isfinite(r.fdr) and r.fdr <= FDR_LIMIT + TOL for r in runs]),
        "c3": _spread(worst, [np.isfinite(w) and w <= YEAR_FDR_LIMIT + TOL for w in worst]),
        "c4": _spread([r.publication_rate for r in runs], [np.isfinite(r.publication_rate) and r.publication_rate >= PUBLICATION_RATE - TOL
                                                           for r in runs]),
        "c5": _spread([r.diff for r in runs], [np.isfinite(r.diff) and r.diff >= 0 for r in runs]),
    }
    fin_w = [w for w in worst if np.isfinite(w)]
    out = dict(n_runs=len(runs), c1=bool(invariants_passed), spread=spread,
               worst_year_mean_reported=float(np.mean(fin_w)) if fin_w else float("nan"))
    if len(runs) < len(RUNS):
        return {**out, "status": "INCOMPLETE", "c2": None, "c3": None, "c4": None, "c5": None, "c2_value": float("nan"),
                "c3_year_means": {}, "c3_n_runs_by_year": {}, "c4_value": float("nan"), "c5_value": float("nan")}
    any_empty = any(r.n_filled == 0 for r in runs)
    c2_value = float(np.mean([r.fdr for r in runs])) if not any_empty else float("nan")
    c2 = (not any_empty) and bool(c2_value <= FDR_LIMIT + TOL)
    years = sorted(set().union(*[set(r.fdr_by_year) for r in runs]))
    year_means, n_by_year = {}, {}
    for y in years:
        vals = [r.fdr_by_year[y] for r in runs if y in r.fdr_by_year]
        year_means[y] = float(np.mean(vals))
        n_by_year[y] = len(vals)
    c3 = bool(all(v <= YEAR_FDR_LIMIT + TOL for v in year_means.values())) if year_means else None
    pubs = [r.publication_rate for r in runs]
    c4_value = float(np.mean(pubs))
    c4 = bool(np.isfinite(c4_value) and c4_value >= PUBLICATION_RATE - TOL)
    diffs = [r.diff for r in runs]
    c5_value = float(np.mean(diffs)) if not any_empty and all(np.isfinite(diffs)) else float("nan")
    c5 = bool(np.isfinite(c5_value) and c5_value >= 0)
    crit = dict(c2=c2, c3=c3, c4=c4, c5=c5)
    status = "GO" if out["c1"] and all(v is True for v in crit.values()) else "NO-GO"
    return {**out, **crit, "status": status, "c2_value": c2_value, "c3_year_means": year_means, "c3_n_runs_by_year": n_by_year,
            "c4_value": c4_value, "c5_value": c5_value}


def seed_mean_diff_bootstrap(pairs: Sequence[tuple], n_boot: int = N_BOOT, seed: int = BOOT_SEED, block_len: int = 1):
    """pairs = [(gated_log, ungated_log)] per run, judged weeks only. One draw = one set of moving-block picks over the union of all runs'
    gated and ungated weeks, applied to EVERY run; draw value = mean over the runs of (mean gated y_net - mean ungated y_net) on the
    picked weeks, filled published trades with a known outcome only. The week union is built as m1 builds it (first appearance, run by
    run, gated then ungated; sorted only when block_len > 1). A draw in which any run has no gated or no ungated trade is NaN.
    Returns (draws, n_dropped). With one run (or identical runs) this is m1.weekly_block_bootstrap_diff exactly."""
    rng = np.random.default_rng(seed)
    groups, weeks = [], []
    for g, u in pairs:
        a, b = m2._pub_filled(g), m2._pub_filled(u)
        ka, ga = m1._week_groups(a["y_net"], m1.weekly_ids(a))
        kb, gb = m1._week_groups(b["y_net"], m1.weekly_ids(b))
        groups.append((ga, gb))
        weeks += ka + kb
    union = list(dict.fromkeys(weeks))               # as m1: order of first appearance, sorted only for moving blocks (TESTER, round 1)
    if block_len > 1:
        union = sorted(union)
    empty = np.array([])
    out = np.empty(n_boot)
    for i in range(n_boot):
        pick = m1._block_pick(rng, len(union), block_len)
        vals = []
        for ga, gb in groups:
            ma = np.concatenate([ga.get(union[j], empty) for j in pick])
            mb = np.concatenate([gb.get(union[j], empty) for j in pick])
            vals.append((ma.mean() if len(ma) else np.nan) - (mb.mean() if len(mb) else np.nan))
        out[i] = float(np.mean(vals))
    return out, int((~np.isfinite(out)).sum())


# ---------------------------------------------------------------------------------------------------------------- report text
def report_header() -> str:
    """M4_PREREG section 1, which opens logs/m4_report.md."""
    return ("The 2016-onward judged window was seen in M1, M1b, M2, M3, the data-corrected M3 re-run and the no-fut_oi diagnostic. M4 is a "
            "re-test on the same window, and it was designed after those results were seen. A pass is weaker evidence than a pass on unseen "
            "data. No fresh test of the M4 model exists: the paper log's models use the old inputs, and the paper log is disabled.")


def report_footer() -> str:
    return ("Realised FDR is an empirical number, not a guarantee, and q = 0.30 is an engineering target. The GO/NO-GO is the owner's call; "
            "this report does not make it.")
