"""R24-2: rehearsal of the forward log on real data, with a fixed clock, in a folder that can never be the real log.

    python -m scripts.rehearse_forward_log [--out-base DIR] [--weeks 4] [--window-start 2026-09-01] [--window-end 2026-10-31]
                                           [--calibration-from 2026-01-02] [--calibration-to 2026-02-01] [--check-determinism]

Everything goes through `run_forward_log.main(argv, clock=..., provider=...)` in-process, with `--root` set to a new timestamped subfolder of
config.FORWARD_LOG_REHEARSAL_DIR. The real CodeGuard stays on (main's default): there is no flag that disables it and no argument that names the
real root. The M4Provider is built here with its caches in <sub>/work (its own default would be the real log folder).

Steps, in order, each with exit code, wall time and peak RSS in <sub>/rehearsal_report.md: fit-models, calibrate, mature-calibration, go-live,
decide (one per chosen week, clock = T 20:00 IST), mature, recheck, interim, verify-chain. A failing step stops the run.
Known: fit-models (m4_training) uses M4's own candidate, label and feature builders, which keep their content-keyed caches under the M4 and
M1B folders; that is inside run_forward_log.m4_training and is not changed here."""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
from loguru import logger

import config
from data.ist_clock import now_ist
from scripts import run_forward_log as rfl
from vanta import forward_log as fl

IST = fl.IST
EXIT_OK, EXIT_STEP_FAILED, EXIT_REFUSED = 0, 1, 2


class RehearsalRefused(Exception):
    """The rehearsal folder is unsafe (the real log, inside it, containing it, or already used). Nothing was written."""


class FixedClock:
    """A callable clock that always returns the same instant (IST)."""

    def __init__(self, dt: datetime):
        self.dt = dt if dt.tzinfo else dt.replace(tzinfo=IST)

    def __call__(self) -> datetime:
        return self.dt


class ClockView:
    """The provider as seen at a step's clock (R24-5, rehearsal only). A rehearsal decides PAST weeks while the real files on disk run on to today, which
    the live guard in fl.decide ("prices after T are on disk") correctly refuses. The view answers last_price_date() with the last session on or before the
    clock's date and delegates everything else unchanged. The live code is untouched; the report says the guard is masked here."""

    def __init__(self, provider, clock):
        self._provider = provider
        self._clock = clock

    def last_price_date(self) -> pd.Timestamp:
        day = pd.Timestamp(self._clock().date())
        sessions = pd.DatetimeIndex(self._provider.sessions())
        before = sessions[sessions <= day]
        return pd.Timestamp(before[-1]).normalize() if len(before) else pd.Timestamp("1900-01-01")      # no session yet: decide refuses it as stale

    def require_refresh(self, day=None, at_least: bool = False, **kw) -> list:
        """A past week has no record of its own: an intact, guarded record for that day OR LATER is accepted here, and only here."""
        gate = getattr(self._provider, "require_refresh", None)
        return gate(day, True, **kw) if gate else []

    def __getattr__(self, name):
        return getattr(self._provider, name)


def at(day, hhmm: str) -> FixedClock:
    d = pd.Timestamp(day)
    h, m = (int(x) for x in hhmm.split(":"))
    return FixedClock(datetime(d.year, d.month, d.day, h, m, 0, tzinfo=IST))


# ---------------------------------------------------------------------------------------------------------------- the folder
def _related(a: Path, b: Path) -> bool:
    for x, y in ((a, b), (b, a)):
        try:
            x.relative_to(y)
            return True
        except ValueError:
            pass
    return False


def prepare_folder(base, *, real_root=None, stamp: str) -> Path:
    """The new timestamped subfolder, after the safety checks. Writes nothing when it refuses. Resolved paths, so symlinks and `..` count."""
    real = Path(real_root if real_root is not None else config.FORWARD_LOG_DIR).resolve()
    base = Path(base).resolve()
    if base == real or _related(base, real):
        raise RehearsalRefused(f"{base} is, is inside, or contains the real forward log {real}; a rehearsal never touches it")
    if (base / "chain.jsonl").exists():
        raise RehearsalRefused(f"{base} already holds a chain; each rehearsal uses a fresh subfolder of an empty base")
    sub = base / stamp
    if sub.resolve() == real or _related(sub.resolve(), real):
        raise RehearsalRefused(f"{sub} is related to the real forward log {real}")
    if sub.exists():
        raise RehearsalRefused(f"{sub} already exists; leftovers are never reused or deleted")
    sub.mkdir(parents=True)
    return sub


# ---------------------------------------------------------------------------------------------------------------- choosing the weeks
def week_ends(sessions, start, end) -> list[tuple]:
    """(T, next session, [weekdays between them that are not sessions]) for every week-end session T in [start, end]."""
    s = pd.DatetimeIndex(sessions).sort_values()
    out = []
    for a, b in zip(s[:-1], s[1:]):
        if a < pd.Timestamp(start) or a > pd.Timestamp(end):
            continue
        if fl._week_key(a) != fl._week_key(b):
            gap = [d for d in pd.bdate_range(a + pd.Timedelta(days=1), b - pd.Timedelta(days=1))]
            out.append((pd.Timestamp(a), pd.Timestamp(b), gap))
    return out


def choose_weeks(sessions, start, end, n: int) -> tuple[list[tuple], bool]:
    """n consecutive week ends, the first window that has a holiday between a week end and its next session. (weeks, crosses_holiday); when no
    window crosses one, the first n weeks and False."""
    ends = week_ends(sessions, start, end)
    if len(ends) < n:
        raise RehearsalRefused(f"only {len(ends)} week-end sessions between {start} and {end}; {n} are needed")
    for i in range(len(ends) - n + 1):
        win = ends[i:i + n]
        if any(w[2] for w in win):
            return win, True
    return ends[:n], False


def go_live_date(sessions, first_T) -> pd.Timestamp:
    """The first session of the week of the first decision date."""
    s = pd.DatetimeIndex(sessions)
    monday = pd.Timestamp(first_T).normalize() - pd.Timedelta(days=pd.Timestamp(first_T).weekday())
    return pd.Timestamp(s[s >= monday][0])


# ---------------------------------------------------------------------------------------------------------------- running a step
@dataclass
class StepResult:
    name: str
    argv: list
    code: int | str
    seconds: float
    peak_rss_mb: float
    tail: str
    peak_wset_mb: float = float("nan")      # the OS's own peak working set (Windows), beside the sampler's value


def _rss_mb() -> float:
    try:
        import psutil
        return psutil.Process().memory_info().rss / 2 ** 20
    except Exception:
        return float("nan")


def _peak_wset_mb() -> float:
    """psutil's peak_wset of this process in MB (Windows: the true peak); nan where the field does not exist."""
    try:
        import psutil
        return psutil.Process().memory_info().peak_wset / 2 ** 20
    except Exception:
        return float("nan")


def run_step(name: str, argv: list, clock, provider) -> StepResult:
    peak, stop = [_rss_mb()], threading.Event()

    def sample():
        while not stop.wait(0.25):
            v = _rss_mb()
            if v == v and (peak[0] != peak[0] or v > peak[0]):
                peak[0] = v

    th = threading.Thread(target=sample, daemon=True)
    th.start()
    out = io.StringIO()
    t0 = time.time()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = rfl.main(argv, clock=clock, provider=provider if clock is None else ClockView(provider, clock))     # no guard argument: main's default is the real CodeGuard
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 1
    except Exception as exc:                                              # a crash is a failed step, reported, never swallowed silently
        out.write(f"\nexception: {type(exc).__name__}: {exc}\n")
        code = 99
    except BaseException as exc:                                          # Ctrl-C: the step keeps its own row (its RAM is the number being watched)
        stop.set()
        th.join()
        exc._rehearsal_step = StepResult(name, argv, "INTERRUPTED", time.time() - t0, max([peak[0], _rss_mb()], key=lambda v: -1 if v != v else v),
                                         chr(10).join(out.getvalue().strip().splitlines()[-12:]), _peak_wset_mb())
        raise
    finally:
        stop.set()
        th.join()
    peak[0] = max([peak[0], _rss_mb()], key=lambda v: -1 if v != v else v)
    tail = "\n".join(out.getvalue().strip().splitlines()[-12:])
    res = StepResult(name, argv, int(code), time.time() - t0, peak[0], tail, _peak_wset_mb())
    logger.info("rehearsal step {}: exit {} in {:.1f}s, peak RSS {:.0f} MB", name, res.code, res.seconds, res.peak_rss_mb)
    return res


# ---------------------------------------------------------------------------------------------------------------- the report
def m4_scored_rows(T, h: int):
    """Rows M4 itself scored for decision date T at horizon h (run 1's scored file), or None where M4 has none."""
    try:
        from scripts import run_m4
        path = run_m4.scored_path(h, 1)
        if not path.exists():
            return None
        d = pd.read_parquet(path, columns=["decision_date"])
        n = int((pd.to_datetime(d["decision_date"]).dt.normalize() == pd.Timestamp(T)).sum())
        return n if n else None
    except Exception:
        return None


def week_section(sub: Path, weeks, provider, m4_rows) -> list[str]:
    log = fl.ForwardLog(sub)                                            # read-only use: no guard, nothing is written
    lines = ["## Decided weeks", ""]
    blocks = log.blocks() if (sub / "chain.jsonl").exists() else []
    outs = [b for b in blocks if b["kind"] == "outcome"]
    for T, nxt, gap in weeks:
        dec = [b for b in blocks if b["kind"] in ("decision", "missed") and b["week"] == T.date().isoformat()]
        lines += [f"### {T.date()}", f"- next session {nxt.date()}, deadline {fl.deadline_for(nxt).isoformat()}"
                  + (f"; a holiday lies between them: {', '.join(str(d.date()) for d in gap)} (named from the data gap; the NSE circular gives its name)"
                     if gap else "")]
        try:
            lines.append(f"- inputs_fresh: {provider.inputs_fresh(T)}")
        except Exception as exc:
            lines.append(f"- inputs_fresh: could not be read ({exc})")
        if not dec:
            lines += ["- not decided (the run stopped before this week or the step failed)", ""]
            continue
        b = dec[0]
        if b["kind"] == "missed":
            lines += [f"- **MISSED**: {b['meta'].get('reason')}", ""]
            continue
        frame = log.read_decision(T)
        lines.append(f"- block {b['seq']}, commit {b['commit'][:10]}, counted: {b['meta'].get('complete')}")
        for h in fl.HORIZONS:
            g = frame[frame["horizon"] == h]
            mine = int(g["symbol"].nunique())
            theirs = m4_rows(T, h)
            lines.append(f"- h{h}: {len(g)} rows ({mine} symbols x runs and arms); M4's own scored rows for {T.date()}: "
                         + (f"{theirs} (run 1)" + ("; equal symbol count" if theirs == mine else "; **differs**") if theirs is not None
                            else "none on file (M4 has no scored rows for this date)"))
        lines.append("- publications (published rows per arm|horizon): " + ", ".join(f"{k}={v}" for k, v in sorted(b["meta"].get("pub_rows", {}).items())))
        lines.append("- run-weeks with a publication: " + ", ".join(f"{k}={v}" for k, v in sorted(b["meta"].get("pub_run_weeks", {}).items())))
        got = {o["horizon"]: o["meta"].get("n_rows") for o in outs if o["week"] == T.date().isoformat()}
        lines.append("- matured outcome rows: " + (", ".join(f"h{h}={n}" for h, n in sorted(got.items())) if got else "none yet"))
        lines.append("")
    return lines


def write_report(sub: Path, header: dict, results: list[StepResult], stopped: str | None, weeks, provider, m4_rows, extra: list[str]) -> Path:
    L = ["# Forward-log rehearsal report", "", f"Folder: `{sub}`", f"Started: {header['started']}", f"Weeks: " + ", ".join(
        str(w[0].date()) for w in weeks), f"Go-live (rehearsal clock): {header.get('go_live')}", f"Holiday crossed: {header.get('holiday')}", "",
         "## Steps", "", "| # | step | exit | wall s | peak RSS MB (sampled) | OS peak working set so far (MB) |", "|---|---|---|---|---|---|"]
    for i, r in enumerate(results, 1):
        L.append(f"| {i} | {r.name} | {r.code} | {r.seconds:.1f} | {r.peak_rss_mb:.0f} | "
                 + (f"{r.peak_wset_mb:.0f}" if r.peak_wset_mb == r.peak_wset_mb else "n/a") + " |")
    L.append("")
    if stopped and stopped.startswith("INTERRUPTED"):
        L.append(f"**{stopped}: the steps above ran before it; later steps did not run.**")
    else:
        L.append(f"**STOPPED at step {len(results)} ({stopped}): later steps did not run.**" if stopped else "All steps ran and exited 0.")
    L.append("")
    for r in results:
        L += [f"### {r.name}", "```", " ".join(map(str, r.argv)), "```", "```", r.tail or "(no output)", "```", ""]
    try:
        L += week_section(sub, weeks, provider, m4_rows)
    except Exception as exc:                                              # a damaged chain must not cost the report
        L += ["## Decided weeks", "", f"could not be read: {type(exc).__name__}: {exc}", ""]
    L += extra
    path = sub / "rehearsal_report.md"
    path.write_text("\n".join(L) + "\n", encoding="utf-8")
    return path


# ---------------------------------------------------------------------------------------------------------------- the model year
def preflight_problems(weeks, sessions, model_year: int) -> list[str]:
    """Why a rehearsal with these weeks and this model year cannot work, before any step runs. (a) decide() loads the models of the decision date's year, so
    every chosen week must be in `model_year`; (b) fit-models (m4_training) refuses while the session calendar ends before `model_year`."""
    out = []
    off = [w[0] for w in weeks if w[0].year != model_year]
    if off:
        out.append(f"--model-year {model_year}, but the decision week(s) {", ".join(str(d.date()) for d in off)} are in {", ".join(str(y) for y in sorted({d.year for d in off}))}: "
                   f"decide() loads the models of the decision date's year, so the models must be of that year")
    if len(sessions) == 0 or pd.Timestamp(sessions[-1]) < pd.Timestamp(year=model_year, month=1, day=1):
        out.append(f"the session calendar ends before {model_year} (last session {pd.Timestamp(sessions[-1]).date() if len(sessions) else 'none'}): "
                   f"fit-models cannot train the {model_year} models until the calendar reaches the first session of {model_year}")
    return out


def calibration_problems(provider, start: str, end: str) -> list[str]:
    """(c) calibrate would refuse these dates: its own check, run before fit-models (which takes most of an hour) instead of after it."""
    weeks_of = getattr(provider, "calibration_weeks", None)
    if weeks_of is None:          # a stand-in provider without a week rule of its own: calibrate still checks
        return []
    try:
        rfl.assert_calibration_reaches(provider, weeks_of(start, end), end)
    except fl.Refused as exc:
        return [f"calibrate would refuse: {exc}"]
    return []


def write_refusal_report(sub: Path, started: str, weeks, problems: list[str]) -> Path:
    L = ["# Forward-log rehearsal report", "", f"Folder: `{sub}`", f"Started: {started}", "Weeks: " + ", ".join(str(w[0].date()) for w in weeks), "",
         "## Steps", "", "| # | step | exit | wall s | peak RSS MB (sampled) | OS peak working set so far (MB) |", "|---|---|---|---|---|---|",
         f"| 0 | preflight | {EXIT_REFUSED} | 0.0 | 0 | n/a |", "", "**REFUSED at step 0 (preflight): no step ran, fit-models included.**", ""]
    L += [f"- {p}" for p in problems] + [""]
    path = sub / "rehearsal_report.md"
    path.write_text("\n".join(L) + "\n", encoding="utf-8")
    return path


# ---------------------------------------------------------------------------------------------------------------- the run
def _model_hash(sub: Path, name="models", year=2027):
    try:
        return fl.ModelStore(sub / name).model_hash(year)
    except Exception:
        return None


PROBE_ROWS = 2000


def probe_matrix(panel: pd.DataFrame, cols, n: int = PROBE_ROWS) -> tuple[np.ndarray, str]:
    """(float64 matrix, description): n rows evenly spaced over the WHOLE training panel sorted by (decision_date, symbol), at positions
    round(i * (N - 1) / (n - 1)), duplicates dropped (a panel of at most n rows is taken whole); columns `cols` in that order. Independent of the
    panel's input order."""
    d = panel.sort_values(["decision_date", "symbol"], kind="mergesort").reset_index(drop=True)
    N = len(d)
    if N <= n:
        pos = list(range(N))
    else:
        pos = sorted({int(round(i * (N - 1) / (n - 1))) for i in range(n)}) if n > 1 else [0]
    d = d.iloc[pos]
    dates = pd.to_datetime(d["decision_date"])
    note = (f"{len(d)} rows evenly spaced over the whole training panel ({N} rows) sorted by (decision_date, symbol), positions round(i*(N-1)/(k-1)); "
            f"dates {dates.min().date()} to {dates.max().date()}, {dates.nunique()} distinct dates and {d['symbol'].nunique()} distinct symbols covered")
    return d[list(cols)].to_numpy("float64"), note


def _default_probe(year: int):
    _, panel, cols = rfl.m4_training(year)
    return probe_matrix(panel, cols)


def prediction_fingerprint(models_root, year: int, X, loader=None):
    """(sha256 hex, [prediction arrays]) of every saved model of the year in (horizon, run, seed) order on the probe matrix X. The hash is over the
    float64 bytes of the predictions, nothing rounded. File bytes are not used: CatBoost writes a timestamp and a random model_guid into each file."""
    store = fl.ModelStore(Path(models_root), loader=loader)
    preds = []
    for h in fl.HORIZONS:
        for r in fl.RUNS:
            for m in store.load(year, h, r):
                preds.append(np.asarray(m.predict(X), dtype="float64"))
    return hashlib.sha256(b"".join(p.tobytes() for p in preds)).hexdigest(), preds


def compare_predictions(a: list, b: list) -> tuple[float, bool]:
    """(max |difference|, identical) over two equally ordered lists of prediction arrays. NaN against NaN counts as equal and is left out of the
    maximum; NaN against a number is a difference (the maximum is then infinite)."""
    if len(a) != len(b):
        return float("inf"), False
    diff, same = 0.0, True
    for x, y in zip(a, b):
        if x.shape != y.shape or (np.isnan(x) ^ np.isnan(y)).any():
            return float("inf"), False
        both = ~np.isnan(x)
        if both.any():
            diff = max(diff, float(np.max(np.abs(x[both] - y[both]))))
        same = same and bool(np.array_equal(x, y, equal_nan=True))
    return diff, same


def _determinism_lines(sub: Path, args, probe_factory, model_loader) -> list[str]:
    out = ["## Models", "", f"{args.model_year} integrity hash (SHA-256 of the manifest of file hashes; it differs between fits of the same data because "
           f"CatBoost writes a timestamp and a random model_guid into each file): {_model_hash(sub, year=args.model_year) or 'not written'}"]
    if not fl.ModelStore(sub / "models").exists(args.model_year):
        out.append("Prediction fingerprint: not computed (no models were written).")
        if not args.check_determinism:
            out.append("Determinism: not tested in this run.")
        return out
    try:
        X, note = (probe_factory or _default_probe)(args.model_year)
        fa, pa = prediction_fingerprint(sub / "models", args.model_year, X, loader=model_loader)
        out += [f"Probe matrix: {note}", f"Prediction fingerprint (SHA-256 of the float64 predictions of every h, run and seed, in that order): {fa}"]
        if args.check_determinism:
            if not fl.ModelStore(sub / "models_b").exists(args.model_year):
                out.append("Second fit: not written; determinism not decided.")
            else:
                fb, pb = prediction_fingerprint(sub / "models_b", args.model_year, X, loader=model_loader)
                diff, same = compare_predictions(pa, pb)
                out.append(f"Second fit fingerprint: {fb}; max |diff|: {diff!r}; identical: {'YES' if same else 'NO'}")
        else:
            out.append("Determinism: not tested in this run (use --check-determinism, or compare the fingerprint with the real fit at the same commit).")
    except Exception as exc:
        out.append(f"Prediction check failed: {type(exc).__name__}: {exc}")
    return out


def rehearse(sub: Path, *, provider, weeks, crosses: bool, go_live, args, m4_rows=m4_scored_rows, started: str = "", probe_factory=None,
             model_loader=None) -> int:
    root = ["--root", str(sub)]
    cal_args = ["--from", args.calibration_from, "--to", args.calibration_to, "--model-year", str(args.model_year)]
    steps = [("fit-models", [*root, "fit-models", "--year", str(args.model_year)], None)]
    if args.check_determinism:
        steps.append(("fit-models (second fit, determinism)", [*root, "--models", str(sub / "models_b"), "fit-models", "--year",
                                                                 str(args.model_year)], None))
    steps += [("calibrate", [*root, "calibrate", *cal_args], None), ("mature-calibration", [*root, "mature-calibration"], None),
              ("go-live", [*root, "go-live", "--date", str(go_live.date())], at(go_live, "08:00"))]
    for T, nxt, gap in weeks:
        steps.append((f"decide {T.date()}", [*root, "decide", "--date", str(T.date())], at(T, "20:00")))
    steps += [("mature", [*root, "mature"], None), ("recheck", [*root, "recheck"], None), ("interim", [*root, "interim"], None),
              ("verify-chain", [*root, "verify-chain"], None)]
    header = dict(started=started, go_live=f"{go_live.date()} 08:00 IST",
                  holiday=("; ".join(f"after {w[0].date()}: {', '.join(str(d.date()) for d in w[2])}" for w in weeks if w[2]) if crosses
                           else "NONE of the chosen weeks crosses a holiday (the requirement is not met)"))
    results, stopped = [], None
    try:
        for name, argv, clock in steps:
            res = run_step(name, argv, clock, provider)
            results.append(res)
            if res.code != 0:
                stopped = f"{name}: exit code {res.code}"
                break
    except BaseException as exc:                                        # Ctrl-C and the like: the report of what ran, then the interrupt again
        row = getattr(exc, "_rehearsal_step", None)
        if row is not None:
            results.append(row)
        write_report(sub, header, results, f"INTERRUPTED at step {len(results) + (0 if row is not None else 1)} ({name}: {type(exc).__name__})", weeks, provider, m4_rows,
                     ["## Models", "", "not examined (the run was interrupted)."])
        raise
    extra = _determinism_lines(sub, args, probe_factory, model_loader)
    extra += ["", "## What the rehearsal does not test", "",
              "- The guard against prices after T (`fl.decide` refuses when the newest price file on disk is later than T). The rehearsal decides past weeks while "
              "the real files run to today, so every step that has a clock gets a clock view of the provider whose last price date is the last session on or before "
              "that clock; the guard is masked here. It is covered by `tests/test_R24-1_forward_log.py::test_decide_refuses_when_prices_after_T_are_on_disk`.",
              "- The refresh record of the decision day itself (DECIDE-GATE). The same clock view accepts an intact, guarded record for that day or any LATER "
              "one; a live decide needs the record of exactly T.",
              "- Steps without a fixed clock (mature, recheck, interim, verify-chain, calibrate, mature-calibration) run on the real clock and the real provider; "
              "none of them compares with the newest price file (surveyed in R24-5: only decide does).", ""]
    extra += ["", "The provider's caches are in `work/` of this folder; fit-models may keep M4's own content-keyed caches under the M4 and M1B folders."]
    path = write_report(sub, header, results, stopped, weeks, provider, m4_rows, extra)
    print(f"report: {path}")
    return EXIT_STEP_FAILED if stopped else EXIT_OK


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out-base", default=None, help="parent of the new timestamped subfolder (default config.FORWARD_LOG_REHEARSAL_DIR)")
    p.add_argument("--weeks", type=int, default=4)
    p.add_argument("--window-start", default="2026-09-01")
    p.add_argument("--window-end", default="2026-10-31")
    p.add_argument("--calibration-from", default="2026-01-02")
    p.add_argument("--calibration-to", default="2026-02-01")           # Sunday 1 Feb 2026 had a session, so it (not 30 Jan) ends that week
    p.add_argument("--model-year", type=int, default=None, help="the year of the models (default: the year of the chosen weeks; decide() loads the models of the decision date's year)")
    p.add_argument("--check-determinism", action="store_true", help="fit the models a second time into models_b and compare the PREDICTIONS of every saved model on a fixed probe matrix")
    return p


def main(argv=None, *, provider_factory=None, real_root=None, now=None, m4_rows=m4_scored_rows, probe_factory=None, model_loader=None) -> int:
    args = _parser().parse_args(argv)
    now = now or now_ist()
    base = Path(args.out_base) if args.out_base else config.FORWARD_LOG_REHEARSAL_DIR
    try:
        sub = prepare_folder(base, real_root=real_root, stamp=now.strftime("%Y%m%dT%H%M%S"))
    except RehearsalRefused as exc:
        logger.error("refused: {}", exc)
        print(f"refused: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    provider = (provider_factory or rfl.M4Provider)(sub / "work")          # caches in the rehearsal folder, never the real log's
    try:
        weeks, crosses = choose_weeks(provider.sessions(), args.window_start, args.window_end, args.weeks)
        live = go_live_date(provider.sessions(), weeks[0][0])
    except RehearsalRefused as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    if args.model_year is None:
        args.model_year = weeks[0][0].year                                  # a week list that spans a year end is then refused below (the later weeks)
    problems = preflight_problems(weeks, provider.sessions(), args.model_year)
    problems += calibration_problems(provider, args.calibration_from, args.calibration_to)
    if problems:
        msg = "; ".join(problems)
        logger.error("refused: {}", msg)
        print(f"refused: {msg}", file=sys.stderr)
        write_refusal_report(sub, now.isoformat(timespec="seconds"), weeks, problems)
        return EXIT_REFUSED
    return rehearse(sub, provider=provider, weeks=weeks, crosses=crosses, go_live=live, args=args, m4_rows=m4_rows,
                    started=now.isoformat(timespec="seconds"), probe_factory=probe_factory, model_loader=model_loader)


if __name__ == "__main__":
    sys.exit(main())
