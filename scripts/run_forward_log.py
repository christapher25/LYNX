"""
Driver of the forward paper log of the frozen M4 model (R24-1). Contract: docs/vanta/FORWARD_PREREG.md (approved 2026-12-09). The log itself is
vanta/forward_log.py; this file only wires it to the data and the command line. NOT RUN on real data by DEV-A: the real provider (M4Provider)
and the real trainer below call M4's own code (scripts.run_m4, scripts.m4_inputs, scripts.run_m1b, vanta.baselines), which is imported and
never edited, and have been exercised only against fakes. The log goes live only on the owner's separate go.

Commands (every path from config.py; --root/--models/--calibration exist for the tests):
  fit-models --year Y      fit the year-Y models (h = 20, 60; 5 runs x 5 seeds), save them with a SHA-256 manifest. No --force: an existing
                           year is never refitted. Refuses if any input is empty over the training panel.
  calibrate --from D --to D --model-year Y
                           score the 2026 weeks with the 2027 models into forward_log/calibration/ (never the log), hash recorded.
  mature-calibration       append the calibration weeks' outcomes as they mature.
  go-live --date D         record the go-live date once; decide refuses before it and while it is not recorded.
  decide --date T | --auto the weekly decision (T must be the last session of its week; --auto picks the newest completed one). Exit 2: refused, nothing written. Exit 3: past 09:00
                           IST of the next session, the week was recorded as MISSED.
  mature                   write each decided week's outcome once it has matured; never rewrites one.
  recheck                  re-read matured outcomes; a difference goes to the corrections list, never into the outcome.
  interim                  the counts-only summary, headed "interim, not a verdict".
  verify-chain [--head F]  verify the whole chain and every file hash (and that F names a block of the chain).
  write-head [--head F]    write the latest block hash to F (default docs/vanta/forward_log_head.txt); the owner commits it.
  judge --horizon H        refuses until 52 counted weeks have matured; after that the report is a later task.

Exit codes: 0 ok, 1 verification problems, 2 refused, 3 week recorded as MISSED.
Signals only. Realised FDR is an empirical number, not a guarantee, and q = 0.30 is an engineering target.
"""

from __future__ import annotations

import argparse
import contextlib
import sys
from pathlib import Path

import pandas as pd
from loguru import logger

import config
from vanta import forward_log as fl

EXIT_OK, EXIT_PROBLEMS, EXIT_REFUSED, EXIT_MISSED = 0, 1, 2, 3
READ_ONLY = {"verify-chain", "interim", "judge", "write-head"}


# ---------------------------------------------------------------------------------------------------------------- the real data side
class M4Provider:
    """The data side of decide / calibrate / mature, built from M4's own code under the published-by rule (rows released by the 19:00 IST run
    of the decision date; scripts.m4_inputs.BEFORE_NIGHTLY_RUN is False). Heavy imports are lazy so the read-only commands never load them.
    Its caches go to <forward_log>/work, never to data/processed/m4. Not exercised on real data by DEV-A."""

    def __init__(self, work_dir: Path | None = None):
        self.work = Path(work_dir) if work_dir else config.FORWARD_LOG_DIR / "work"
        self._sessions = None

    def sessions(self, upto=None) -> pd.DatetimeIndex:
        """The days of the bhavcopy files (what every data step needs). With `upto`, also the days after the newest file through `upto`,
        from the committed NSE holiday list of each year (config.nse_holidays_path); Refused when a list is missing or unusable."""
        if self._sessions is None:
            from scripts import run_m3
            self._sessions = run_m3.capped_sessions(None)
        if upto is None:
            return self._sessions
        return fl.extend_calendar(self._sessions, upto, config.nse_holidays_path)

    def last_price_date(self) -> pd.Timestamp:
        from scripts.history_guard import _market_last_date
        return pd.Timestamp(_market_last_date(config.BHAVCOPY_DIR)).normalize()

    def adjusted_last_date(self) -> pd.Timestamp | None:
        """The newest DATE in any adjusted price file (a delisted symbol ends earlier); None when there is no file."""
        last = [pd.read_parquet(f, columns=["DATE"])["DATE"].max() for f in config.ADJUSTED_PRICES_DIR.glob("*.parquet")]
        last = [pd.Timestamp(d) for d in last if pd.notna(d)]
        return max(last).normalize() if last else None

    def universe_available(self, year: int) -> bool:
        return (config.UNIVERSE_DIR / f"{int(year)}.parquet").exists()

    def inputs_fresh(self, T) -> bool:
        """The adjusted panel reaches T; each block's own staleness is enforced by the M4 selection (a row older than MAX_AGE_SESSIONS is
        absent), and a block with no row at all makes features() refuse as empty."""
        return config.ADJUSTED_PRICES_DIR.is_dir() and any(config.ADJUSTED_PRICES_DIR.glob("*.parquet"))

    @contextlib.contextmanager
    def _routed(self):
        from scripts import run_m1, run_m1b
        saved = (run_m1b.M1B_DIR, run_m1b.M1_DIR, run_m1.M1_DIR, run_m1b.FORCE)
        d = self.work / "inputs"
        (d / "_no_m1_fallback").mkdir(parents=True, exist_ok=True)
        run_m1b.M1B_DIR, run_m1b.M1_DIR, run_m1.M1_DIR, run_m1b.FORCE = d, d / "_no_m1_fallback", d, False
        try:
            yield d
        finally:
            run_m1b.M1B_DIR, run_m1b.M1_DIR, run_m1.M1_DIR, run_m1b.FORCE = saved

    def features(self, T, h: int) -> pd.DataFrame:
        """(symbol, the 37 M4 inputs) of every candidate on decision date T, M4's candidate builder and input builder."""
        from scripts import m4_inputs, run_m1b, run_m4
        T = pd.Timestamp(T)
        with self._routed():
            cands = run_m1b.build_candidates(pd.DatetimeIndex([T]), run_m4.CLIFF)
            cands["decision_date"] = pd.to_datetime(cands["decision_date"]).astype("datetime64[ns]")
            panel, cols = m4_inputs.build_m4_inputs(cands, self.sessions())
        return panel.loc[pd.to_datetime(panel["decision_date"]) == T, ["symbol", *cols]].reset_index(drop=True)

    def regime(self, T, h: int):
        """The filtered posterior at T and its version, as M4 attaches it (run_m1b.regime_posterior + attach_regime)."""
        from scripts import run_m1b
        T = pd.Timestamp(T)
        with self._routed():
            post = run_m1b.regime_posterior(h, 2015, T.year, T)
            row = run_m1b.attach_regime(pd.DataFrame({"decision_date": [T], "symbol": ["_"]}), post)
        return list(row["regime_posterior"].iloc[0]), row["hmm_version"].iloc[0]

    def outcomes(self, week, horizon: int):
        """The week's matured hold-to-horizon labels with the impact floor, from the price data on disk now; None while the label end is
        not yet a session in the data. Uses M4's label builder (run_m4._labels, run_m3._apply_impact) with the cap removed."""
        from scripts import run_m1b, run_m2, run_m3, run_m4
        from vanta import m1
        T = pd.Timestamp(week)
        sessions = self.sessions()
        with self._routed():
            cands = run_m1b.build_candidates(pd.DatetimeIndex([T]), run_m4.CLIFF)
            cands["decision_date"] = pd.to_datetime(cands["decision_date"]).astype("datetime64[ns]")
            with run_m2._hold_labels():
                labels = run_m1b.build_labels(cands, horizon, run_m4.NO_LEVEL, run_m4.NO_LEVEL, self.work / f"labels_h{horizon}", sessions,
                                              __import__("vanta.labels", fromlist=["x"]).load_terminal_values())
        df = cands.merge(labels, on=["symbol", "decision_date"], how="left", validate="one_to_one")
        df = run_m3._apply_impact(df, "floor")
        df["matured_at"] = m1.matured_at(pd.to_datetime(df["label_end_date"]), sessions)
        if df["matured_at"].isna().any() or df["matured_at"].max() > self.sessions()[-1]:
            return None
        return df[["decision_date", "symbol", "y_net", "fill_status", "entry_date", "label_end_date", "matured_at"]].assign(horizon=horizon)

    def calibration_weeks(self, start, end) -> list:
        from scripts import run_m1
        return list(run_m1.weekly_dates(self.sessions(), start, end))


def boundaries_from_holiday_list(sessions, year: int):
    """([first session of year-5, of year-1, of year], provenance, calendar) when the bhavcopy sessions do NOT reach `year` (R24-6).
    The calendar is extended through year-01-31 with the committed, verified holiday list of `year` (fl.extend_calendar, the same function
    `decide` uses; a missing, TO FILL or malformed list is Refused, naming it) and ONLY the first session of `year` is taken from the
    extension, as the boundary. The two earlier boundaries come from the bhavcopy sessions. `calendar` is what the purge counts embargo
    sessions in: the extended one, which contains the boundary."""
    sessions = pd.DatetimeIndex(sessions).sort_values()
    if not len(sessions) or sessions[-1] < pd.Timestamp(year=year - 1, month=1, day=1):
        raise fl.Refused(f"the session calendar ends before {year - 1}: build the calendar through {year - 1} first")
    path = config.nse_holidays_path(year)
    extended = fl.extend_calendar(sessions, pd.Timestamp(year=year, month=1, day=31), config.nse_holidays_path)
    later = extended[extended >= pd.Timestamp(year=year, month=1, day=1)]
    if not len(later):
        raise fl.Refused(f"the {year} holiday list {path.name} leaves no session in January {year}")
    early = [sessions[sessions.searchsorted(pd.Timestamp(year=y, month=1, day=1))] for y in (year - 5, year - 1)]
    return early + [later[0]], {"year_boundary_source": "holiday_list", "year_boundary_list_sha256": fl.sha256_file(path)}, extended


def assert_calibration_reaches(provider, weeks, end) -> None:
    """The calibration file is built once. The last week scored must end exactly on --to (the week rule takes the newest session ON DISK,
    so a missing or not-yet-published day would otherwise be replaced by an earlier one), and the adjusted prices must reach it."""
    end = pd.Timestamp(end).normalize()
    bhavcopy = config.BHAVCOPY_DIR / f"{end.date()}.parquet"
    if not len(weeks):
        raise fl.Refused("no weeks to score (nothing was written)")
    found = pd.Timestamp(max(weeks)).normalize()
    if found != end:
        why = f"{bhavcopy} is missing" if not bhavcopy.exists() else "--to is not the last session of its week"
        raise fl.Refused(f"--to is {end.date()} but the last week it would score ends on {found.date()}: {why} (nothing was written)")
    last = provider.adjusted_last_date()
    if last is None or last < end:
        have = "there is no adjusted price file" if last is None else f"the adjusted prices end on {last.date()}"
        raise fl.Refused(f"--to is {end.date()} but {have}: rebuild them from {bhavcopy} first (nothing was written)")


def assert_before_boundary(train_panel, boundary) -> None:
    latest = pd.to_datetime(train_panel["decision_date"]).max()
    if not latest < pd.Timestamp(boundary):
        raise fl.Refused(f"the training panel holds a date ({latest.date()}) at or after the year boundary {pd.Timestamp(boundary).date()}")


def m4_training(year: int):
    """(trainer, training_panel) for fit-models: M4's fold for test year `year` (train years year-5 .. year-2, purged and embargoed, the
    validation year out of the fit), on M4's own candidate, label and input tables, B1 with the tuned values. Not exercised on real data."""
    import dataclasses
    from scripts import run_m3, run_m4
    from vanta import baselines as bl
    from vanta import m4
    from vanta import walkforward as wf
    sessions = run_m3.capped_sessions(None)
    first = pd.Timestamp(year=year, month=1, day=1)
    if sessions[-1] >= first:          # the files reach the year: exactly as before
        starts = [sessions[sessions.searchsorted(pd.Timestamp(year=y, month=1, day=1))] for y in (year - 5, year - 1, year)]
        provenance, calendar = {"year_boundary_source": "bhavcopy", "year_boundary_list_sha256": None}, sessions
    else:                              # R24-6: the first session of `year` comes from the verified holiday list, as the boundary only
        starts, provenance, calendar = boundaries_from_holiday_list(sessions, year)
    run_m4._STATE["mechanics"] = False
    with run_m4.routed(False):
        cands = run_m4._candidates(run_m4._sessions(), False)
    cache = {}

    def data(h):
        if h not in cache:
            with run_m4.routed(False):
                df = run_m3._apply_impact(run_m4._labels(cands, h, run_m4._sessions()), "floor")
                panel, cols = run_m4._features(df, run_m4._sessions(), mechanics=False)
            fold = wf.Fold(0, starts[0], starts[1], starts[2], max(sessions[-1], starts[2]), (h,), wf.embargo_for_horizon(h), h, False)
            rows = wf.fold_training_rows(df[["symbol", "decision_date", "label_end_date", "y_net"]], fold, calendar)
            cache[h] = (rows, panel, cols, fold)
        return cache[h]

    def trainer(h: int, r: int, seed: int, dest: Path) -> None:
        rows, panel, cols, fold = data(h)
        fit = bl.make_fit_fn(panel, cols, bl.b1_model_factory(**m4.m4_params(h)), seeds=(seed,), target="net")
        fit(rows.copy(), fold).models[0].save_model(str(dest))

    _, panel20, cols, _ = data(20)
    rows20 = data(20)[0]
    train_panel = panel20.merge(rows20[["decision_date", "symbol"]], on=["decision_date", "symbol"], how="inner")
    if provenance["year_boundary_source"] == "holiday_list":
        assert_before_boundary(train_panel, starts[2])         # the list-derived date is a boundary only: no training row may reach it
    trainer.provenance = provenance
    return trainer, train_panel, cols


# ---------------------------------------------------------------------------------------------------------------- the command line
def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Forward paper log of the frozen M4 model (FORWARD_PREREG.md).")
    p.add_argument("--root", default=None, help="log folder (default config.FORWARD_LOG_DIR)")
    p.add_argument("--models", default=None, help="model store (default <root>/models)")
    p.add_argument("--calibration", default=None, help="calibration folder (default <root>/calibration)")
    sub = p.add_subparsers(dest="command", required=True)
    s = sub.add_parser("fit-models")
    s.add_argument("--year", type=int, required=True)
    s = sub.add_parser("calibrate")
    s.add_argument("--from", dest="start", default="2026-01-02")
    s.add_argument("--to", dest="end", required=True, help="the last week before the log goes live")
    s.add_argument("--model-year", type=int, default=2027)
    sub.add_parser("mature-calibration")
    s = sub.add_parser("go-live")
    s.add_argument("--date", required=True, help="the first date the log may decide for; recorded once")
    s = sub.add_parser("decide")
    g = s.add_mutually_exclusive_group(required=True)
    g.add_argument("--date", help="the decision date T: must be the last session of its week and on or after go-live")
    g.add_argument("--auto", action="store_true", help="T = the newest completed week's last session in the calendar")
    sub.add_parser("mature")
    sub.add_parser("recheck")
    sub.add_parser("interim")
    for name in ("verify-chain", "write-head"):
        s = sub.add_parser(name)
        s.add_argument("--head", default=None)
    s = sub.add_parser("judge")
    s.add_argument("--horizon", type=int, required=True, choices=fl.HORIZONS)
    return p


_REAL_GUARD = object()
WRITING = {"go-live", "fit-models", "calibrate", "mature-calibration", "decide", "mature", "recheck"}


def main(argv=None, *, provider=None, loader=None, cols=None, clock=None, trainer=None, training_panel=None, guard=_REAL_GUARD) -> int:
    """guard: the code guard of every writing command (default: the real one on this repository; tests pass None or a fake). Read-only
    commands never use it."""
    args = _parser().parse_args(argv)
    root = Path(args.root) if args.root else config.FORWARD_LOG_DIR
    if args.command in WRITING:
        guard = fl.CodeGuard() if guard is _REAL_GUARD else guard
    else:
        guard = None
    try:
        if guard is not None:
            guard.check()          # before anything is built, read or written: an unknown commit or dirty tracked code stops here
    except fl.Refused as exc:
        logger.error("refused: {}", exc)
        print(f"refused: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    log = fl.ForwardLog(root, clock=clock, guard=guard)
    models = fl.ModelStore(Path(args.models) if args.models else root / "models", cols=cols, loader=loader)
    cal = fl.Calibration(Path(args.calibration) if args.calibration else root / "calibration", clock=clock)
    cmd = args.command
    try:
        if cmd == "verify-chain":
            head = Path(args.head) if args.head else None
            problems, warnings = log.verify_chain_report(head_file=head, calibration=cal)
            for p in problems:
                logger.error("verify-chain: {}", p)
            for w in warnings:
                logger.warning("verify-chain: {}", w)
                print(f"warning: {w}")
            print("chain ok" if not problems else f"{len(problems)} problem(s)")
            return EXIT_OK if not problems else EXIT_PROBLEMS
        if cmd == "write-head":
            head = log.write_head(Path(args.head) if args.head else config.FORWARD_LOG_HEAD_FILE)
            print(head)
            return EXIT_OK
        if cmd == "interim":
            print(fl.interim(log))
            return EXIT_OK
        if cmd == "judge":
            fl.judge(log, args.horizon)
            return EXIT_OK
        if cmd == "fit-models":
            if trainer is None:
                trainer, training_panel, real_cols = m4_training(args.year)
                models.cols = list(real_cols)
            h = models.fit(args.year, trainer, training_panel, guard=guard, provenance=getattr(trainer, "provenance", None))
            print(f"{args.year} models fitted; model hash {h}")
            return EXIT_OK
        if cmd == "go-live":
            b = log.record_go_live(pd.Timestamp(args.date), calendar=(provider or M4Provider()).sessions(upto=pd.Timestamp(args.date)))
            print(f"go-live {b['week']} recorded; block {b['block_hash']}")
            return EXIT_OK
        provider = provider or M4Provider()
        if cmd == "calibrate":
            weeks = provider.calibration_weeks(args.start, args.end)
            assert_calibration_reaches(provider, weeks, args.end)
            print(f"calibration hash {fl.calibrate(cal, models, provider, weeks, model_year=args.model_year, guard=guard)}")
        elif cmd == "mature-calibration":
            print(fl.mature_calibration(cal, provider, guard=guard))
        elif cmd == "decide":
            T = fl.last_completed_week_session(provider.sessions(upto=pd.Timestamp(log.now().date()) + pd.Timedelta(days=14)), log.now().date()) if args.auto else pd.Timestamp(args.date)
            b = fl.decide(T, log=log, provider=provider, models=models, calibration=cal)
            print(f"week {b['week']} on file; counted: {b['meta']['complete']}; block {b['block_hash']}")
        elif cmd == "mature":
            print(fl.mature(log, provider))
        elif cmd == "recheck":
            print(fl.recheck(log, provider))
        return EXIT_OK
    except fl.LateRefused as exc:
        logger.error("MISSED: {}", exc)
        print(f"MISSED: {exc}", file=sys.stderr)
        return EXIT_MISSED
    except fl.Refused as exc:
        logger.error("refused: {}", exc)
        print(f"refused: {exc}", file=sys.stderr)
        return EXIT_REFUSED


if __name__ == "__main__":
    sys.exit(main())
