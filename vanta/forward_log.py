"""The forward paper log of the frozen M4 model (R24-1). Contract: docs/vanta/FORWARD_PREREG.md (approved 2026-12-09; nothing here may
change it), with M4_PREREG.md and M3_PREREG.md for every rule it does not restate.

This module is the log itself: an append-only, hash-chained record, the yearly model store, the separate calibration file, the weekly
`decide`, the counts-only `interim`, and `judge`, which only refuses. It computes NO verdict figure (no FDR, return, hit rate or
publication rate): see test_the_module_does_not_import_or_compute_a_verdict_figure. Everything M4 fixes is imported, never redefined:
the 37 inputs (scripts.m4_inputs), the tuned B1 values, the five runs and their seeds, and the three gate arms (vanta.m2.run_m2_arms).

Layout under the log root (data/processed/forward_log/ in production; a tmp dir in the tests):
    chain.jsonl            one block per line: seq, kind, week, horizon, time_ist, commit, model_hash, calibration_hash, prev_hash,
                           files {name: sha256}, meta, block_hash (sha256 of the block without it)
    files/                 one immutable file per block that carries data (decision, outcome, correction); never overwritten
The models live in their own store (ModelStore) and the calibration file in its own folder (Calibration): decide reads them, never writes.

Kinds of block: decision (a week's candidates, scores, p-values, publication flags; NO outcome field), missed (a week not on file by 09:00
IST of the next session, with the reason; it can never be filled), outcome (written once, only after it matured), correction (a later data
difference, listed apart and never judged).

Signals only. Realised FDR is an empirical number, not a guarantee, and q = 0.30 is an engineering target.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

import numpy as np
import pandas as pd
from loguru import logger

from scripts import m4_inputs
from vanta import m2, m4

IST = timezone(timedelta(hours=5, minutes=30))
HORIZONS = (20, 60)                                  # no h = 5 (FORWARD_PREREG section 2)
RUNS = m4.RUNS
ARMS = (*m4.ARMS, "ungated")
M4_FEATURES = m4_inputs.M4_FEATURES                  # the object itself: the 37 inputs cannot drift
B1_PARAMS = {h: m4.B1_M4_PARAMS_BY_HORIZON[h] for h in HORIZONS}     # the tuned values committed at 50ad7fe
DEADLINE_HOUR = 9                                    # 09:00:00 IST of the next session; 09:00:01 is late
COUNTED_WEEKS_NEEDED = 52
GENESIS = "0" * 64
OUTCOME_WORDS = frozenset({"y_net", "y_gross", "outcome", "label_end_date", "entry_date", "fill_status", "realised_return",
                           "realized_return", "return", "hit", "matured_at"})
DECISION_COLUMNS = ("decision_date", "symbol", "horizon", "run", "arm", "score", "percentile", "p_value", "published", "abstained",
                    "age_only_fallback", "state_missing", "n_calibration", "effective_n")
OUTCOME_COLUMNS = ("decision_date", "symbol", "horizon", "y_net", "fill_status", "matured_at")


# Owner, 2026-12-23 04:25, fixed before any forward result exists. Open trades follow M4's label code exactly, however late, and never block
# other rows or weeks. ONLY the final verdict waits, up to this many sessions after it is due; then what is still open is valued at its last
# traded adjusted close with costs, marked UNRESOLVED_EXIT (never written to the outcome files). A second verdict line counts those trades as
# a total loss, and GO needs GO on both lines. The count is always shown.
VERDICT_WAIT_SESSIONS = 20
UNRESOLVED_EXIT = "UNRESOLVED_EXIT"
EXTRA_OUTCOME_COLUMNS = ("exit_kind", "cost_entry", "impact_rt")


def total_loss(outcomes: pd.DataFrame) -> pd.DataFrame:
    """The outcomes with every UNRESOLVED_EXIT counted as a total loss, for the verdict's second line: the whole position is lost (-100%),
    the entry cost and the entry-side impact were still paid, nothing is paid on an exit that never happened."""
    out = outcomes.copy()
    if "exit_kind" in out.columns:
        lost = out["exit_kind"] == UNRESOLVED_EXIT
        out.loc[lost, "y_net"] = -1.0 - out.loc[lost, "cost_entry"].fillna(0.0) - out.loc[lost, "impact_rt"].fillna(0.0) / 2.0
    return out


def _exit_kinds(frame: pd.DataFrame) -> dict:
    return {str(k): int(v) for k, v in frame["exit_kind"].value_counts().items()} if "exit_kind" in frame.columns else {}


def _due(frame: pd.DataFrame):
    """The day from which these outcomes may be written: the latest of the rows' matured_at (NaT on a row that never filled) and the week's
    due_date, when the provider gives one. NaT: unknown, so not yet."""
    return pd.concat([pd.to_datetime(frame[c]) for c in ("matured_at", "due_date") if c in frame.columns]).max()


def _unresolved(frame: pd.DataFrame) -> pd.DataFrame:
    """Rows of trades that were entered and have no exit yet (the provider names why). Never written down as an outcome."""
    return frame[frame["unresolved"].notna()] if "unresolved" in frame.columns else frame.iloc[:0]


def _waiting(week, horizon: int, rows: pd.DataFrame) -> list[dict]:
    return [dict(week=_day(week), horizon=int(horizon), symbol=str(r.symbol), reason=str(r.unresolved),
                 sessions_waited=int(getattr(r, "waited_sessions", 0))) for r in rows.itertuples()]


def _fills(frame: pd.DataFrame) -> dict:
    """How many rows of each fill_status: no-fill and no-data stay visible."""
    return {str(k): int(v) for k, v in frame["fill_status"].value_counts().items()}
WINDOW_DAYS = 7 * (m2.WINDOW_WEEKS + 1)


class Refused(Exception):
    """The log refuses: nothing was written (except the MISSED block of LateRefused)."""


class WeekClosed(Refused):
    """The week already has a decision or a MISSED block; it can never be written again."""


class NotMatured(Refused):
    """An outcome offered before its maturity session."""


class LateRefused(Refused):
    """Past 09:00:00 IST of the next session: the week was recorded as MISSED instead."""


def seeds(r: int) -> tuple:
    return m4.run_seeds(r)


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(Path(path).read_bytes())


def deadline_for(next_session) -> datetime:
    d = pd.Timestamp(next_session)
    return datetime(d.year, d.month, d.day, DEADLINE_HOUR, 0, 0, tzinfo=IST)


def load_holidays(path) -> tuple[set, set]:
    """(holidays, special_sessions) of one year's committed list: {year, source, holidays: [dates], special_sessions: [dates]}. Refused when
    the file is missing, malformed, its source is empty or still "TO FILL", or a date is not an ISO date inside its year."""
    path = Path(path) if path is not None else None
    if path is None or not path.is_file():
        raise Refused(f"the NSE holiday list {path} is missing; commit it from the official circular first (nothing was written)")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        year = int(data["year"])
        source = str(data["source"]).strip()
        raw = {k: list(data[k]) for k in ("holidays", "special_sessions")}
    except (ValueError, KeyError, TypeError) as exc:
        raise Refused(f"the NSE holiday list {path.name} is malformed ({exc!r})") from exc
    if not source or source.upper() == "TO FILL":
        raise Refused(f"the NSE holiday list {path.name} has source {source!r}: fill it from NSE's official circular first")
    if path.stem != f"nse_holidays_{year}":
        raise Refused(f"the NSE holiday list {path.name} states year {year}, which is not its file's year")
    out = {}
    for k, items in raw.items():
        try:
            days = {pd.Timestamp(str(x)).normalize() for x in items}
        except (ValueError, TypeError) as exc:
            raise Refused(f"the NSE holiday list {path.name}: {k} holds a bad date ({exc})") from exc
        if any(d.year != year for d in days):
            raise Refused(f"the NSE holiday list {path.name}: {k} holds a date outside {year}")
        out[k] = days
    return out["holidays"], out["special_sessions"]


def extend_calendar(base, upto, path_for) -> pd.DatetimeIndex:
    """The sessions of the data files (`base`, up to the newest file) plus, after it and through `upto`, every weekday that is not in that
    year's holiday list, plus its special sessions. Every year the extension touches must have a usable list (Refused otherwise); when
    `base` already reaches `upto` no list is read."""
    base = pd.DatetimeIndex(base).sort_values()
    upto = pd.Timestamp(upto).normalize()
    start = base[-1] + pd.Timedelta(days=1)
    if upto < start:
        return base
    days = []
    for year in range(start.year, upto.year + 1):
        holidays, special = load_holidays(path_for(year))
        lo, hi = max(start, pd.Timestamp(year=year, month=1, day=1)), min(upto, pd.Timestamp(year=year, month=12, day=31))
        weekdays = [d for d in pd.bdate_range(lo, hi) if d not in holidays]
        days += weekdays + [d for d in special if lo <= d <= hi]
    return base.append(pd.DatetimeIndex(sorted(set(days)))).sort_values().unique()


def _week_key(d) -> tuple:
    iso = pd.Timestamp(d).isocalendar()
    return int(iso[0]), int(iso[1])


def next_session_of(calendar, T) -> pd.Timestamp:
    """The first session of the calendar after T; Refused when the calendar does not hold one yet (the deadline is never guessed)."""
    later = pd.DatetimeIndex(calendar)[pd.DatetimeIndex(calendar) > pd.Timestamp(T)]
    if not len(later):
        raise Refused(f"the session calendar holds no next session after {pd.Timestamp(T).date()}; extend it first (nothing was written)")
    return pd.Timestamp(later[0]).normalize()


def is_week_last_session(calendar, T) -> bool:
    cal = pd.DatetimeIndex(calendar)
    return _week_key(next_session_of(cal, T)) != _week_key(T)


def last_completed_week_session(calendar, today) -> pd.Timestamp:
    """The newest session on or before `today` that is the last session of its week (a holiday-shortened week ends on its real last
    session). A session with no later session in the calendar is not counted: its week end is not known."""
    cal = pd.DatetimeIndex(calendar).sort_values()
    today = pd.Timestamp(today).normalize()
    ends = [pd.Timestamp(a) for a, b in zip(cal[:-1], cal[1:]) if _week_key(a) != _week_key(b) and a <= today]
    if not ends:
        raise Refused(f"no completed week in the calendar up to {today.date()}")
    return ends[-1]


def _day(x) -> str:
    return str(pd.Timestamp(x).date())


def _parquet_bytes(df: pd.DataFrame) -> bytes:
    buf = io.BytesIO()
    df.to_parquet(buf, index=False)
    return buf.getvalue()


def _json_bytes(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")


def _git_commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True,
                              timeout=20, check=True).stdout.strip()
    except Exception:  # noqa: BLE001
        return "unknown"


WATCHED_CODE = ("vanta", "scripts", "config.py")      # a tracked change here means the code that ran is not the commit named in the block


class CodeGuard:
    """Proves which code runs (FORWARD_PREREG section 5: each block carries the code commit; a code change that alters a score or a
    publication needs the owner's approval). check() returns the HEAD commit, or raises Refused when the commit is unknown or
    `git status --porcelain` shows a change to a tracked file under vanta/, scripts/ or config.py (staged or not). Untracked files and
    changes elsewhere are allowed. The hook's GIT_* variables are dropped so they cannot point the check at another repository."""

    def __init__(self, repo: Path | None = None):
        self.repo = Path(repo) if repo else Path(__file__).resolve().parents[1]

    def _git(self, *args: str) -> str:
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        try:
            got = subprocess.run(["git", "-C", str(self.repo), *args], capture_output=True, text=True, timeout=30, env=env)
        except (OSError, subprocess.SubprocessError) as exc:
            raise Refused(f"the code commit is unknown (git failed: {exc})") from exc
        if got.returncode != 0:
            raise Refused(f"the code commit is unknown (git {args[0]} failed in {self.repo}: {got.stderr.strip()[:200]})")
        return got.stdout

    def commit(self) -> str:
        sha = self._git("rev-parse", "HEAD").strip()
        if len(sha) != 40 or any(c not in "0123456789abcdef" for c in sha):
            raise Refused(f"the code commit is unknown (git printed {sha[:60]!r})")
        return sha

    def dirty(self) -> list[str]:
        out = self._git("status", "--porcelain", "--untracked-files=no", "--", *WATCHED_CODE)
        return [line[3:].strip() for line in out.splitlines() if line.strip()]

    def check(self) -> str:
        sha = self.commit()
        changed = self.dirty()
        if changed:
            raise Refused(f"tracked code changed since commit {sha[:10]}: {changed[:5]}; commit or revert it first (nothing was written)")
        return sha


def _line_hash(line: dict) -> str:
    """Hash of a calibration index line over everything but its own hash field."""
    return sha256_bytes(json.dumps({k: v for k, v in line.items() if k != "line_hash"}, sort_keys=True).encode("utf-8"))


def _block_hash(block: dict) -> str:
    return sha256_bytes(_json_bytes({k: v for k, v in block.items() if k != "block_hash"}))


# ------------------------------------------------------------------------------------------------------------------ the log
class ForwardLog:
    """Append-only, hash-chained. There is deliberately no method that deletes, rewrites, updates or fills late."""

    def __init__(self, root: Path, *, clock: Callable[[], datetime] | None = None, commit: str | None = None,
                 guard: CodeGuard | None = None):
        """guard: when given, every write first proves the code (CodeGuard.check) and the block carries that commit. Without a guard the
        commit is the one passed in (tests) or `git rev-parse HEAD`."""
        self.root = Path(root)
        self.clock = clock or (lambda: datetime.now(IST))
        self.guard = guard
        self.commit = commit or ("" if guard else _git_commit())
        self.chain_path = self.root / "chain.jsonl"
        self.files_dir = self.root / "files"
        self.pending_dir = self.root / "pending"          # data files wait here until their chain line is written
        self.abandoned_dir = self.root / "abandoned"      # leftovers of a crash, set aside (never deleted)

    # ---- reading
    def _lines(self) -> list[str]:
        if not self.chain_path.exists():
            return []
        return [l for l in self.chain_path.read_text(encoding="utf-8").splitlines() if l.strip()]

    def blocks(self) -> list[dict]:
        try:
            return [json.loads(l) for l in self._lines()]
        except ValueError as exc:
            raise Refused(f"chain.jsonl is not readable ({exc}); run verify-chain") from exc

    def now(self) -> datetime:
        return self.clock().astimezone(IST)

    def require_clean(self) -> None:
        """Refuse (before anything is read or written) when the guard finds an unknown commit or dirty tracked code."""
        if self.guard is not None:
            self.guard.check()
        self._settle()          # finish or set aside what a crash left pending, so no later read meets a missing file

    def _of(self, kind: str, week=None, horizon=None) -> list[dict]:
        return [b for b in self.blocks() if b["kind"] == kind and (week is None or b["week"] == _day(week))
                and (horizon is None or b["horizon"] == horizon)]

    def go_live(self) -> pd.Timestamp | None:
        got = [b for b in self.blocks() if b["kind"] == "golive"]
        return pd.Timestamp(got[0]["week"]) if got else None

    def record_go_live(self, date, calendar=None) -> dict:
        """The one-time go-live setting. decide refuses for any date before it, and while it is not recorded. Never backdated (a past
        go-live would let decide write permanent MISSED blocks for weeks before the log began): the date is today's IST date or later,
        and a session when the calendar covers it. A date beyond the calendar's end cannot be checked yet and is allowed."""
        if self.go_live() is not None:
            raise Refused(f"the go-live date is already recorded ({self.go_live().date()}); it is set once")
        d = pd.Timestamp(date).normalize()
        today = pd.Timestamp(self.now().date())
        if d < today:
            raise Refused(f"go-live {d.date()} is before today ({today.date()}, IST); it is never backdated (nothing was written)")
        if d > today + pd.Timedelta(days=60):
            raise Refused(f"go-live {d.date()} is more than 60 days after today ({today.date()}, IST) (nothing was written)")
        if calendar is not None:
            cal = pd.DatetimeIndex(calendar)
            if len(cal) and d <= cal.max() and d not in cal:
                raise Refused(f"go-live {d.date()} is not a session in the calendar (nothing was written)")
        return self._append("golive", d, None, None, {})

    def week_block(self, week) -> dict | None:
        got = [b for b in self.blocks() if b["week"] == _day(week) and b["kind"] in ("decision", "missed")]
        return got[0] if got else None

    def counted_weeks(self) -> list[pd.Timestamp]:
        """Weeks with all five runs at both horizons on file in time (FORWARD_PREREG section 4)."""
        return sorted(pd.Timestamp(b["week"]) for b in self._of("decision") if b["meta"].get("complete"))

    def matured_counted_weeks(self, horizon: int) -> list[pd.Timestamp]:
        """Counted weeks with nothing pending at the horizon."""
        have = {b["week"] for b in self._of("outcome", horizon=horizon) if b["meta"].get("complete")}
        return [w for w in self.counted_weeks() if _day(w) in have]

    def pending_symbols(self, week, horizon: int) -> list[str]:
        """The decided stocks of the week that have no outcome on file yet."""
        frame = self.read_decision(week)
        have = self._symbols_on_file(week, horizon)
        return sorted(set(frame.loc[frame["horizon"] == int(horizon), "symbol"].astype(str)) - have)

    def _symbols_on_file(self, week, horizon: int) -> set[str]:
        return set(self.read_outcome(week, horizon)["symbol"].astype(str)) if self._of("outcome", week, horizon) else set()

    def read_decision(self, week) -> pd.DataFrame:
        b = self.week_block(week)
        if b is None or b["kind"] != "decision":
            raise Refused(f"no decision on file for {_day(week)}")
        return self._read_block_file(b)

    def read_outcome(self, week, horizon: int) -> pd.DataFrame:
        """Every row on file for the week and horizon: one block per batch that resolved."""
        got = self._of("outcome", week, horizon)
        if not got:
            raise Refused(f"no outcome on file for {_day(week)} h{horizon}")
        return pd.concat([self._read_block_file(b) for b in got], ignore_index=True)

    def _read_block_file(self, b: dict) -> pd.DataFrame:
        (name, digest), = b["files"].items()
        data = (self.files_dir / name).read_bytes()
        if sha256_bytes(data) != digest:
            raise Refused(f"{name} fails its hash")
        return pd.read_parquet(io.BytesIO(data))

    # ---- writing (the only ways in)
    def _write_file(self, name: str, data: bytes) -> str:
        """Into the pending area; _promote moves it to files/ only after the chain line exists."""
        self.pending_dir.mkdir(parents=True, exist_ok=True)
        if (self.files_dir / name).exists():
            raise Refused(f"{name} already exists; files are never overwritten")
        with open(self.pending_dir / name, "xb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        return sha256_bytes(data)

    def _append_line(self, block: dict) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        with open(self.chain_path, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(block, sort_keys=True) + "\n")
            fh.flush()
            os.fsync(fh.fileno())

    def _promote(self, names) -> None:
        self.files_dir.mkdir(parents=True, exist_ok=True)
        for name in names:
            os.replace(self.pending_dir / name, self.files_dir / name)

    def _settle(self) -> None:
        """After a crash: a pending file whose chain line was written is moved into files/ (if its hash matches); any other pending file is
        moved, never deleted, into abandoned/<IST date>/."""
        if not self.pending_dir.is_dir():
            return
        listed = {n: d for b in self.blocks() for n, d in (b.get("files") or {}).items()}
        for f in sorted(self.pending_dir.iterdir()):
            if f.name in listed:
                if sha256_file(f) != listed[f.name]:
                    raise Refused(f"pending file {f.name} is listed in the chain but fails its hash; run verify-chain")
                self._promote([f.name])
            else:
                dest = self.abandoned_dir / self.now().date().isoformat()
                dest.mkdir(parents=True, exist_ok=True)
                target, i = dest / f.name, 1
                while target.exists():
                    target, i = dest / f"{f.name}.{i}", i + 1
                os.replace(f, target)

    def _append(self, kind: str, week, horizon, data: bytes | None, meta: dict, model_hash: str = "", calibration_hash: str = "") -> dict:
        commit = self.guard.check() if self.guard is not None else self.commit
        self._settle()
        blocks = self.blocks()
        seq = len(blocks)
        prev = blocks[-1]["block_hash"] if blocks else GENESIS
        files = {}
        if data is not None:
            name = f"{seq:05d}_{kind}_{_day(week)}" + (f"_h{horizon}" if horizon is not None else "") + ".parquet"
            files[name] = self._write_file(name, data)
        block = dict(seq=seq, kind=kind, week=_day(week), horizon=horizon, time_ist=self.now().isoformat(), commit=commit,
                     model_hash=model_hash, calibration_hash=calibration_hash, prev_hash=prev, files=files, meta=meta)
        block["block_hash"] = _block_hash(block)
        self._append_line(block)
        self._promote(list(files))
        return block

    def _check_open(self, week) -> None:
        if self.week_block(week) is not None:
            raise WeekClosed(f"week {_day(week)} is already on file ({self.week_block(week)['kind']}); it can never be written again")

    def append_decision(self, week, frame: pd.DataFrame, next_session, *, model_hash: str, calibration_hash: str,
                        calibration_outcomes_head: str = "", lost_sources=(), nsdl_gap: str = "") -> dict:
        week = pd.Timestamp(week).normalize()
        self._check_open(week)
        bad = [c for c in frame.columns if c in OUTCOME_WORDS or "outcome" in c.lower()]
        if bad:
            raise Refused(f"a decision file has no outcome field; refused columns {bad}")
        missing = [c for c in DECISION_COLUMNS if c not in frame.columns]
        if missing:
            raise Refused(f"decision frame lacks columns {missing}")
        deadline = deadline_for(next_session)
        if self.now() > deadline:
            self._append("missed", week, None, None, {"reason": f"deadline passed: the decision came at {self.now().isoformat()}, after "
                                                                 f"{deadline.isoformat()}"})
            raise LateRefused(f"after {deadline.isoformat()}: week {_day(week)} is recorded as MISSED and can never be filled")
        have = {(int(h), int(r)) for (h, r), g in frame.groupby(["horizon", "run"]) if set(g["arm"]) >= set(ARMS) and len(g)}
        complete = have == {(h, r) for h in HORIZONS for r in RUNS}
        pub = frame[frame["published"].astype(bool)]
        pub_rows = {f"{a}|{h}": int(n) for (a, h), n in pub.groupby(["arm", "horizon"]).size().items()}
        pub_runs = {f"{a}|{h}": int(n) for (a, h), n in pub.groupby(["arm", "horizon"])["run"].nunique().items()}
        meta = dict(complete=bool(complete), n_rows=int(len(frame)), n_runs_horizons=len(have), pub_rows=pub_rows, pub_run_weeks=pub_runs,
                    calibration_outcomes_head=calibration_outcomes_head)
        if lost_sources:          # owner, 2026-12-23: a lost source is written into the record
            meta["lost_sources"] = list(lost_sources)
        if nsdl_gap:              # forward amendments 8 and 9: the three FII inputs were missing this week, and why
            meta["nsdl_gap"] = str(nsdl_gap)
        return self._append("decision", week, None, _parquet_bytes(frame), meta, model_hash, calibration_hash)

    def record_missed(self, week, next_session, reason: str) -> dict:
        week = pd.Timestamp(week).normalize()
        self._check_open(week)
        deadline = deadline_for(next_session)
        if self.now() <= deadline:
            raise Refused(f"week {_day(week)} can still be decided until {deadline.isoformat()}; MISSED is written only after that")
        return self._append("missed", week, None, None, {"reason": str(reason)})

    def _check_outcome_frame(self, week, horizon: int, frame: pd.DataFrame) -> None:
        missing = [c for c in OUTCOME_COLUMNS if c not in frame.columns]
        if missing:
            raise Refused(f"outcome frame lacks columns {missing}")
        if (pd.to_datetime(frame["decision_date"]).dt.normalize() != pd.Timestamp(week).normalize()).any() \
                or (frame["horizon"].astype(int) != int(horizon)).any():
            raise Refused("outcome rows must all belong to the stated week and horizon")

    def append_outcome(self, week, horizon: int, frame: pd.DataFrame) -> dict:
        """Rows are written once, each only after it matured (the next session after its holding period ends), from the data on disk then;
        never rewritten. A week is complete when every decided stock has its row."""
        week = pd.Timestamp(week).normalize()
        b = self.week_block(week)
        if b is None or b["kind"] != "decision":
            raise Refused(f"no decision on file for {_day(week)} (missing or MISSED): no outcome can be written")
        self._check_outcome_frame(week, horizon, frame)
        symbols = frame["symbol"].astype(str)
        have = self._symbols_on_file(week, horizon)
        if not len(frame) or symbols.duplicated().any() or have & set(symbols):
            raise Refused(f"the outcome of {_day(week)} h{horizon} is already on file for {sorted(have & set(symbols))[:10]} (or the rows are "
                          "empty or repeated); outcomes are never rewritten (a later difference goes to append_correction)")
        if len(_unresolved(frame)):
            raise NotMatured(f"the outcome of {_day(week)} h{horizon} has not matured: no exit yet for "
                             f"{sorted(_unresolved(frame)['symbol'])[:10]}")
        due = _due(frame)
        if pd.isna(due) or self.now().date() < due.date():
            raise NotMatured(f"the outcome of {_day(week)} h{horizon} has not matured (matured at {due}); written only on or after that session")
        decided = self.read_decision(week)
        pending = sorted(set(decided.loc[decided["horizon"] == int(horizon), "symbol"].astype(str)) - have - set(symbols))
        return self._append("outcome", week, int(horizon), _parquet_bytes(frame),
                            dict(n_rows=int(len(frame)), matured_at=_day(due), fill_status=_fills(frame), exit_kinds=_exit_kinds(frame),
                                 complete=not pending, pending=pending), b["model_hash"], b["calibration_hash"])

    def append_correction(self, week, horizon: int, frame: pd.DataFrame, note: str) -> dict:
        """A later data difference found on a re-read: listed apart, reported, never judged."""
        week = pd.Timestamp(week).normalize()
        if not self._of("outcome", week, horizon):
            raise Refused(f"no outcome on file for {_day(week)} h{horizon}: nothing to correct")
        self._check_outcome_frame(week, horizon, frame)
        return self._append("correction", week, int(horizon), _parquet_bytes(frame), dict(n_rows=int(len(frame)), note=str(note)))

    # ---- verification
    def verify_chain(self, head_file: Path | None = None, calibration=None) -> list[str]:
        return self.verify_chain_report(head_file, calibration)[0]

    def verify_chain_report(self, head_file: Path | None = None, calibration=None) -> tuple[list[str], list[str]]:
        """(problems, warnings). A leftover of a crash (a pending file, a file set aside in abandoned/) is a warning: the chain itself is
        intact. Everything else is a problem."""
        problems: list[str] = []
        warnings: list[str] = []
        listed: set[str] = set()
        prev, seen, anchors = GENESIS, [], []
        for i, line in enumerate(self._lines()):
            try:
                b = json.loads(line)
            except ValueError as exc:
                problems.append(f"block line {i}: not readable ({exc})")
                break
            if b.get("block_hash") != _block_hash(b):
                problems.append(f"block {i}: block hash does not match its content")
            if b.get("seq") != i:
                problems.append(f"block {i}: sequence number {b.get('seq')} (a block was removed, added or moved)")
            if b.get("prev_hash") != prev:
                problems.append(f"block {i}: previous hash does not link to block {i - 1}")
            prev = b.get("block_hash", "")
            seen.append(b.get("block_hash"))
            if b.get("kind") == "decision" and (b.get("meta") or {}).get("calibration_outcomes_head"):
                anchors.append((i, b["meta"]["calibration_outcomes_head"]))
            for name, digest in (b.get("files") or {}).items():
                listed.add(name)
                path = self.files_dir / name
                if not path.exists() and (self.pending_dir / name).exists():
                    path = self.pending_dir / name
                    warnings.append(f"pending file {name} is listed in the chain but not yet moved into files/ (the next write completes it)")
                if not path.exists():
                    problems.append(f"block {i}: file {name} is missing")
                elif sha256_file(path) != digest:
                    problems.append(f"block {i}: file {name} fails its hash")
        if self.files_dir.is_dir():
            for f in sorted(self.files_dir.iterdir()):
                if f.name not in listed:
                    problems.append(f"file {f.name} is not in the chain")
        if self.pending_dir.is_dir():
            for f in sorted(self.pending_dir.iterdir()):
                if f.name not in listed:
                    warnings.append(f"pending file {f.name} has no chain line (a crash before it was written); the next write sets it aside")
        if self.abandoned_dir.is_dir():
            for f in sorted(p for p in self.abandoned_dir.rglob("*") if p.is_file()):
                warnings.append(f"abandoned file set aside after a crash (kept, never deleted): {f.relative_to(self.root).as_posix()}")
        if calibration is not None:
            problems += [f"calibration: {x}" for x in calibration.verify()] if anchors or calibration.manifest_path.exists() else []
            if anchors:
                heads = {GENESIS, *[b["line_hash"] for b in calibration._batches() if "line_hash" in b]}
                for i, head in anchors:
                    if head not in heads:
                        problems.append(f"block {i}: its calibration outcomes anchor is not in the calibration index (a line was dropped or rewritten)")
        if head_file is not None:
            try:
                head = Path(head_file).read_text(encoding="utf-8").strip()
            except OSError:
                head = ""
            if head not in seen:
                problems.append("the committed head file names no block of the chain")
        return problems, warnings

    def write_head(self, path: Path) -> str:
        """The latest block hash, for the committed head file (the owner commits it; a pushed commit is the outside evidence)."""
        blocks = self.blocks()
        if not blocks:
            raise Refused("the log is empty: no head to write")
        head = blocks[-1]["block_hash"]
        Path(path).write_text(head + "\n", encoding="utf-8")
        return head


# ------------------------------------------------------------------------------------------------------------------ models
def _default_loader(path: Path):
    from catboost import CatBoostRegressor
    return CatBoostRegressor().load_model(str(path))


class ModelStore:
    """The year-Y models for h = 20 and 60: 5 runs x 5 seeds (5r to 5r+4) = 50 files and a manifest of SHA-256 hashes. Fitted once,
    before the year's first decision, never refitted (there is no force argument)."""

    def __init__(self, root: Path, *, cols=None, loader: Callable | None = None):
        self.root = Path(root)
        self.cols = list(cols if cols is not None else M4_FEATURES)
        self.loader = loader or _default_loader

    def dir(self, year: int) -> Path:
        return self.root / str(int(year))

    def exists(self, year: int) -> bool:
        return (self.dir(year) / "manifest.json").exists()

    def model_hash(self, year: int) -> str:
        return sha256_file(self.dir(year) / "manifest.json")

    def fit(self, year: int, trainer: Callable[[int, int, int, Path], None], training_panel: pd.DataFrame, *,
            guard: CodeGuard | None = None, provenance: dict | None = None) -> str:
        """trainer(horizon, run, seed, dest) writes one model file. `provenance` (R24-6): extra manifest fields, the year-boundary source
        and the SHA-256 of the holiday list when the boundary came from it. Refuses if the year's models exist or any input is empty over the
        training panel. Written to a temporary folder and renamed, so a refusal or a failure leaves no half set."""
        if guard is not None:
            guard.check()
        if self.dir(year).exists():
            raise Refused(f"the {year} models already exist; they are never refitted")
        if not len(training_panel):
            raise Refused("the training panel is empty")
        empty = [c for c in self.cols if c not in training_panel.columns or not training_panel[c].notna().any()]
        if empty:
            raise Refused(f"inputs empty over the training panel: {empty}")
        tmp = self.root / f"{int(year)}.partial"
        if tmp.exists():
            raise Refused(f"{tmp.name} exists from an interrupted fit; remove it by hand after looking at it")
        tmp.mkdir(parents=True)
        try:
            files = {}
            for h in HORIZONS:
                for r in RUNS:
                    for s in seeds(r):
                        name = f"h{h}_r{r}_s{s}.model"
                        trainer(h, r, s, tmp / name)
                        files[name] = sha256_file(tmp / name)
            manifest = dict(year=int(year), cols=self.cols, horizons=list(HORIZONS), runs=list(RUNS), files=files,
                            params={str(h): B1_PARAMS[h] for h in HORIZONS})
            if provenance:
                manifest.update(provenance)
            (tmp / "manifest.json").write_bytes(_json_bytes(manifest))
            tmp.rename(self.dir(year))
        except BaseException:
            shutil.rmtree(tmp, ignore_errors=True)
            raise
        return self.model_hash(year)

    def verify(self, year: int) -> list[str]:
        if not self.exists(year):
            return [f"no models for {year}"]
        man = json.loads((self.dir(year) / "manifest.json").read_text(encoding="utf-8"))
        problems = []
        for name, digest in man["files"].items():
            f = self.dir(year) / name
            if not f.exists():
                problems.append(f"model file {name} is missing")
            elif sha256_file(f) != digest:
                problems.append(f"model file {name} fails its hash")
        extra = {f.name for f in self.dir(year).iterdir()} - set(man["files"]) - {"manifest.json"}
        problems += [f"file {n} is not in the manifest" for n in sorted(extra)]
        return problems

    def load(self, year: int, horizon: int, run: int) -> list:
        return [self.loader(self.dir(year) / f"h{horizon}_r{run}_s{s}.model") for s in seeds(run)]


# ------------------------------------------------------------------------------------------------------------------ calibration
class Calibration:
    """The 2026 calibration file (FORWARD_PREREG section 3): scores of the weeks from 2026-01-02 to the last week before go-live, made with
    the 2027 models. Its own folder, never the log. Hashed before the first decision; outcomes appended as they mature, never revised.
    This class computes nothing from outcome values: it stores and joins them for the gate only."""

    def __init__(self, root: Path, *, clock: Callable[[], datetime] | None = None):
        self.root = Path(root)
        self.clock = clock or (lambda: datetime.now(IST))
        self.scores_path = self.root / "scores.parquet"
        self.manifest_path = self.root / "manifest.json"
        self.index_path = self.root / "outcomes.jsonl"

    def build(self, scores: pd.DataFrame, last_week) -> str:
        need = {"decision_date", "symbol", "horizon", "run", "b1", "regime_posterior", "hmm_version"}
        if need - set(scores.columns):
            raise Refused(f"calibration scores lack columns {sorted(need - set(scores.columns))}")
        if self.manifest_path.exists() or self.scores_path.exists():
            raise Refused("the calibration file already exists; it is never rebuilt")
        if pd.to_datetime(scores["decision_date"]).max() > pd.Timestamp(last_week):
            raise Refused("calibration scores run past the stated last week")
        self.root.mkdir(parents=True, exist_ok=True)
        data = _parquet_bytes(scores.assign(regime_posterior=[list(map(float, x)) for x in scores["regime_posterior"]]))
        with open(self.scores_path, "xb") as fh:
            fh.write(data)
        manifest = dict(hash=sha256_bytes(data), last_week=_day(last_week), rows=int(len(scores)),
                        built_ist=self.clock().astimezone(IST).isoformat())
        self.manifest_path.write_text(json.dumps(manifest, sort_keys=True), encoding="utf-8")
        return manifest["hash"]

    def hash(self) -> str:
        return json.loads(self.manifest_path.read_text(encoding="utf-8"))["hash"]

    def _batches(self) -> list[dict]:
        if not self.index_path.exists():
            return []
        out = []
        for i, l in enumerate(self.index_path.read_text(encoding="utf-8").splitlines()):
            if l.strip():
                try:
                    out.append(json.loads(l))
                except ValueError:
                    raise Refused(f"the calibration index {self.index_path.name}: line {i + 1} cannot be read (a write cut short?); "
                                  "nothing was changed, the file needs the owner's repair") from None
        return out

    def _set_aside_orphan(self) -> None:
        """A kill between a batch file and its index line leaves a file no line names. Only when that is the single such file and carries
        the next number is it moved aside (kept, not deleted) so the batch can be written again; anything else is left and reported."""
        batches = self._batches()
        listed = {b.get("file") for b in batches}
        loose = sorted(f.name for f in self.root.glob("outcomes_*.parquet") if f.name not in listed)
        if not loose:
            return
        if loose != [f"outcomes_{len(batches):04d}.parquet"]:
            raise Refused(f"calibration batch file(s) {', '.join(loose)} are not in the index and are not the trace of one interrupted "
                          "write; nothing was changed, they need the owner's look")
        aside = self.root / f"{loose[0]}.orphan-{self.clock().astimezone(IST):%Y%m%d%H%M%S%f}"
        os.replace(self.root / loose[0], aside)
        logger.warning("calibration: {} was written but never entered in the index (an interrupted run); kept as {}", loose[0], aside.name)

    def outcomes_head(self) -> str:
        """The hash of the newest index line (GENESIS before any batch): each decision block records it, so the whole index is anchored."""
        b = self._batches()
        return b[-1].get("line_hash", "") if b else GENESIS

    def verify(self) -> list[str]:
        if not self.manifest_path.exists() or not self.scores_path.exists():
            return ["the calibration file is missing"]
        problems = []
        if sha256_file(self.scores_path) != self.hash():
            problems.append("calibration scores fail their hash")
        prev, listed = GENESIS, set()
        for i, b in enumerate(self._batches()):
            listed.add(b.get("file"))
            f = self.root / b["file"]
            if not f.exists() or sha256_file(f) != b["sha256"]:
                problems.append(f"calibration outcome batch {b['file']} is missing or fails its hash")
            if b.get("line_hash") != _line_hash(b):
                problems.append(f"calibration index line {i}: its hash does not match its content")
            if b.get("prev_hash") != prev:
                problems.append(f"calibration index line {i}: previous hash does not link (a line was dropped or moved)")
            prev = b.get("line_hash", "")
        for f in sorted(self.root.glob("outcomes_*.parquet")):
            if f.name not in listed:
                problems.append(f"calibration outcome batch {f.name} is not in the index (its line was dropped)")
        return problems

    def append_outcomes(self, outcomes: pd.DataFrame) -> None:
        missing = [c for c in OUTCOME_COLUMNS if c not in outcomes.columns]
        if missing:
            raise Refused(f"calibration outcomes lack columns {missing}")
        due = _due(outcomes)
        if pd.isna(due) or self.clock().astimezone(IST).date() < due.date():
            raise Refused(f"calibration outcomes have not matured (matured at {due})")
        key = ["decision_date", "symbol", "horizon"]
        scores = pd.read_parquet(self.scores_path, columns=key).drop_duplicates()
        new = outcomes[key].assign(decision_date=lambda d: pd.to_datetime(d["decision_date"]))
        if len(new.merge(scores, on=key)) != len(new.drop_duplicates()):
            raise Refused("calibration outcomes for rows that are not in the calibration scores")
        have = self._existing_keys()
        if len(have) and len(new.merge(have, on=key)):
            raise Refused("some calibration outcomes are already on file; they are never revised")
        self._set_aside_orphan()
        n = len(self._batches())
        name = f"outcomes_{n:04d}.parquet"
        data = _parquet_bytes(outcomes[[*OUTCOME_COLUMNS, *(c for c in EXTRA_OUTCOME_COLUMNS if c in outcomes.columns)]])
        with open(self.root / name, "xb") as fh:
            fh.write(data)
        line = dict(file=name, sha256=sha256_bytes(data), rows=int(len(outcomes)), fill_status=_fills(outcomes), exit_kinds=_exit_kinds(outcomes),
                    prev_hash=self.outcomes_head())
        line["line_hash"] = _line_hash(line)
        with open(self.index_path, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(line, sort_keys=True) + "\n")

    def _existing_keys(self) -> pd.DataFrame:
        parts = [pd.read_parquet(self.root / b["file"], columns=["decision_date", "symbol", "horizon"]) for b in self._batches()]
        if not parts:
            return pd.DataFrame(columns=["decision_date", "symbol", "horizon"])
        out = pd.concat(parts, ignore_index=True)
        out["decision_date"] = pd.to_datetime(out["decision_date"])
        return out

    def frame(self) -> pd.DataFrame:
        """Scores joined to the outcomes that have arrived (y_net, fill_status, matured_at; NaN / NaT until then): the gate's input."""
        s = pd.read_parquet(self.scores_path)
        s["decision_date"] = pd.to_datetime(s["decision_date"])
        parts = [pd.read_parquet(self.root / b["file"]) for b in self._batches()]
        if not parts:
            return s.assign(y_net=np.nan, fill_status="PENDING", matured_at=pd.NaT)
        o = pd.concat(parts, ignore_index=True)[["decision_date", "symbol", "horizon", "y_net", "fill_status", "matured_at"]]
        o["decision_date"] = pd.to_datetime(o["decision_date"])
        o["matured_at"] = pd.to_datetime(o["matured_at"])
        out = s.merge(o, on=["decision_date", "symbol", "horizon"], how="left")
        out["fill_status"] = out["fill_status"].fillna("PENDING")
        return out


# ------------------------------------------------------------------------------------------------------------------ decide
def _log_rows(log: ForwardLog, T: pd.Timestamp, h: int, r: int) -> pd.DataFrame:
    """The log's own earlier weeks as gate input for (h, r): arm a's raw score, the regime posterior stored with the decision and the
    outcome once one is on file (NaN / NaT until then, so the gate ignores it)."""
    parts = []
    since = T - pd.Timedelta(days=WINDOW_DAYS)
    for b in log._of("decision"):
        w = pd.Timestamp(b["week"])
        if not (since < w < T):
            continue
        f = log.read_decision(w)
        f = f[(f["horizon"] == h) & (f["run"] == r) & (f["arm"] == "a")]
        if f.empty:
            continue
        rows = pd.DataFrame({"decision_date": w, "symbol": f["symbol"].to_numpy(), "horizon": h, "b1": f["score"].to_numpy(float)})
        pi = [list(map(float, x)) for x in f[["pi0", "pi1", "pi2"]].to_numpy()] if "pi0" in f else [[np.nan] * 3] * len(f)
        rows["regime_posterior"] = pi
        rows["hmm_version"] = f["hmm_version"].to_numpy() if "hmm_version" in f else None
        out = log._of("outcome", w, h)
        if out:
            o = log.read_outcome(w, h)[["symbol", "y_net", "fill_status", "matured_at"]]
            rows = rows.merge(o, on="symbol", how="left")
            rows["fill_status"] = rows["fill_status"].fillna("PENDING")
        else:
            rows = rows.assign(y_net=np.nan, fill_status="PENDING", matured_at=pd.NaT)
        parts.append(rows)
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()


def _score(models: ModelStore, year: int, h: int, r: int, X: pd.DataFrame) -> np.ndarray:
    """Run r's B1: the mean of its five seed models; a row with every input missing scores NaN (never a model output on an all-NaN vector)."""
    cols = models.cols
    preds = np.array([np.asarray(m.predict(X[cols].to_numpy(float)), float) for m in models.load(year, h, r)])
    b1 = preds.mean(axis=0)
    b1[X[cols].isna().all(axis=1).to_numpy()] = np.nan
    return b1


def _refuse_inputs(X: pd.DataFrame, cols, may_be_empty=()) -> bool:
    """Refused if an input is missing or empty. `may_be_empty` (forward amendments 8 and 9): these may be empty, all together or none; True if
    they are."""
    miss = [c for c in cols if c not in X.columns]
    if miss:
        raise Refused(f"inputs missing from the candidate table: {miss}")
    if not len(X) or "symbol" not in X.columns:
        raise Refused("the candidate table is empty")
    empty = [c for c in cols if not X[c].notna().any()]
    gap = bool(may_be_empty) and set(may_be_empty) <= set(empty)
    if gap:
        empty = [c for c in empty if c not in may_be_empty]
    if empty:
        raise Refused(f"inputs empty over the candidates: {empty}")
    return gap


def _may_be_empty(provider, T) -> tuple:
    """Forward amendment 8: the inputs that may be missing on T, because the day before it is proven to have no NSDL figure (a committed list).
    The real provider always answers; synthetic ones need not."""
    ask = getattr(provider, "may_be_empty", None)
    return tuple(ask(T)) if ask else ()


def _features(provider, T, h: int, cols, may_be_empty=()) -> tuple[pd.DataFrame, bool]:
    """(the inputs, whether those of `may_be_empty` are missing). The provider hears of the allowance only when there is one."""
    X = provider.features(T, h, may_be_empty=may_be_empty) if may_be_empty else provider.features(T, h)
    X = X.reset_index(drop=True)
    return X, _refuse_inputs(X, cols, may_be_empty)


def _require_refresh(provider, *what, **kw) -> list:
    """DECIDE-GATE: the data side proves that a finished refresh with a passed history guard stands behind what is about to be read (raises
    Refused otherwise; returns the sources recorded as lost). The real provider always has it; synthetic ones have no refresh to prove."""
    gate = getattr(provider, "require_refresh", None)
    return gate(*what, **kw) if gate else []


def decide(T, *, log: ForwardLog, provider, models: ModelStore, calibration: Calibration) -> dict:
    """The weekly decision for decision date T (the last session of the week), on the published-by rule. `provider` supplies the data
    side (sessions(upto), last_price_date, inputs_fresh, universe_available, features(T, h), regime(T, h)); see scripts/run_forward_log.py for
    the real one. Refuses (writing nothing) if the week is closed, the inputs are stale or empty, prices after T are on disk, the year's
    models or the calibration file fail their hashes, or the year's universe file is missing. After 09:00:00 IST of the next session the
    week is recorded as MISSED and LateRefused is raised."""
    log.require_clean()
    T = pd.Timestamp(T).normalize()
    calendar = pd.DatetimeIndex(provider.sessions(upto=T + pd.Timedelta(days=14)))     # the files plus the holiday list; Refused if unusable
    if T not in calendar:
        raise Refused(f"{T.date()} is not a session in the calendar (nothing was written)")
    nxt = next_session_of(calendar, T)                     # a real session, never a guess; Refused when the calendar ends at T
    if not is_week_last_session(calendar, T):
        raise Refused(f"{T.date()} is not the last session of its week (nothing was written)")
    live = log.go_live()
    if live is None:
        raise Refused("no go-live date is recorded; run go-live --date first (nothing was written)")
    if T < live:
        raise Refused(f"{T.date()} is before the go-live date {live.date()} (nothing was written)")
    log._check_open(T)
    deadline = deadline_for(nxt)
    if log.now() > deadline:
        log._append("missed", T, None, None, {"reason": f"deadline passed: no decision was on file by {deadline.isoformat()}"})
        raise LateRefused(f"after {deadline.isoformat()}: week {_day(T)} is recorded as MISSED and can never be filled")
    last = pd.Timestamp(provider.last_price_date()).normalize()
    if last > T:
        raise Refused(f"prices after T are on disk (last price date {last.date()} > {T.date()})")
    lost = _require_refresh(provider, T)          # after the deadline check, so a refusal before it can simply be retried
    if last < T or not provider.inputs_fresh(T):
        raise Refused(f"stale input: last price date {last.date()}, decision date {T.date()}")
    year = T.year
    if not models.exists(year):
        raise Refused(f"no models for {year}")
    bad = models.verify(year)
    if bad:
        raise Refused(f"the {year} model files fail their hashes: {bad[:3]}")
    bad = calibration.verify()
    if bad:
        raise Refused(f"the calibration file fails its hash: {bad[:3]}")
    if not provider.universe_available(year):
        raise Refused(f"the {year} universe file is missing")
    cal = calibration.frame()
    cols = models.cols
    names, reason = _may_be_empty(provider, T), "no figure that day (proven and listed)"
    outage = getattr(provider, "nsdl_outage", None)
    if not names and outage:          # forward amendment 9: for the weekly decision only, never for a calibration week
        names, reason = outage(T, lost)
    nsdl_gap = ""
    out = []
    for h in HORIZONS:
        X, gap = _features(provider, T, h, cols, names)
        nsdl_gap = reason if gap else nsdl_gap
        pi, version = provider.regime(T, h)
        symbols = X["symbol"].to_numpy()
        for r in RUNS:
            b1 = _score(models, year, h, r, X)
            today = pd.DataFrame({"decision_date": T, "symbol": symbols, "horizon": h, "b1": b1, "y_net": np.nan,
                                  "fill_status": "PENDING", "matured_at": pd.NaT, "hmm_version": version})
            today["regime_posterior"] = [list(pi)] * len(today)
            hist = [cal[(cal["horizon"] == h) & (cal["run"] == r) & (cal["decision_date"] > T - pd.Timedelta(days=WINDOW_DAYS))
                        & (cal["decision_date"] < T)].drop(columns=["run"]), _log_rows(log, T, h, r)]
            cands = pd.concat([x for x in hist if len(x)] + [today], ignore_index=True)
            logs = m2.run_m2_arms(cands, [T])
            raw = dict(zip(symbols, b1))
            for arm in ARMS:
                g = logs[arm]
                g = g[g["decision_date"] == T]
                f = pd.DataFrame({"decision_date": T, "symbol": g["symbol"].to_numpy(), "horizon": h, "run": r, "arm": arm,
                                  "score": [raw[s] for s in g["symbol"]], "percentile": g["score"].to_numpy(float),
                                  "p_value": g["p_value"].to_numpy(float) if "p_value" in g else np.nan,
                                  "published": g["published"].to_numpy(bool)})
                for c, default in (("abstained", False), ("age_only_fallback", False), ("state_missing", False),
                                   ("n_calibration", np.nan), ("effective_n", np.nan)):
                    f[c] = g[c].to_numpy() if c in g else default
                f["pi0"], f["pi1"], f["pi2"] = pi[0], pi[1], pi[2]
                f["hmm_version"] = version
                out.append(f)
    frame = pd.concat(out, ignore_index=True)
    return log.append_decision(T, frame, nxt, model_hash=models.model_hash(year), calibration_hash=calibration.hash(),
                               calibration_outcomes_head=calibration.outcomes_head(), lost_sources=lost, nsdl_gap=nsdl_gap)


# ------------------------------------------------------------------------------------------------------------------ calibrate, mature
def calibrate(cal: Calibration, models: ModelStore, provider, weeks, *, model_year: int, guard: CodeGuard | None = None) -> str:
    """Score the weeks (2026-01-02 up to the last week before go-live) with the `model_year` models (the 2027 models) into the calibration
    folder, under the published-by rule the provider applies. Refuses if the file exists or the models fail their hashes. Writes nothing to
    the log. Computes no FDR, return or publication figure."""
    if guard is not None:
        guard.check()
    _require_refresh(provider, max(weeks) if len(weeks) else None, True)
    if cal.manifest_path.exists() or cal.scores_path.exists():
        raise Refused("the calibration file already exists; it is never rebuilt")
    if not models.exists(model_year):
        raise Refused(f"no models for {model_year}")
    bad = models.verify(model_year)
    if bad:
        raise Refused(f"the {model_year} model files fail their hashes (model check): {bad[:3]}")
    weeks = [pd.Timestamp(w).normalize() for w in weeks]
    if not weeks:
        raise Refused("no weeks to score")
    parts = []
    for T in weeks:
        names = _may_be_empty(provider, T)          # a proven day only: an outage never opens a calibration week (forward amendment 9)
        for h in HORIZONS:
            X, _ = _features(provider, T, h, models.cols, names)
            pi, version = provider.regime(T, h)
            for r in RUNS:
                parts.append(pd.DataFrame({"decision_date": T, "symbol": X["symbol"].to_numpy(), "horizon": h, "run": r,
                                           "b1": _score(models, model_year, h, r, X), "regime_posterior": [list(pi)] * len(X),
                                           "hmm_version": version}))
    return cal.build(pd.concat(parts, ignore_index=True), last_week=max(weeks))


def mature_calibration(cal: Calibration, provider, *, guard: CodeGuard | None = None) -> dict:
    """Append the calibration weeks' outcomes as they mature (never revised): one batch per (week, horizon) the data can give now."""
    if guard is not None:
        guard.check()
    _require_refresh(provider, newest=True)
    s = pd.read_parquet(cal.scores_path, columns=["decision_date", "horizon"]).drop_duplicates()
    have = cal._existing_keys()
    done = {(pd.Timestamp(d), str(x), int(h)) for d, x, h in zip(have["decision_date"], have["symbol"], have["horizon"])}
    scored: dict = {}
    every = pd.read_parquet(cal.scores_path, columns=["decision_date", "symbol", "horizon"]).drop_duplicates()
    for d, x, h in zip(every["decision_date"], every["symbol"], every["horizon"]):
        scored.setdefault((pd.Timestamp(d), int(h)), set()).add(str(x))
    written = not_yet = already = 0
    waiting: list = []
    for d, h in sorted((pd.Timestamp(d), int(h)) for d, h in zip(s["decision_date"], s["horizon"])):
        left = {x for x in scored[(d, h)] if (d, x, h) not in done}
        if not left:
            already += 1
            continue
        frame = provider.outcomes(d, h)
        if frame is None:
            not_yet += 1
            continue
        open_ = _unresolved(frame)
        waiting += _waiting(d, h, open_)
        # row by row: what is resolved and not yet on file; a scored row the data no longer gives stays pending, and is named
        waiting += [{"week": _day(d), "horizon": h, "symbol": x, "sessions_waited": None, "reason": "the data no longer gives the stock"}
                    for x in sorted(left - set(frame["symbol"].astype(str)))]
        frame = frame[frame["symbol"].astype(str).isin(left - set(open_["symbol"].astype(str)))]
        if not len(frame):
            not_yet += 1
            continue
        try:
            cal.append_outcomes(frame)
            written += 1
        except Refused as exc:
            if "matured" not in str(exc):
                raise
            not_yet += 1
    return {"written": written, "not_yet": not_yet, "already": already, **({"waiting": waiting} if waiting else {})}


def mature(log: ForwardLog, provider) -> dict:
    """Write each decided week's outcome rows as they resolve, from the data the provider reads now. Never rewrites one, never asks about a
    MISSED week. `waiting` names every row that could not be written and since how many sessions."""
    log.require_clean()
    _require_refresh(provider, newest=True)
    out = {"written": 0, "not_yet": 0, "already": 0}
    waiting: list = []
    for b in log._of("decision"):
        w = pd.Timestamp(b["week"])
        for h in HORIZONS:
            left = set(log.pending_symbols(w, h))
            if not left:
                out["already"] += 1
                continue
            frame = provider.outcomes(w, h)
            if frame is None:
                out["not_yet"] += 1
                continue
            open_ = _unresolved(frame)
            open_ = open_[open_["symbol"].astype(str).isin(left)]
            waiting += _waiting(w, h, open_)
            gone = left - set(frame["symbol"].astype(str))
            waiting += [dict(week=_day(w), horizon=int(h), symbol=s, reason="the data no longer gives the stock", sessions_waited=0)
                        for s in sorted(gone)]
            ready = frame[frame["symbol"].astype(str).isin(left - set(open_["symbol"].astype(str)))]
            if not len(ready):
                out["not_yet"] += 1
                continue
            try:
                log.append_outcome(w, h, ready)
                out["written"] += 1
            except NotMatured:
                out["not_yet"] += 1
    return {**out, **({"waiting": waiting} if waiting else {})}


def _open_weeks(log: ForwardLog, horizon: int) -> set:
    """Weeks with an outcome block and stocks still pending, from the blocks' counts alone."""
    done = {b["week"] for b in log._of("outcome", horizon=horizon) if b["meta"].get("complete")}
    return {b["week"] for b in log._of("outcome", horizon=horizon)} - done


def open_trades(log: ForwardLog, horizon: int) -> list[tuple[pd.Timestamp, str]]:
    """(week, stock) of the judged weeks (the first COUNTED_WEEKS_NEEDED counted) that have no outcome row on file."""
    return [(w, s) for w in log.counted_weeks()[:COUNTED_WEEKS_NEEDED] for s in log.pending_symbols(w, horizon)]


def verdict_rows(log: ForwardLog, provider, horizon: int) -> dict:
    """The rows the verdict is computed on, per the owner's rule of 2026-12-23 04:25: {"line1", "line2" (UNRESOLVED_EXIT as a total loss),
    "unresolved", "circuit_marks_removed" (forward amendment 6: a count beside the verdict, or why it is not available; it changes no row)}.
    Reads the log and the data, writes nothing. Refused while the verdict is not due or still waiting for open trades."""
    log.require_clean()
    _require_refresh(provider, newest=True)          # any adjusted file at the newest date passes the date guard below: a half rebuild must not
    weeks = log.counted_weeks()[:COUNTED_WEEKS_NEEDED]
    if len(weeks) < COUNTED_WEEKS_NEEDED:
        raise Refused(f"h{horizon}: {len(weeks)} of {COUNTED_WEEKS_NEEDED} counted weeks on file; no verdict before that")
    sessions = pd.DatetimeIndex(provider.sessions())
    due = sessions.get_indexer([weeks[-1]])[0] + int(horizon) + 1          # the session on which the last judged week is due
    if due >= len(sessions):
        raise Refused(f"h{horizon}: the last judged week ({_day(weeks[-1])}) is not due yet")
    waited = len(sessions) - 1 - due
    last = provider.adjusted_last_date()          # a lagging rebuild would make a stock that traded again look like it never did
    if last is None or pd.Timestamp(last) < sessions[-1]:
        have = "there is no adjusted price file" if last is None else f"the adjusted prices end on {_day(last)}"
        raise Refused(f"h{horizon}: {have} but the newest session is {_day(sessions[-1])}: rebuild them first")
    pending = open_trades(log, horizon)
    if pending and waited < VERDICT_WAIT_SESSIONS:
        raise Refused(f"h{horizon}: {len(pending)} open trade(s); the verdict waits up to {VERDICT_WAIT_SESSIONS} sessions after it is due "
                      f"({waited} passed): {', '.join(f'{_day(w)} {s}' for w, s in pending[:20])}")
    parts = []
    for w in weeks:
        have = [log.read_outcome(w, horizon)] if log._of("outcome", w, horizon) else []
        left = set(log.pending_symbols(w, horizon))
        if left:
            frame = provider.outcomes(w, horizon, close_open=True)
            rows = None if frame is None else frame[frame["symbol"].astype(str).isin(left)]
            stuck = left if rows is None else (left - set(rows["symbol"].astype(str))) | set(_unresolved(rows)["symbol"].astype(str))
            if stuck:          # never dropped, never guessed
                raise Refused(f"h{horizon}: week {_day(w)}: no value can be read for {sorted(stuck)[:20]}; repair the data first (a stock first sold today can be read from the next session)")
            have.append(rows)
        parts += have
    line1 = pd.concat(parts, ignore_index=True)
    lost = int((line1["exit_kind"] == UNRESOLVED_EXIT).sum()) if "exit_kind" in line1.columns else 0
    try:          # a count only: its failure never blocks or changes the verdict
        removed = provider.circuit_marks_removed(sessions, weeks[0], sessions[due])
    except Exception as exc:                                    # noqa: BLE001
        removed = {"not_available": f"{type(exc).__name__}: {exc}"}
    return {"line1": line1, "line2": total_loss(line1), "unresolved": lost, "circuit_marks_removed": removed}


def both_go(line1_go: bool, line2_go: bool) -> bool:
    """GO needs GO on both verdict lines (owner, 2026-12-23 04:25)."""
    return bool(line1_go) and bool(line2_go)


def recheck(log: ForwardLog, provider) -> dict:
    """Re-read the data for outcomes already on file. A difference goes to the corrections list (once per distinct content); the outcome
    itself is never changed and corrections are never judged."""
    log.require_clean()
    _require_refresh(provider)
    out = {"corrections": 0, "same": 0}
    vanished: list = []
    for w, h in sorted({(pd.Timestamp(b["week"]), int(b["horizon"])) for b in log._of("outcome")}):
        new = provider.outcomes(w, h)
        if new is None:
            continue
        on_file = log._symbols_on_file(w, h)
        gone = sorted(set(on_file) - set(new["symbol"].astype(str)))
        if gone:          # listed for the owner, never dropped silently; the stored outcome stands
            vanished.append({"week": _day(w), "horizon": h, "symbols": gone})
        new = new[new["symbol"].astype(str).isin(on_file)]
        if not len(new):
            continue
        cols = [c for c in OUTCOME_COLUMNS if c not in ("matured_at",)]
        listed = [log.read_outcome(w, h)] + [log._read_block_file(c) for c in log._of("correction", w, h)]
        current = pd.concat(listed, ignore_index=True).drop_duplicates("symbol", keep="last")
        if _same_outcome(new, current[current["symbol"].isin(new["symbol"])], cols):             # against the last value listed (the stored outcome if none), so a flip back is listed
            out["same"] += 1
            continue
        log.append_correction(w, h, new, note="re-read after the outcome was written; differs from the last version on file")
        out["corrections"] += 1
    return {**out, **({"vanished": vanished} if vanished else {})}


def _same_outcome(a: pd.DataFrame, b: pd.DataFrame, cols) -> bool:
    key = ["decision_date", "symbol", "horizon"]
    m = a[cols].merge(b[cols], on=key, how="outer", suffixes=("_a", "_b"), indicator=True)
    if (m["_merge"] != "both").any():
        return False
    ya, yb = m["y_net_a"].to_numpy(float), m["y_net_b"].to_numpy(float)
    return bool(np.array_equal(np.isnan(ya), np.isnan(yb)) and np.allclose(np.nan_to_num(ya), np.nan_to_num(yb), atol=1e-12, rtol=0)
                and (m["fill_status_a"] == m["fill_status_b"]).all())


# ------------------------------------------------------------------------------------------------------------------ interim, judge
def interim(log: ForwardLog) -> str:
    """The counts-only summary of FORWARD_PREREG section 6, headed "interim, not a verdict". Built from the chain's block metadata only:
    it never opens an outcome file, so no outcome value can reach it."""
    blocks = log.blocks()
    dec = [b for b in blocks if b["kind"] == "decision"]
    missed = [b for b in blocks if b["kind"] == "missed"]
    outs = [b for b in blocks if b["kind"] == "outcome"]
    corr = [b for b in blocks if b["kind"] == "correction"]
    rows = sum(int(b["meta"].get("n_rows", 0)) for b in blocks)
    L = ["Interim, not a verdict", "", "Counts only. No figure here is computed from an outcome value.", "",
         f"Go-live: {log.go_live().date() if log.go_live() is not None else 'not recorded'}", f"Weeks on file: {len(dec)}", f"Counted weeks (all five runs at both horizons, in time): {sum(1 for b in dec if b['meta'].get('complete'))}",
         f"Missed weeks: {len(missed)}"]
    L += [f"  {b['week']}: {b['meta'].get('reason', '')}" for b in missed]
    done = [b for b in outs if b["meta"].get("complete")]
    L += [f"Matured outcomes: {len(done)}"]
    for h in HORIZONS:
        L.append(f"  h{h}: {sum(1 for b in done if b['horizon'] == h)}")
    L += [f"Weeks with a lost source: {sum(1 for b in dec if b['meta'].get('lost_sources'))}"]
    gaps = [b for b in dec if b["meta"].get("nsdl_gap")]
    L += [f"Weeks without the NSDL figure: {len(gaps)}"] + [f"  {b['week']}: {b['meta']['nsdl_gap']}" for b in gaps]
    L += [f"Weeks with open trades: {', '.join(f'h{h} {len(_open_weeks(log, h))}' for h in HORIZONS)}"]
    L += [f"Corrections listed apart: {len(corr)}", f"Rows written: {rows}", "", "Publications per arm and horizon (published rows summed over "
          "the five runs; run-weeks with at least one publication):"]
    for arm in ARMS:
        for h in HORIZONS:
            k = f"{arm}|{h}"
            n = sum(int(b["meta"].get("pub_rows", {}).get(k, 0)) for b in dec)
            w = sum(int(b["meta"].get("pub_run_weeks", {}).get(k, 0)) for b in dec)
            L.append(f"  arm {arm} h{h}: published rows {n}; run-weeks with a publication {w}")
    return "\n".join(L) + "\n"


def judge(log: ForwardLog, horizon: int) -> None:
    """Exists only as a refusal. Before 52 counted weeks have matured at the horizon: refused with the count. After that the verdict
    report is a later task (FORWARD_PREREG section 6; the GO/NO-GO is the owner's)."""
    matured = set(log.matured_counted_weeks(horizon))
    weeks = log.counted_weeks()[:COUNTED_WEEKS_NEEDED]          # the judged weeks: the first 52 counted
    n = len([w for w in weeks if w in matured])
    if n < COUNTED_WEEKS_NEEDED:
        pending = [f"{_day(w)} {s}" for w, s in open_trades(log, horizon) if log._of("outcome", w, horizon)]
        waits = (f"; open trades: {', '.join(pending[:20])} (the verdict waits up to {VERDICT_WAIT_SESSIONS} sessions after it is due, then "
                 "verdict_rows values them)") if pending else ""
        raise Refused(f"h{horizon}: {n} of {COUNTED_WEEKS_NEEDED} counted weeks have matured; no judgement before that{waits}")
    raise Refused(f"h{horizon}: {n} counted weeks have matured, but the verdict report is a later task; judge only refuses here")
