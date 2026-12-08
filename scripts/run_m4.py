"""
Milestone M4 driver (Stage 13M repeated with working inputs). Contract: docs/vanta/M4_PREREG.md (frozen), with docs/vanta/M3_PREREG.md for
every rule it does not restate. The M3 functions are reused by import; run_m3.py, vanta/m3.py and the M1/M2 code are not changed.

Fixed in code, NOT on the command line: data end and last decision date 2026-09-30, the 5 runs and their model seeds, folds (4 y train /
1 y validation / 1 y test), arms, q, every threshold, n_boot 2000 and the bootstrap seed. Nothing is read from an M1, M1b or M3 cache:
candidates, liquidity ranks, regime posteriors, hold labels and the M4 input panel are rebuilt under data/processed/m4/. Outputs go only to
data/processed/m4/ and logs/m4_report.md (a --mechanics-check: data/processed/m4_mechanics/ only).

Stages (each resumable; a finished output is skipped on re-run, --force rebuilds that stage's own files):
  --tune  --horizon H         fold 0's inner split only, M3 grid and rule, tuning seed 0, M4 inputs. Writes data/processed/m4/b1m4_tuned_h{H}.json.
                              LEAD copies it into vanta.m4.B1_M4_PARAMS_BY_HORIZON and commits it BEFORE --score. Changes no code.
  --score --horizon H         runs r = 0..4 (model seeds 5r..5r+4, each a 5-model mean), walk-forward out of sample; resumable per run.
                              Refused while the horizon's parameters are placeholders.
  --horizon H --impact {floor,zero}
                              all 5 runs through arms a, b, c and the ungated top 10 (each run's own); resumable per run.
  --report                    logs/m4_report.md (sections 4 to 6 of M4_PREREG.md), then STOP: the GO/NO-GO is the owner's.
  --mechanics-check           with --score / --impact / --report: LightGBM stand-in on decision dates 2020-2022, 1 y train, no validation,
                              MECHANICS_ files under data/processed/m4_mechanics/. NOT a result.

Usage:
    python -m scripts.run_m4 --tune --horizon 20
    python -m scripts.run_m4 --score --horizon 20
    python -m scripts.run_m4 --horizon 20 --impact floor
    python -m scripts.run_m4 --report

Realised FDR is an empirical number. q = 0.30 is an engineering target, not a guarantee.
"""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import hashlib
import inspect
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
from loguru import logger

import config
from pitstore.store import BLOCK_SPECS
from scripts import m4_inputs, run_baselines, run_m1, run_m1b, run_m2, run_m3
from vanta import baselines as bl
from vanta import m1, m2, m3, m4
from vanta import walkforward as wf
from vanta.labels import load_terminal_values

M4_NAME, MECH_NAME = "m4", "m4_mechanics"
CLIFF = run_m3.CLIFF
NO_LEVEL = run_m3.NO_LEVEL
LOG_ARMS = (*m4.ARMS, "ungated")
WINDOW_START = run_m1.WINDOW_START
TRAIN_YEARS, VAL_YEARS = 4, 1
MECH_START, MECH_END = pd.Timestamp("2020-01-01"), pd.Timestamp("2022-12-31")      # a mechanics check only
MECH_FIRST_YEAR, MECH_TRAIN_YEARS, MECH_VAL_YEARS = 2020, 1, 0
_STATE = {"mechanics": False}


def _logger(mechanics: bool) -> None:
    logger.remove()
    logger.add(sys.stdout, format="{time:HH:mm:ss} {message}")
    if not mechanics:
        config.LOG_DIR.mkdir(parents=True, exist_ok=True)
        logger.add(config.LOG_DIR / "run_m4.log", rotation="20 MB")
    else:
        out_dir(True).mkdir(parents=True, exist_ok=True)
        logger.add(out_dir(True) / "MECHANICS_run_m4.log", rotation="20 MB")


# ---------------------------------------------------------------------------------------------------------------- paths
def out_dir(mechanics: bool = False) -> Path:
    return config.PROCESSED_DATA_DIR / (MECH_NAME if mechanics else M4_NAME)


def _p(mechanics: bool) -> str:
    return "MECHANICS_" if mechanics else ""


def inputs_dir(mechanics: bool = False) -> Path:
    return out_dir(mechanics) / "inputs"


def features_dir(mechanics: bool = False) -> Path:
    return out_dir(mechanics) / "features"


def label_dir(h: int, mechanics: bool = False) -> Path:
    """Keyed on the hold-label code and the data cap, so a later edit or cap never reuses a chunk."""
    return out_dir(mechanics) / "labels_hold" / f"h{h}_cliff{CLIFF}_hold_{m3.hold_label_source_fp()}_end{m4.DATA_END.date()}"


def report_path(mechanics: bool = False) -> Path:
    return out_dir(True) / "MECHANICS_m4_report.md" if mechanics else config.LOG_DIR / "m4_report.md"


def tuned_path(h: int) -> Path:
    return out_dir() / f"b1m4_tuned_h{h}.json"


def score_stem(h: int, r: int, mechanics: bool = False) -> str:
    return f"{_p(mechanics)}b1m4_h{h}_r{r}"


def scored_path(h: int, r: int, mechanics: bool = False) -> Path:
    return out_dir(mechanics) / f"scored_{score_stem(h, r, mechanics)}.parquet"


def fold_report_path(h: int, r: int, mechanics: bool = False) -> Path:
    return out_dir(mechanics) / f"fold_report_{score_stem(h, r, mechanics)}.json"


def coverage_path(h: int, mechanics: bool = False) -> Path:
    return out_dir(mechanics) / f"{_p(mechanics)}inputs_coverage_h{h}.json"


def log_path(h: int, impact: str, r: int, arm: str, mechanics: bool = False) -> Path:
    return out_dir(mechanics) / f"{_p(mechanics)}log_h{h}_{impact}_r{r}_{arm}.parquet"


def meta_path(h: int, impact: str, r: int, mechanics: bool = False) -> Path:
    return out_dir(mechanics) / f"{_p(mechanics)}meta_h{h}_{impact}_r{r}.json"


@contextlib.contextmanager
def routed(mechanics: bool = False):
    """Point every M1/M1b cache global at m4[_mechanics]/inputs for the duration, then put them back. run_m1b.M1_DIR (scanned by
    liquidity_rank_frame for an OLDER liquidity_rank_* chosen by mtime: the R21-5 round 1 bug) points at an empty folder nothing writes, so
    that fallback can never fire: the rank is read from M4's own keyed file or computed."""
    saved = (run_m1b.M1B_DIR, run_m1b.M1_DIR, run_m1.M1_DIR, run_m1b.FORCE)
    d = inputs_dir(mechanics)
    no_fallback = d / "_no_m1_fallback"
    no_fallback.mkdir(parents=True, exist_ok=True)
    run_m1b.M1B_DIR, run_m1b.M1_DIR, run_m1.M1_DIR, run_m1b.FORCE = d, no_fallback, d, False
    try:
        yield d
    finally:
        run_m1b.M1B_DIR, run_m1b.M1_DIR, run_m1.M1_DIR, run_m1b.FORCE = saved


# ---------------------------------------------------------------------------------------------------------------- data hooks
def _sessions() -> pd.DatetimeIndex:
    """The session calendar capped at the M4 data end (M4_PREREG section 2.4)."""
    return run_m3.capped_sessions(m4.DATA_END)


def _decision_window(mechanics: bool, sessions) -> tuple:
    if mechanics:
        return MECH_START, min(MECH_END, sessions[-1])
    return pd.Timestamp(WINDOW_START), min(m4.DATA_END, sessions[-1])


def _candidates(sessions, mechanics: bool = False) -> pd.DataFrame:
    """Built with M1b's own builder and key into m4[_mechanics]/inputs (call inside routed()), or read back from there."""
    start, end = _decision_window(mechanics, sessions)
    dates = run_m1.weekly_dates(sessions, start, end)
    cf = run_m1b.M1B_DIR / f"candidates_cliff{CLIFF}_{dates.min().date()}_{dates.max().date()}_{run_m1b._candidate_key(dates, CLIFF)}.parquet"
    cands = run_m1b._read_or_none(cf)
    if cands is None:
        logger.info(f"building the candidate table into {cf.parent}")
        cands = run_m1b.build_candidates(dates, CLIFF)
        run_m1b._atomic_to_parquet(cands, cf)
    cands["decision_date"] = pd.to_datetime(cands["decision_date"]).astype("datetime64[ns]")
    return cands


def _labels(cands: pd.DataFrame, h: int, sessions) -> pd.DataFrame:
    """Hold-to-horizon labels (M3's simulator through run_m1b.build_labels, chunked and resumable) with the price bars capped at the data
    end, under label_dir. Impact is NOT applied here."""
    with run_m3.capped_bars(m4.DATA_END), run_m2._hold_labels():
        labels = run_m1b.build_labels(cands, h, NO_LEVEL, NO_LEVEL, label_dir(h, _STATE["mechanics"]), sessions, load_terminal_values())
    df = cands.merge(labels, on=["symbol", "decision_date"], how="left", validate="one_to_one").assign(horizon=h)
    df["fill_status"] = df["fill_status"].fillna("NO_DATA")
    for c in ("decision_date", "label_end_date", "entry_date"):
        df[c] = pd.to_datetime(df[c])
    return df


def _features_key(df: pd.DataFrame) -> str:
    code = hashlib.sha1(Path(m4_inputs.__file__).read_bytes())
    for o in (run_baselines.indicator_panel, run_baselines._cached_loader):
        code.update(inspect.getsource(o).encode())
    paths = [BLOCK_SPECS[b].path for b in m4_inputs.M4_BLOCKS if BLOCK_SPECS[b].path is not None]
    data = run_m1b._stat_fp(*paths, config.ADJUSTED_PRICES_DIR)
    req = hashlib.sha1(pd.util.hash_pandas_object(df[["decision_date", "symbol"]].sort_values(["decision_date", "symbol"]),
                                                  index=False).to_numpy().tobytes()).hexdigest()
    return run_m1._hash(code.hexdigest(), data, req, str(m4.DATA_END.date()))


def _features(df: pd.DataFrame, sessions, mechanics: bool = False) -> tuple[pd.DataFrame, list]:
    """The 37 M4 inputs (scripts.m4_inputs.build_m4_inputs, which refuses an input empty over the whole panel), cached under
    m4[_mechanics]/features by a key over the code, the data and the exact rows requested (so --force is not needed: any change is a new
    key)."""
    d = features_dir(mechanics)
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"features_{_features_key(df)}.parquet"
    got = run_m1b._read_or_none(f)
    if got is not None:
        return got, list(m4_inputs.M4_FEATURES)
    panel, cols = m4_inputs.build_m4_inputs(df, sessions)
    run_m1b._atomic_to_parquet(panel, f)
    return panel, list(cols)


def _folds(sessions, h: int, df: pd.DataFrame, mechanics: bool) -> list:
    if mechanics:
        folds = wf.make_folds(sessions, h, train_years=MECH_TRAIN_YEARS, val_years=MECH_VAL_YEARS, first_year=MECH_FIRST_YEAR,
                              include_val_in_fit=False)
    else:
        folds = wf.make_folds(sessions, h, train_years=TRAIN_YEARS, val_years=VAL_YEARS, first_year=int(df["decision_date"].min().year),
                              include_val_in_fit=False)
    if not folds:
        raise SystemExit("no complete fold in this window")
    return folds


# ---------------------------------------------------------------------------------------------------------------- tune
def run_tune(h: int, force: bool = False) -> None:
    _STATE["mechanics"] = False
    f = tuned_path(h)
    if f.exists() and not force:
        logger.info(f"{f.name} exists; skipping (--force to redo). Contents: {f.read_text()}")
        return
    out_dir().mkdir(parents=True, exist_ok=True)
    sessions = _sessions()
    with routed(False):
        cands = _candidates(sessions)
        f0 = _folds(sessions, h, cands, False)[0]
        d0 = cands[cands["decision_date"] < f0.test_start].reset_index(drop=True)          # fold 0's test year and later: never read
        logger.info(f"tune h={h}: fold 0 fit [{f0.train_start.date()}, {f0.val_start.date()}), evaluate [{f0.val_start.date()}, "
                    f"{f0.test_start.date()}), embargo {f0.embargo}; {len(d0):,} candidates before the test year")
        lab = run_m3._apply_impact(_labels(d0, h, sessions), "floor")
        panel, _ = _features(d0, sessions, mechanics=False)
    best = bl.choose_hyperparameters(m4.B1_M4_GRID, lambda p, seed: bl.b1_model_factory(**p)(seed), panel, lab, f0, sessions, seed=0)
    f.write_text(json.dumps({**bl.B1_PARAMS, **best}, indent=1))
    logger.info(f"B1 (M4 inputs, hold labels) tuned on fold {f0.fold_id} inner split: {best}; copy {f.name} into "
                f"vanta.m4.B1_M4_PARAMS_BY_HORIZON[{h}] and commit before any --score run")


# ---------------------------------------------------------------------------------------------------------------- score
def fit_fn_for_run(panel: pd.DataFrame, cols: list, h: int, r: int, mechanics: bool):
    """Run r's B1: the mean of 5 models with seeds 5r..5r+4 (tuned CatBoost; a mechanics check: the LightGBM stand-in)."""
    factory = run_baselines.mechanics_factory("b1") if mechanics else bl.b1_model_factory(**m4.m4_params(h))
    return bl.make_fit_fn(panel, cols, factory, seeds=m4.run_seeds(r), target="net")


def score_one_run(h: int, r: int, df: pd.DataFrame, panel: pd.DataFrame, cols: list, folds: list, sessions, mechanics: bool) -> pd.DataFrame:
    """Walk-forward out-of-sample scores of run r; writes its fold report and leak check. A flagged leak stops the run (exit 2)."""
    seeds = m4.run_seeds(r)
    labels = df[["symbol", "decision_date", "label_end_date", "y_net"]]
    result = wf.run_walkforward(folds, labels, sessions, fit_fn_for_run(panel, cols, h, r, mechanics), bl.make_score_fn(panel, cols))
    rep = bl.fold_report([dataclasses.replace(x, scored=x.scored.merge(df[["decision_date", "symbol", "fill_status"]],
                                                                         on=["decision_date", "symbol"], how="left")) for x in result.folds],
                         seeds=seeds)
    leak = wf.detect_leak(result, labels, horizon=h, step=run_baselines.STEP)
    stem_ = score_stem(h, r, mechanics)
    extra = [f"- run {r}: model seeds {list(seeds)}; B1 params {m4.m4_params(h) if not mechanics else 'LightGBM stand-in'}",
             f"- inputs ({len(cols)}): {', '.join(cols)}",
             f"- labels: HOLD-TO-HORIZON net, impact floor; data end {m4.DATA_END.date()}; candidates {len(df):,}"]
    banner = ("MECHANICS CHECK ONLY (LightGBM stand-in, 2020-2022): NOT a result." if mechanics else f"M4 B1 run {r}.")
    prefix = run_baselines.leak_prefix(leak)
    run_baselines.write_outputs(out_dir(mechanics), f"{prefix}{stem_}", banner, result, rep, leak, labels, df, h, extra)
    if prefix:
        logger.error(f"run {r}: LEAK CHECK FLAGGED ({leak.reasons}); outputs written with the {prefix} prefix; stopping")
        raise SystemExit(2)
    return result.scored.merge(df[["decision_date", "symbol", "fill_status"]], on=["decision_date", "symbol"], how="left")


def write_coverage(panel: pd.DataFrame, cols: list, folds: list, h: int, mechanics: bool) -> dict:
    """Reported, NOT judged (M4_PREREG section 5): share of non-missing values per input per fold test year, and the age in sessions of
    the delivery and F&O rows used (counts per age, missing counted apart)."""
    out = {"folds": []}
    dd = pd.to_datetime(panel["decision_date"])
    for f in folds:
        p = panel[(dd >= f.test_start) & (dd <= f.test_end)]
        ages = {}
        for b in ("delivery", "fno_oi"):
            c = f"{b}_age_sessions"
            if c in p:
                a = p[c]
                ages[b] = {"n_rows": int(len(a)), "n_missing": int(a.isna().sum()),
                           "by_age": {str(int(k)): int(v) for k, v in a.dropna().value_counts().sort_index().items()},
                           "median": float(a.median()) if a.notna().any() else float("nan")}
        out["folds"].append(dict(fold_id=f.fold_id, test_start=str(f.test_start.date()), test_end=str(f.test_end.date()), n_rows=int(len(p)),
                                 share_non_missing={c: (float(p[c].notna().mean()) if len(p) else float("nan")) for c in cols},
                                 ages=ages))
    coverage_path(h, mechanics).write_text(json.dumps(out, indent=1))
    return out


def run_score(h: int, force: bool = False, mechanics: bool = False) -> None:
    try:
        m4.require_tuned(h, mechanics)
    except ValueError as e:
        raise SystemExit(str(e)) from e
    _STATE["mechanics"] = mechanics
    todo = [r for r in m4.RUNS if force or not scored_path(h, r, mechanics).exists()]
    if not todo:
        logger.info(f"h={h}: all {len(m4.RUNS)} runs are scored; skipping (--force to redo)")
        return
    out_dir(mechanics).mkdir(parents=True, exist_ok=True)
    sessions = _sessions()
    with routed(mechanics):
        cands = _candidates(sessions, mechanics)
        df = run_m3._apply_impact(_labels(cands, h, sessions), "floor")
        folds = _folds(sessions, h, df, mechanics)
        panel, cols = _features(df, sessions, mechanics=mechanics)
    write_coverage(panel, cols, folds, h, mechanics)
    logger.info(f"score h={h}: {len(df):,} candidates, {len(folds)} folds, first test {folds[0].test_start.date()}; runs to do {todo}")
    for r in todo:
        t0 = time.time()
        scored = score_one_run(h, r, df, panel, cols, folds, sessions, mechanics)
        run_m1b._atomic_to_parquet(scored, scored_path(h, r, mechanics))           # its presence marks a finished run
        logger.info(f"h={h} run {r} (seeds {list(m4.run_seeds(r))}): scored in {(time.time() - t0) / 60:.1f} min")


# ---------------------------------------------------------------------------------------------------------------- cells
def _fingerprint(files, extra) -> str:
    hsh = hashlib.sha1()
    for f in files:
        st = Path(f).stat()
        hsh.update(f"{Path(f).name}|{st.st_size}|{st.st_mtime_ns}".encode())
    for mod in (m2, m3, m4):
        hsh.update(Path(mod.__file__).read_bytes())
    hsh.update(Path(__file__).read_bytes())
    hsh.update(repr(extra).encode())
    return hsh.hexdigest()[:10]


def _load_scores(h: int, r: int, mechanics: bool, end) -> pd.DataFrame:
    s = pd.read_parquet(scored_path(h, r, mechanics), columns=["decision_date", "symbol", "score"]).rename(columns={"score": "b1"})
    s["decision_date"] = pd.to_datetime(s["decision_date"]).astype("datetime64[ns]")
    if s.duplicated(["decision_date", "symbol"]).any():
        raise SystemExit(f"{scored_path(h, r, mechanics)} holds duplicate (decision_date, symbol) rows; refusing to pick one")
    return s[s["decision_date"] <= end]


def run_cell(h: int, impact: str, force: bool = False, mechanics: bool = False) -> None:
    """All 5 runs of one horizon x impact through arms a, b, c and each run's own ungated top 10. Refused unless every run is scored."""
    if impact not in m4.IMPACTS:
        raise SystemExit(f"impact must be one of {m4.IMPACTS}")
    missing = [r for r in m4.RUNS if not scored_path(h, r, mechanics).exists()]
    if missing:
        raise SystemExit(f"h={h}: run {', run '.join(map(str, missing))} not scored; run `python -m scripts.run_m4 --score --horizon {h}` first")
    _STATE["mechanics"] = mechanics
    sessions = _sessions()
    end = _decision_window(mechanics, sessions)[1]
    fps = {r: _fingerprint([scored_path(h, r, mechanics)], (h, impact, r, str(end.date()), mechanics, m3.hold_label_source_fp()))
           for r in m4.RUNS}
    todo = [r for r in m4.RUNS if force or not run_m2.cell_is_current(meta_path(h, impact, r, mechanics),
                                                                        [log_path(h, impact, r, a, mechanics) for a in LOG_ARMS], fps[r])]
    if not todo:
        logger.info(f"h{h}_{impact}: all runs current; skipping")
        return
    with routed(mechanics):
        cands = _candidates(sessions, mechanics)
        lab = _labels(cands, h, sessions)
        df0 = run_m3._apply_impact(lab[lab["decision_date"] <= end].reset_index(drop=True), impact)
        df0["matured_at"] = m1.matured_at(df0["label_end_date"], sessions)
        post = run_m1b.regime_posterior(h, 2015, end.year, end)
        df0 = run_m1b.attach_regime(df0, post)
    for r in todo:
        t0 = time.time()
        df, n_unscored = run_m2.attach_scores(df0.copy(), _load_scores(h, r, mechanics, end))
        n_nan = int((~np.isfinite(df["b1"].to_numpy(float))).sum())
        weeks = pd.DatetimeIndex(sorted(df[np.isfinite(df["b1"].to_numpy(float))]["decision_date"].unique()))
        win = m2.judged_window(df.assign(score=df["b1"]), m1.OOS_START)
        logs = m2.run_m2_arms(df, weeks)
        extra = df[["decision_date", "symbol", "entry_date", "label_end_date"]]
        meta = dict(horizon=h, impact=impact, run=r, seeds=list(m4.run_seeds(r)), mechanics=mechanics, end=end, n_rows=len(df),
                    n_scored_weeks=len(weeks), scored_weeks=[d.date().isoformat() for d in weeks], first_scored_week=win["first_scored_week"],
                    first_judged_week=win["first_judged_week"], fingerprint=fps[r], judged=m4.is_judged(impact, h),
                    n_unscored_candidates=n_unscored, n_nan_score_candidates=n_nan, fill_status=df["fill_status"].value_counts().to_dict(),
                    b1_params=m4.m4_params(h), counts={}, judged_counts={})
        for arm in LOG_ARMS:
            lg = logs[arm].merge(extra, on=["decision_date", "symbol"], how="left")
            lg.assign(arm=arm).to_parquet(log_path(h, impact, r, arm, mechanics))
            if arm != "ungated" and len(lg):
                meta["counts"][arm] = m2.arm_counts(lg)
                if pd.notna(win["first_judged_week"]):
                    meta["judged_counts"][arm] = m2.arm_counts(m2.split_judged(lg, win["first_judged_week"])["judged"])
        meta_path(h, impact, r, mechanics).write_text(json.dumps(run_m2._json(meta), indent=1))       # last: marks the run done
        logger.info(f"h{h}_{impact} run {r}: done in {(time.time() - t0) / 60:.1f} min")


# ---------------------------------------------------------------------------------------------------------------- report
def _load_run(h: int, impact: str, r: int, mechanics: bool):
    mf = meta_path(h, impact, r, mechanics)
    if not mf.exists() or not all(log_path(h, impact, r, a, mechanics).exists() for a in LOG_ARMS):
        return None
    meta = json.loads(mf.read_text())
    logs = {}
    for arm in LOG_ARMS:
        lg = pd.read_parquet(log_path(h, impact, r, arm, mechanics))
        for c in ("decision_date", "entry_date", "label_end_date"):
            if c in lg:
                lg[c] = pd.to_datetime(lg[c])
        logs[arm] = lg
    return meta, logs


def cell_state(runs: dict) -> tuple[str, str]:
    """('ok', '') when all 5 runs are present and judge the same weeks; ('INCOMPLETE', why) or ('REFUSED', why) otherwise."""
    have = [r for r in m4.RUNS if runs.get(r) is not None]
    if len(have) < len(m4.RUNS):
        return "INCOMPLETE", f"{len(have)} of {len(m4.RUNS)} runs"
    firsts = {runs[r][0].get("first_judged_week") for r in have}
    weeks = {tuple(runs[r][0]["scored_weeks"]) for r in have}
    if len(firsts) > 1 or len(weeks) > 1:
        return "REFUSED", f"the runs judge different weeks (first judged weeks {sorted(str(x) for x in firsts)})"
    if not next(iter(firsts)):
        return "REFUSED", "no judged week in this window"
    return "ok", ""


def evaluate_cell(runs: dict, h: int, impact: str, invariants_passed: bool, n_boot: int) -> dict:
    """Per arm: run summaries, seed_mean_go, and the same-weeks bootstrap of criterion 5's mean difference."""
    state, why = cell_state(runs)
    out = {"state": state, "why": why, "arms": {}}
    if state == "REFUSED":
        return out
    have = [r for r in m4.RUNS if runs.get(r) is not None]
    for arm in m4.ARMS:
        if state == "INCOMPLETE":
            sums = []
            for r in have:
                meta, logs = runs[r]
                if meta.get("first_judged_week"):
                    sums.append(m4.run_summary(logs[arm], logs["ungated"], pd.to_datetime(meta["scored_weeks"]), meta["first_judged_week"]))
            out["arms"][arm] = dict(go=m4.seed_mean_go(sums, invariants_passed), boot=None)
            continue
        f = pd.Timestamp(runs[have[0]][0]["first_judged_week"])
        dd = pd.to_datetime(runs[have[0]][0]["scored_weeks"])
        sums, pairs = [], []
        for r in m4.RUNS:
            logs = runs[r][1]
            sums.append(m4.run_summary(logs[arm], logs["ungated"], dd, f))
            pairs.append((logs[arm][logs[arm]["decision_date"] >= f], logs["ungated"][logs["ungated"]["decision_date"] >= f]))
        draws, n_drop = m4.seed_mean_diff_bootstrap(pairs, n_boot=n_boot, seed=m4.BOOT_SEED, block_len=m2.nw_lag_weeks(h))
        fin = draws[np.isfinite(draws)]
        ci = m1.bootstrap_ci(fin) if len(fin) else (float("nan"), float("nan"))
        out["arms"][arm] = dict(go=m4.seed_mean_go(sums, invariants_passed), boot=dict(ci95=ci, n_boot=n_boot, n_dropped=n_drop),
                                first_judged_week=f, summaries=sums)
    return out


def _fmt(x, p=3):
    return run_m2._fmt(x, p)


def _tf(x):
    return run_m2._tf(x)


def _status(ev: dict, arm: str, judged: bool) -> str:
    if ev["state"] != "ok":
        return f"{ev['state']} ({ev['why']})"
    st = ev["arms"][arm]["go"]["status"]
    return st if judged else f"NOT JUDGED (would be {st})"


def _go_lines(evals: dict, judged: bool) -> list[str]:
    L = ["| impact | arm | h | c1 inv | c2 mean FDR<=0.35 | mean FDR | c3 every year's mean<=0.5 | worst year's mean | c4 mean pub>=20% | "
         "mean pub | c5 mean diff>=0 | mean diff (95% CI, same weeks) | " + ("verdict |" if judged else "status |"),
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for (h, imp), ev in sorted(evals.items(), key=lambda kv: (kv[0][1] != "floor", kv[0][0])):
        if m4.is_judged(imp, h) != judged:
            continue
        for arm in m4.ARMS:
            if ev["state"] == "REFUSED" or arm not in ev["arms"]:
                L.append(f"| {imp} | {arm} | {h} | | | | | | | | | | {_status(ev, arm, judged)} |")
                continue
            g, b = ev["arms"][arm]["go"], ev["arms"][arm]["boot"]
            ym = g["c3_year_means"]
            worst = max(ym.values()) if ym else float("nan")
            ci = f" ({_fmt(b['ci95'][0], 4)}, {_fmt(b['ci95'][1], 4)})" if b else ""
            L.append(f"| {imp} | {arm} | {h} | {_tf(g['c1'])} | {_tf(g['c2'])} | {_fmt(g['c2_value'])} | {_tf(g['c3'])} | {_fmt(worst)} | "
                     f"{_tf(g['c4'])} | {_fmt(g['c4_value'])} | {_tf(g['c5'])} | {_fmt(g['c5_value'], 4)}{ci} | {_status(ev, arm, judged)} |")
    return L


def _spread_lines(evals: dict) -> list[str]:
    L = ["| impact | arm | h | criterion | run 0 | run 1 | run 2 | run 3 | run 4 | min | max | std | passes alone (of 5) |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    names = {"c2": "c2 FDR", "c3": "c3 the run's own worst year", "c4": "c4 publication rate", "c5": "c5 net diff"}
    for (h, imp), ev in sorted(evals.items(), key=lambda kv: (kv[0][1] != "floor", kv[0][0])):
        for arm, a in ev["arms"].items():
            for c, s in a["go"]["spread"].items():
                vals = [_fmt(v, 4) for v in s["values"]] + [""] * (5 - len(s["values"]))
                L.append(f"| {imp} | {arm} | {h} | {names[c]} | {' | '.join(vals)} | {_fmt(s['min'], 4)} | {_fmt(s['max'], 4)} | "
                         f"{_fmt(s['std'], 4)} | {s['passes']} |")
    return L


def _m3_rows(path: Path):
    return pd.read_csv(path) if path.exists() else None


def m3_comparison_lines(evals: dict) -> list[str]:
    """M3 original, M3 data-corrected and M4 (seed mean) per cell; the M3 tables are only read."""
    L = ["## M3 original, M3 data-corrected and M4 (seed mean), reported, NOT judged", "",
         "**Warning:** the M3 figures are single runs (seeds 0-4, one 5-model mean). Differences within the M4 seed spread are not evidence "
         "of a real change.", ""]
    orig = _m3_rows(config.PROCESSED_DATA_DIR / "m3" / "m3_go_table.csv")
    fix = _m3_rows(config.PROCESSED_DATA_DIR / "m3_datafix" / "m3_go_table.csv")
    if orig is None:
        L.append("- M3 original table data/processed/m3/m3_go_table.csv not found")
    if fix is None:
        L.append("- M3 data-corrected table data/processed/m3_datafix/m3_go_table.csv not found")
    L += ["", "| impact | arm | h | c2 FDR M3 / datafix / M4 mean (M4 min..max) | c4 pub M3 / datafix / M4 | c5 diff M3 / datafix / M4 | "
          "GO M3 / datafix / M4 |", "|---|---|---|---|---|---|---|"]

    def find(t, imp, arm, h):
        if t is None:
            return None
        m = t[(t["impact"] == imp) & (t["arm"] == arm) & (t["horizon"] == h)]
        return m.iloc[0] if len(m) else None

    for (h, imp), ev in sorted(evals.items(), key=lambda kv: (kv[0][1] != "floor", kv[0][0])):
        for arm in m4.ARMS:
            o, f = find(orig, imp, arm, h), find(fix, imp, arm, h)
            a = ev["arms"].get(arm)
            g = a["go"] if a else None

            def m3v(col, p=3):
                return " / ".join(_fmt(r[col], p) if r is not None else "n/a" for r in (o, f))
            m4c2 = f"{_fmt(g['c2_value'])} ({_fmt(g['spread']['c2']['min'])}..{_fmt(g['spread']['c2']['max'])})" if g else "not run"
            m4c4 = _fmt(g["c4_value"]) if g else "not run"
            m4c5 = _fmt(g["c5_value"], 4) if g else "not run"
            go = " / ".join(_tf(r["go_all"]) if r is not None else "n/a" for r in (o, f))
            L.append(f"| {imp} | {arm} | {h} | {m3v('c2_fdr')} / {m4c2} | {m3v('c4_publication_rate')} / {m4c4} | "
                     f"{m3v('c5_diff', 4)} / {m4c5} | {go} / {_status(ev, arm, m4.is_judged(imp, h))} |")
    return L + [""]


def coverage_lines(mechanics: bool) -> list[str]:
    L = ["## Input coverage per fold and delivery / F&O row ages (reported, NOT judged)", ""]
    for h in m4.ALL_HORIZONS:
        p = coverage_path(h, mechanics)
        if not p.exists():
            L.append(f"- h={h}: {p.name} not found (score not run)")
            continue
        cov = json.loads(p.read_text())
        L += [f"### h = {h}", "", "Input coverage (share of candidate rows with a value) per fold test year; inputs below 100% listed:", ""]
        for fo in cov["folds"]:
            low = {c: v for c, v in fo["share_non_missing"].items() if not (v >= 1.0)}
            L.append(f"- fold {fo['fold_id']} test {fo['test_start']}..{fo['test_end']} ({fo['n_rows']:,} rows): "
                     + (", ".join(f"{c} {_fmt(v)}" for c, v in low.items()) if low else "every input 100%"))
        L += ["", "Delivery and F&O row ages in sessions (rows used per fold; missing = no row within 5 sessions):", ""]
        for fo in cov["folds"]:
            for b, a in fo["ages"].items():
                L.append(f"- fold {fo['fold_id']} {b}: median {_fmt(a['median'], 1)}, by age {a['by_age']}, missing {a['n_missing']} of {a['n_rows']}")
        L.append("")
    return L


def report(n_boot: int = m4.N_BOOT, invariants: tuple[bool, str] | None = None, mechanics: bool = False) -> str:
    inv_ok, inv_line = invariants if invariants is not None else run_m2.run_invariants()
    evals, cells = {}, {}
    for h in m4.ALL_HORIZONS:
        for imp in m4.IMPACTS:
            runs = {r: _load_run(h, imp, r, mechanics) for r in m4.RUNS}
            if all(v is None for v in runs.values()):
                continue
            cells[(h, imp)] = runs
            evals[(h, imp)] = evaluate_cell(runs, h, imp, inv_ok, n_boot)
    L = ["# M4 report (Stage 13M repeated with working inputs): the VANTA gate on the 37 scale-free inputs, 5 runs per cell", ""]
    if mechanics:
        L += ["**MECHANICS CHECK ONLY (LightGBM stand-in, decision dates 2020-2022): NOT a result.**", ""]
    L += [m4.report_header(), "",
          f"Contract: docs/vanta/M4_PREREG.md (frozen), with docs/vanta/M3_PREREG.md for every rule it does not restate. Data end "
          f"{m4.DATA_END.date()}. Runs r = 0..4, each the mean of 5 CatBoost models with seeds 5r..5r+4 (run 0 = M3's seeds). JUDGED: arms "
          "a, b, c at h = 20 and h = 60, floor run. REPORTED, NOT JUDGED: h = 5 and every zero-impact run. "
          f"q = {m4.Q}, tau = {m4.TAU_WEEKS} weeks, ESS floor {m4.ESS_FLOOR}, cap {m4.CAP}, calibration window {m4.WINDOW_WEEKS} weeks.", "",
          f"Criterion 1 (invariants N1-N13): {'PASS' if inv_ok else 'FAIL'} ({inv_line}).", "",
          "Criteria 2-5 are judged on the mean over the 5 runs: 2 the mean of the runs' realised FDR over the judged window; 3 for every "
          "calendar year, the mean over the runs of that year's FDR (a run with no filled published trade that year is left out; a year in "
          "which no run published is not judged); 4 the mean publication rate; 5 the mean of (net per published signal minus the ungated top "
          "10's). A run with no filled published trade at all fails criteria 2 and 5. A cell with fewer than 5 runs is marked incomplete and gets no verdict.", ""]
    missing = [f"h{h} {i}" for h in m4.JUDGED_HORIZONS for i in ("floor",) if (h, i) not in evals or evals[(h, i)]["state"] != "ok"]
    if missing:
        L += [f"**INCOMPLETE: judged cells without a complete, consistent set of 5 runs: {', '.join(missing)}.**", ""]
    L += ["## Evaluation window", ""]
    for (h, imp), runs in sorted(cells.items()):
        metas = [runs[r][0] for r in m4.RUNS if runs[r] is not None]
        fj = sorted({str(m.get("first_judged_week")) for m in metas})
        L.append(f"- h={h} {imp}: {len(metas)} of 5 runs; first judged week {', '.join(fj)}; {metas[0]['n_scored_weeks'] if metas else 0} "
                 "scored weeks" + ("" if evals[(h, imp)]["state"] == "ok" else f"; {evals[(h, imp)]['state']}: {evals[(h, imp)]['why']}"))
    L += ["", "## GO table: JUDGED cells, on the mean over the 5 runs (floor run; h = 20 and h = 60)", ""]
    L += _go_lines(evals, True)
    L += ["", "No multiplicity correction across arms and horizons. The 95% interval is a weekly moving-block bootstrap (blocks of ceil(h/5) "
          f"weeks, {n_boot} draws, seed {m4.BOOT_SEED}); each draw uses the same weeks for all 5 runs. It is reported; criterion 5 is judged "
          "on the mean difference.", "", "## NOT JUDGED: h = 5 and the zero-impact runs (same columns, no GO decision)", ""]
    L += _go_lines(evals, False)
    L += ["", "## Criterion 3 per year: the mean over the runs of each year's FDR (judged weeks)", ""]
    for (h, imp), ev in sorted(evals.items()):
        for arm, a in ev["arms"].items():
            g = a["go"]
            if g["c3_year_means"]:
                L.append(f"- h={h} {imp} arm {arm}: " + ", ".join(f"{y} {_fmt(v)} ({g['c3_n_runs_by_year'][y]} runs)"
                                                                  for y, v in g["c3_year_means"].items()))
    L += ["", "## Seed spread (reported, NOT judged)", "",
          "All 5 values, minimum, maximum, sample standard deviation (std) and how many runs would pass alone (c3: the run's own worst year). "
          "No run is dropped, replaced or added.", ""]
    L += _spread_lines(evals)
    L += ["", "Mean over the runs of each run's own worst year (stricter than criterion 3; reported, NOT judged):", ""]
    for (h, imp), ev in sorted(evals.items()):
        for arm, a in ev["arms"].items():
            L.append(f"- h={h} {imp} arm {arm}: {_fmt(a['go']['worst_year_mean_reported'])}")
    L += ["", "## Criterion 5 bootstrap (reported)", "", "| impact | arm | h | mean diff | 95% CI | draws | dropped draws |", "|---|---|---|---|---|---|---|"]
    for (h, imp), ev in sorted(evals.items()):
        for arm, a in ev["arms"].items():
            b = a["boot"]
            if b:
                L.append(f"| {imp} | {arm} | {h} | {_fmt(a['go']['c5_value'], 4)} | ({_fmt(b['ci95'][0], 4)}, {_fmt(b['ci95'][1], 4)}) | "
                         f"{b['n_boot']} | {b['n_dropped']} |")
    L += [""] + coverage_lines(mechanics)
    L += per_run_lines(cells, evals, mechanics)
    L += m3_comparison_lines(evals)
    L += [m4.report_footer()]
    rows = []
    for (h, imp), ev in evals.items():
        for arm, a in ev["arms"].items():
            g = a["go"]
            rows.append(dict(impact=imp, arm=arm, horizon=h, judged=m4.is_judged(imp, h), state=ev["state"], status=g["status"],
                             c1=g["c1"], c2=g["c2"], c3=g["c3"], c4=g["c4"], c5=g["c5"], c2_mean_fdr=g["c2_value"], c4_mean_pub=g["c4_value"],
                             c5_mean_diff=g["c5_value"], worst_year_mean_reported=g["worst_year_mean_reported"]))
    out_dir(mechanics).mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(out_dir(mechanics) / f"{_p(mechanics)}m4_go_table.csv", index=False)
    return "\n".join(L) + "\n"


def _nifty(mechanics: bool) -> pd.Series:
    """Nifty 50 closes (run_m1b's loader; its cache lands in m4[_mechanics]/inputs)."""
    with routed(mechanics):
        return run_m1b.load_nifty50_close()


def per_run_lines(cells: dict, evals: dict, mechanics: bool) -> list[str]:
    """M3_PREREG section 7 items, per run and as the seed mean (reported, NOT judged)."""
    L = ["## Per-year FDR and net per published signal, seed mean, every arm and the ungated top 10 (floor run, judged weeks; NOT JUDGED)", ""]
    for (h, imp), runs in sorted(cells.items()):
        ev = evals[(h, imp)]
        if imp != "floor" or ev["state"] != "ok":
            continue
        f = pd.Timestamp(runs[0][0]["first_judged_week"])
        L.append(f"### h = {h}")
        for arm in LOG_ARMS:
            yts = [m3.year_table(runs[r][1][arm][runs[r][1][arm]["decision_date"] >= f]).set_index("year") for r in m4.RUNS]
            years = sorted(set().union(*[set(t.index) for t in yts]))
            parts = []
            for y in years:
                fd = [t.loc[y, "fdr"] for t in yts if y in t.index]
                nt = [t.loc[y, "net_per_signal"] for t in yts if y in t.index]
                parts.append(f"{y} FDR {_fmt(np.mean(fd))} net {_fmt(np.mean(nt), 4)} ({len(fd)} runs)")
            L.append(f"- {arm}: " + ("; ".join(parts) if parts else "no filled trade"))
        L.append("")
    L += ["## Counts per run (judged weeks): age-only fallback, abstention, NO_FILL / NO_DATA, unscored", ""]
    for (h, imp), runs in sorted(cells.items()):
        for r in m4.RUNS:
            if runs[r] is None:
                continue
            meta = runs[r][0]
            jc = {arm: {k: meta["judged_counts"][arm].get(k) for k in ("n_weeks", "n_age_only_fallback_weeks", "n_abstain_weeks")}
                  for arm in meta.get("judged_counts", {})}
            L.append(f"- h={h} {imp} run {r}: {jc}; fill_status {meta.get('fill_status')}; unscored {meta.get('n_unscored_candidates')}, "
                     f"NaN score {meta.get('n_nan_score_candidates')}")
    L += ["", "## B1 rank IC and net per published signal per fold, per run (reported)", ""]
    for h in m4.ALL_HORIZONS:
        for r in m4.RUNS:
            fr = fold_report_path(h, r, mechanics)
            if not fr.exists():
                continue
            parts = [f"fold {x['fold_id']} IC {_fmt(x['rank_ic'], 4)} net {_fmt(x['net_per_signal'], 4)}" for x in json.loads(fr.read_text())]
            L.append(f"- h={h} run {r}: " + "; ".join(parts))
    L += ["", "## Against the Nifty 50, seed mean (floor run, judged weeks; NOT JUDGED)", ""]
    try:
        nifty = _nifty(mechanics)
    except Exception as e:                                              # noqa: BLE001 - a missing index must not hide the rest
        L.append(f"- Nifty 50 closes unavailable ({type(e).__name__}: {e}); not produced")
        return L + [""]
    for (h, imp), runs in sorted(cells.items()):
        if imp != "floor" or evals[(h, imp)]["state"] != "ok":
            continue
        f = pd.Timestamp(runs[0][0]["first_judged_week"])
        dd = pd.to_datetime(runs[0][0]["scored_weeks"])
        dd = dd[dd >= f]
        for arm in LOG_ARMS:
            vals = [m2.diagnostics_13b(runs[r][1][arm][runs[r][1][arm]["decision_date"] >= f], nifty, dd) for r in m4.RUNS]
            fdr = [v["fdr_vs_index"]["fdr"] for v in vals]
            corr = [v["fdp_vs_market"]["corr"] for v in vals]
            L.append(f"- h={h} {arm}: FDR vs Nifty 50, seed mean {_fmt(np.nanmean(fdr) if np.isfinite(fdr).any() else float('nan'))} "
                     f"(runs {', '.join(_fmt(x) for x in fdr)}); corr(weekly FDP, market), seed mean "
                     f"{_fmt(np.nanmean(corr) if np.isfinite(corr).any() else float('nan'))}")
    return L + [""]


# ---------------------------------------------------------------------------------------------------------------- main
def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--horizon", type=int, choices=list(m4.ALL_HORIZONS), help="5 (NOT JUDGED), 20 or 60 (judged on the floor run)")
    ap.add_argument("--impact", choices=list(m4.IMPACTS), help="floor = the judged run; zero = reported")
    ap.add_argument("--tune", action="store_true", help="fold 0's inner split only; writes data/processed/m4/b1m4_tuned_h{H}.json")
    ap.add_argument("--score", action="store_true", help="all 5 runs, resumable per run (refused while parameters are placeholders)")
    ap.add_argument("--report", action="store_true", help="logs/m4_report.md from the saved cells, then stop")
    ap.add_argument("--force", action="store_true", help="rebuild this stage's own outputs")
    ap.add_argument("--mechanics-check", action="store_true", help="LightGBM stand-in, 2020-2022, data/processed/m4_mechanics/: NOT a result")
    return ap


def main(argv=None) -> None:
    a = build_parser().parse_args(argv)
    mech = a.mechanics_check
    if sum(map(bool, (a.tune, a.score, a.report, a.impact))) != 1:
        raise SystemExit("give exactly one stage: --tune, --score, --impact or --report")
    if a.tune and mech:
        raise SystemExit("--mechanics-check cannot be combined with --tune: the tuned parameters are CatBoost's")
    if (a.tune or a.score or a.impact) and a.horizon is None:
        raise SystemExit("--horizon is required")
    if a.score:
        try:
            m4.require_tuned(a.horizon, mech)                   # before any data is read or any directory is made
        except ValueError as e:
            raise SystemExit(str(e)) from e
    _logger(mech)
    if a.report:
        text = report(mechanics=mech)
        p = report_path(mech)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        logger.info(f"wrote {p}")
        return
    if a.tune:
        run_tune(a.horizon, a.force)
    elif a.score:
        run_score(a.horizon, a.force, mech)
    else:
        run_cell(a.horizon, a.impact, a.force, mech)


if __name__ == "__main__":
    main()
