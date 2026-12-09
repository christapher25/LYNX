"""R24-2: rehearsal of the forward log on real data, with a fixed clock, in a folder that can never be the real log.

    python -m scripts.rehearse_forward_log [--out-base DIR] [--weeks 4] [--window-start 2026-09-01] [--window-end 2026-10-31]
                                           [--calibration-from 2026-01-02] [--calibration-to 2026-01-30] [--check-determinism]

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
import io
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import pandas as pd
from loguru import logger

import config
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
    code: int
    seconds: float
    peak_rss_mb: float
    tail: str


def _rss_mb() -> float:
    try:
        import psutil
        return psutil.Process().memory_info().rss / 2 ** 20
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
            code = rfl.main(argv, clock=clock, provider=provider)       # no guard argument: main's default is the real CodeGuard
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 1
    except Exception as exc:                                              # a crash is a failed step, reported, never swallowed silently
        out.write(f"\nexception: {type(exc).__name__}: {exc}\n")
        code = 99
    finally:
        stop.set()
        th.join()
    peak[0] = max([peak[0], _rss_mb()], key=lambda v: -1 if v != v else v)
    tail = "\n".join(out.getvalue().strip().splitlines()[-12:])
    res = StepResult(name, argv, int(code), time.time() - t0, peak[0], tail)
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
         "## Steps", "", "| # | step | exit | wall s | peak RSS MB |", "|---|---|---|---|---|"]
    for i, r in enumerate(results, 1):
        L.append(f"| {i} | {r.name} | {r.code} | {r.seconds:.1f} | {r.peak_rss_mb:.0f} |")
    L.append("")
    L.append(f"**STOPPED at step {len(results)} ({stopped}): later steps did not run.**" if stopped else "All steps ran and exited 0.")
    L.append("")
    for r in results:
        L += [f"### {r.name}", "```", " ".join(map(str, r.argv)), "```", "```", r.tail or "(no output)", "```", ""]
    L += week_section(sub, weeks, provider, m4_rows)
    L += extra
    path = sub / "rehearsal_report.md"
    path.write_text("\n".join(L) + "\n", encoding="utf-8")
    return path


# ---------------------------------------------------------------------------------------------------------------- the run
def _model_hash(sub: Path, name="models", year=2027):
    try:
        return fl.ModelStore(sub / name).model_hash(year)
    except Exception:
        return None


def rehearse(sub: Path, *, provider, weeks, crosses: bool, go_live, args, m4_rows=m4_scored_rows, started: str = "") -> int:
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
    for name, argv, clock in steps:
        res = run_step(name, argv, clock, provider)
        results.append(res)
        if res.code != 0:
            stopped = f"{name}: exit code {res.code}"
            break
    extra = ["## Models", "", f"2027 model hash: {_model_hash(sub) or 'not written'}"]
    if args.check_determinism:
        a, b = _model_hash(sub), _model_hash(sub, "models_b")
        extra.append(f"Second fit hash: {b or 'not written'}; deterministic: {'YES' if a and a == b else 'NO or not tested to the end'}")
    else:
        extra.append("Determinism: not tested in this run (use --check-determinism, or compare this hash with the real fit at the same commit).")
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
    p.add_argument("--calibration-to", default="2026-01-30")
    p.add_argument("--model-year", type=int, default=2027)
    p.add_argument("--check-determinism", action="store_true", help="fit the models a second time into models_b and compare the hashes")
    return p


def main(argv=None, *, provider_factory=None, real_root=None, now=None, m4_rows=m4_scored_rows) -> int:
    args = _parser().parse_args(argv)
    now = now or datetime.now()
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
    return rehearse(sub, provider=provider, weeks=weeks, crosses=crosses, go_live=live, args=args, m4_rows=m4_rows,
                    started=now.isoformat(timespec="seconds"))


if __name__ == "__main__":
    sys.exit(main())
