"""DECIDE-SCHED (owner, 23 December 2026): the weekly decision on a schedule, with an alert.

    python -m scripts.forward_decide_scheduled                # the job forward_decide_scheduled
    python -m scripts.forward_decide_scheduled --check-only   # the task "LYNX weekly decide check", started directly, not through run_job

A thin wrapper around `python -m scripts.run_forward_log decide --auto`, run unchanged as a child. It never changes a decision, a deadline or a
refusal; it only says what happened:
  * the committed head file names a block the chain does not hold (log gone, emptied or cut back): an alert and a non-zero end, before any
    decide or catch-up; this job never creates or repairs the chain;
  * no go-live on record (and no such head): a log line, exit 0, no alert;
  * the week is already decided: exit 0, the week's alert gets a `resolved` line;
  * refused or crashed: ONE alert block per week under the first line of the owner's file, rewritten by each attempt;
  * MISSED (exit 3): the alert says it is final.
A week whose deadline passed with nothing on file is never recorded by `--auto` once the next week ends, so every run first hands each such week
since go-live to the same command as `decide --date T`, which writes the MISSED block itself (exit 3).
--check-only never calls decide and takes no lock: it reads the chain and the job states and writes alerts, so a job that blocks run_job (and
with it every attempt and refresh) is still reported before the deadline.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
from loguru import logger

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config  # noqa: E402
from scripts import run_data_refresh as rdr  # noqa: E402
from scripts import run_data_refresh_daily as daily  # noqa: E402
from scripts import run_job  # noqa: E402
from scripts.run_forward_log import EXIT_MISSED, M4Provider  # noqa: E402
from vanta import forward_log as fl  # noqa: E402

CENTRAL = ZoneInfo("America/Chicago")          # the laptop's clock; IST does not move, so the gap is 11.5 h in winter and 10.5 h in summer
# (weekday, local time) of the four attempts; scripts/register_weekly_decide_tasks.ps1 registers the same four
ATTEMPTS = ((4, time(9, 45)), (4, time(11, 45)), (5, time(10, 0)), (6, time(13, 0)))
DECIDE_TIMEOUT_SECONDS = 105 * 60              # below the job's 2 h limit, so a hang still ends in an alert
LATE_START = timedelta(minutes=30)             # a start this soon after a slot is that slot's own attempt, not the next one
BY_HAND = "python -m scripts.run_forward_log decide --auto"
FINAL = "recorded as MISSED; this is final"


def _now() -> datetime:
    return datetime.now(CENTRAL)


def _log_root() -> Path:
    return Path(config.FORWARD_LOG_DIR)


def _head_file() -> Path:
    return Path(config.FORWARD_LOG_HEAD_FILE)


def _calendar(today: pd.Timestamp) -> pd.DatetimeIndex:
    return pd.DatetimeIndex(M4Provider().sessions(upto=today + pd.Timedelta(days=14)))


def _run_decide(extra: list[str]) -> tuple[int, str]:
    """(exit code, all output) of `run_forward_log decide <extra>`; the output also goes to this job's log."""
    cmd = [sys.executable, "-m", "scripts.run_forward_log", "decide", *extra]
    try:
        got = subprocess.run(cmd, cwd=str(rdr.REPO_ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace",
                             timeout=DECIDE_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        return 124, f"the decide command did not end within {DECIDE_TIMEOUT_SECONDS // 60} minutes and was stopped"
    sys.stdout.write(got.stdout)
    sys.stderr.write(got.stderr)
    return got.returncode, f"{got.stdout}\n{got.stderr}"


def _reason(rc: int, output: str) -> str:
    """The command's own `refused:` or `MISSED:` line, else its last line; scrubbed."""
    lines = [ln.strip() for ln in output.splitlines() if ln.strip()]
    said = [ln for ln in lines if ln.startswith(("refused:", "MISSED:"))]
    return daily.scrub(said[-1] if said else lines[-1] if lines else f"no output (exit {rc})")


# ------------------------------------------------------------------------------------------ the alert
_failed: list[str] = []          # files of this run that could not be read or written (open or locked in an editor): the run then ends non-zero


def _key(day) -> str:
    """The block's name: the ISO week of a date (the attempts of Friday to Sunday share it with the week's last session)."""
    year, number, _ = pd.Timestamp(day).isocalendar()
    return f"{year}-W{number:02d}"


def _marker(week, end: bool = False) -> str:
    return f"<!-- forward_decide {week}{' end' if end else ''} -->"


def _fallback() -> Path:
    return Path(rdr.LOG_DIR) / "forward_decide_FAILED.md"


def _target() -> Path:
    """The owner's file (read through the daily module, where the tests redirect it), else a file in logs/."""
    if daily.OWNER_FILE and Path(daily.OWNER_FILE).exists():
        return Path(daily.OWNER_FILE)
    logger.warning("the owner's file is not set or does not exist: the alert goes to {}", _fallback())
    return _fallback()


def _read(path: Path) -> str | None:
    """The text, or None when the file is not UTF-8 (it is then never rewritten)."""
    try:
        return path.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        return None


def _span(text: str, week) -> tuple[int, int] | None:
    """(start, end) of the week's block, its trailing blank line included."""
    a = text.find(_marker(week))
    b = text.find(_marker(week, True), a + 1) if a >= 0 else -1
    if b < 0:
        return None
    b += len(_marker(week, True))
    for _ in range(2):          # the end of the marker's line, then the blank line
        for eol in ("\r\n", "\n"):
            if text.startswith(eol, b):
                b += len(eol)
                break
    return a, b


def has_missed_alert(week) -> bool:
    """In the file the alert belongs in: a MISSED alert that only reached the fallback is written there again once that file can be."""
    try:
        path = _target()
        text = _read(path) if path.exists() else None
    except OSError:
        return False
    span = _span(text, week) if text else None
    return bool(span) and FINAL in text[span[0]:span[1]]


def _could_not(path: Path, exc: OSError) -> None:
    _failed.append(str(path))
    logger.error("could not read or write {}: {}", path, type(exc).__name__)


def _put(path: Path, week, title: str, lines: list[str], when: datetime) -> bool:
    """The week's block directly under the first line of `path`, replacing an older one of the same week; every other line stays. Atomic.
    False: the owner's file is not UTF-8 and is left as it is. OSError propagates."""
    text = _read(path) if path.exists() else "# Weekly decision alerts\n"
    if text is None:
        if path != _fallback():
            return False
        text = "# Weekly decision alerts\n"
    old = _span(text, week)
    if old:
        text = text[:old[0]] + text[old[1]:]
    eol = "\r\n" if "\r\n" in text else "\n"
    first, _, rest = text.partition(eol)
    block = [_marker(week), f"### {title} ({when:%Y-%m-%d %H:%M} Central)", *[f"- {ln}" for ln in lines], _marker(week, True), ""]
    path.parent.mkdir(parents=True, exist_ok=True)
    rdr.atomic_write_text(path, first + eol + eol.join(block) + eol + rest)
    return True


def alert(week, title: str, lines: list[str], when: datetime) -> Path | None:
    """Write the week's one block in the owner's file; if that cannot be done, in the file in logs/. None: neither could be written.
    An alert that did not reach the owner's file is noted in _failed, with the reason in the log: the run then ends non-zero."""
    why = "it is not set or does not exist"
    for path in dict.fromkeys([_target(), _fallback()]):
        try:
            if _put(path, week, title, lines, when):
                logger.error("{}: alert written to {}", title, path)
                if path == _fallback():
                    _failed.append(str(daily.OWNER_FILE))
                    logger.error("{}: the alert did NOT reach the owner's file {}: {}", title, daily.OWNER_FILE, why)
                return path
            why = "it is not valid UTF-8 and is left as it is"
        except OSError as exc:
            why = f"it could not be read or written ({type(exc).__name__})"
            _could_not(path, exc)
    logger.error("{}: the alert could not be written anywhere ({})", title, why)
    return None


def resolve(week, when: datetime) -> None:
    """One `resolved` line in the week's block, in the owner's file and in logs/. An owner's file that cannot be written is noted in logs/."""
    owner, fallback = _target(), _fallback()
    line = f"resolved {when:%Y-%m-%d %H:%M} Central: the week is decided"
    for path in dict.fromkeys([owner, fallback]):
        try:
            text = _read(path) if path.exists() else None
            span = _span(text, week) if text else None
            if not span or "- resolved" in text[span[0]:span[1]]:
                continue
            at = text.index(_marker(week, True), span[0])
            eol = "\r\n" if "\r\n" in text else "\n"
            rdr.atomic_write_text(path, text[:at] + f"- {line}{eol}" + text[at:])
        except OSError as exc:
            _could_not(path, exc)
            if path != fallback:
                try:
                    _put(fallback, week, "Weekly decision made", [line, f"{path.name} could not be written: its alert may still be open"], when)
                except OSError as again:
                    _could_not(fallback, again)


# ------------------------------------------------------------------------------------------ times
def next_attempt(now: datetime, deadline: datetime) -> datetime | None:
    """The first scheduled attempt after `now` and before the deadline."""
    for days in range(8):
        day = now.date() + timedelta(days=days)
        for weekday, at in ATTEMPTS:
            slot = datetime.combine(day, at, CENTRAL)
            if day.weekday() == weekday and now < slot < deadline:
                return slot
    return None


def _deadline(calendar, week: pd.Timestamp) -> datetime:
    return fl.deadline_for(fl.next_session_of(calendar, week)).astimezone(CENTRAL)


def _when_lines(calendar, week: pd.Timestamp, now: datetime, margin: timedelta = LATE_START) -> list[str]:
    """`margin`: an attempt's own run does not name its own slot as the next one; the check of a refresh passes none."""
    deadline = _deadline(calendar, week)
    slot = next_attempt(now + margin, deadline)
    nxt = f"next attempt: {slot:%A %d %B %H:%M} Central" if slot else f"this was the LAST attempt: run `{BY_HAND}` by hand"
    return [f"hard deadline: {deadline:%A %d %B %H:%M} Central; after it the week is MISSED for good", nxt]


def overdue_weeks(log: fl.ForwardLog, calendar, live: pd.Timestamp, now: datetime) -> list[pd.Timestamp]:
    """Last sessions of the weeks since go-live whose deadline has passed."""
    cal = pd.DatetimeIndex(calendar).sort_values()
    out = []
    for a, b in zip(cal[:-1], cal[1:]):
        if a >= live and fl.is_week_last_session(cal, a) and now > fl.deadline_for(b):
            out.append(pd.Timestamp(a))
    return out


def _missed_alert(week, why: str, now: datetime, recorded: bool, extra: list[str] | None = None) -> None:
    state = FINAL if recorded else "past its deadline, NOT yet recorded as MISSED (the next run tries again)"
    alert(_key(week), f"Weekly decision MISSED for the week of {week}", [f"week: {week}", f"reason: {why}", state, *(extra or [])], now)


def _catch_up(log: fl.ForwardLog, calendar, live, now: datetime) -> bool:
    """Record and report every week that passed its deadline with nothing on file. True when there was one."""
    found = False
    weeks = overdue_weeks(log, calendar, live, now)
    for T in weeks:
        week = str(T.date())
        if log.week_block(T) is not None:
            continue
        found = True
        rc, out = _run_decide(["--date", week])
        block = log.week_block(T)
        if block is not None and block["kind"] == "decision":
            continue
        why = "no decision was on file at the deadline" if block else _reason(rc, out)
        _missed_alert(week, why, now, block is not None)
    _report_missed(log, weeks, now)
    return found


def _report_missed(log: fl.ForwardLog, weeks, now: datetime) -> None:
    """Every MISSED week with no MISSED alert in the owner's file gets one: a block written by another run (by hand, say), or an alert that
    could not be delivered then. Oldest first, so the newest ends on top."""
    for T in weeks:
        block = log.week_block(T)
        if block is not None and block["kind"] == "missed" and not has_missed_alert(_key(block["week"])):
            _missed_alert(block["week"], daily.scrub(str(block["meta"].get("reason"))), now, True)


def _head_lost(log: fl.ForwardLog, now: datetime) -> bool:
    """True, with an alert, when the head file names a block that the chain does not hold: the log is gone, emptied or cut back to an older
    copy. Asked before any decide or catch-up, so nothing is written on a short chain. A head older than the chain's end passes. Nothing is
    created or repaired."""
    head = _head_file()
    named = head.read_bytes().decode("utf-8", "replace").strip() if head.exists() else ""
    if not named or any(block.get("block_hash") == named for block in log.blocks()):
        return False
    week = _key(now.date())
    state = "has no go-live" if log.go_live() is None else "is shorter than the head file says"
    alert(week, f"Weekly decision CANNOT run: the forward log {state} (calendar week {week})",
          [f"reason: {head.name} names a block that {log.chain_path} does not hold (the log is missing, emptied or an older copy)",
           "restore the log from a copy before any decide, also by hand; this job never creates or repairs it"], now)
    return True


def _reason_on_file(week) -> str | None:
    """The reason an attempt wrote into the week's block, so a refresh's check does not replace it with nothing."""
    for path in dict.fromkeys([_target(), _fallback()]):
        try:
            text = _read(path) if path.exists() else None
        except OSError:
            continue
        span = _span(text, week) if text else None
        if span:
            found = re.search(r"^- reason(?: \(exit \d+\))?: ([^\r\n]*)", text[span[0]:span[1]], re.MULTILINE)
            return found.group(1) if found else None
    return None


def _blocking() -> list[str]:
    """One line per other job that run_job holds as running and whose process lives: it refuses every new start meanwhile. Reads the state
    files only (run_job.refresh would rewrite them); a state that cannot be read is left out."""
    lines = []
    try:
        for path in sorted(Path(run_job.STATE_DIR).glob("*.json")):
            try:
                st = json.loads(path.read_text(encoding="utf-8"))
                name = st["name"]
                if st["state"] not in ("starting", "running") or name == "forward_decide_scheduled":
                    continue
                if not (run_job.pid_alive(st.get("wrapper_pid")) or run_job.pid_alive(st.get("job_pid"))):
                    continue
            except (OSError, ValueError, KeyError, TypeError):
                continue
            since = st.get("started_at") or st.get("launched_at") or "?"
            lines.append(f"job {name} is running (since {since}) and blocks every start through run_job; `{BY_HAND}` by hand is not blocked")
    except OSError:
        pass
    return lines


def _warn_not_decided(log: fl.ForwardLog, calendar, live: pd.Timestamp, today: pd.Timestamp, now: datetime) -> None:
    """Before the deadline: the newest completed week has no block although its first attempt is over (or never started)."""
    T = fl.last_completed_week_session(calendar, today)
    if T < live or log.week_block(T) is not None:
        return
    deadline = _deadline(calendar, T)
    first = next_attempt(datetime.combine(T.date(), time(0), CENTRAL), deadline)
    if now > deadline or (first is not None and now < first + LATE_START):
        return
    week, kept = str(T.date()), _reason_on_file(_key(T))
    alert(_key(T), f"Weekly decision not decided yet for the week of {week}",
          [f"week: {week}", "not decided yet", *([f"reason: {kept}"] if kept else []), *_blocking(),
           *_when_lines(calendar, T, now, timedelta(0))], now)


def check_missed() -> bool:
    """For the daily refresh and --check-only: alert every week since go-live that passed its deadline with nothing on file, warn before the
    deadline when the newest week is not decided, and resolve the alerts of decided weeks (decided by hand, say). It reads the chain and
    writes alerts only; it never calls decide. Silent while no go-live is on record; True when the chain lacks the block the head names."""
    log = fl.ForwardLog(_log_root(), guard=fl.CodeGuard())
    if _head_lost(log, _now()):
        return True
    live = log.go_live()
    if live is None:
        return False
    now = _now()
    today = pd.Timestamp(now.astimezone(fl.IST).date())
    calendar = _calendar(today)
    for block in log.blocks():
        if block["kind"] == "decision" and pd.Timestamp(block["week"]) >= live:
            resolve(_key(block["week"]), now)
    weeks = overdue_weeks(log, calendar, live, now)
    for T in weeks:
        if log.week_block(T) is None:
            _missed_alert(str(T.date()), _reason_on_file(_key(T)) or "no decision was on file at the deadline", now, False, _blocking())
    _report_missed(log, weeks, now)
    _warn_not_decided(log, calendar, live, today, now)
    return False


# ------------------------------------------------------------------------------------------ run
def _run(log: fl.ForwardLog, live: pd.Timestamp, now: datetime) -> int:
    today = pd.Timestamp(now.astimezone(fl.IST).date())
    calendar = _calendar(today)
    missed = _catch_up(log, calendar, live, now)
    T = fl.last_completed_week_session(calendar, today)
    week = str(T.date())
    if T < live:
        logger.info("the newest completed week ({}) is before the go-live date {}: nothing to decide", week, live.date())
        return 0
    block = log.week_block(T)
    if block is not None:
        logger.info("week {} is already on file ({})", week, block["kind"])
        if block["kind"] == "decision":
            resolve(_key(T), now)
        return EXIT_MISSED if missed else 0
    if T in overdue_weeks(log, calendar, live, now):
        return 2          # the catch-up above has tried it and said so; its MISSED alert is not overwritten by another try
    rc, out = _run_decide(["--auto"])
    block = log.week_block(T)
    if block is not None and block["kind"] == "decision":
        resolve(_key(T), now)
        return 0
    if block is not None:
        _missed_alert(week, _reason(rc, out), now, True)
        return EXIT_MISSED
    why = _reason(rc, out) if rc else "the command reported success but no decision is on file"
    alert(_key(T), f"Weekly decision NOT made for the week of {week}",
          [f"week: {week}", f"reason (exit {rc}): {why}", *_when_lines(calendar, T, now)], now)
    return rc or 1


def _check_only(now: datetime) -> int:
    Path(rdr.LOG_DIR).mkdir(parents=True, exist_ok=True)
    sink = logger.add(Path(rdr.LOG_DIR) / f"forward_decide_check_{now:%Y%m%d_%H%M%S}.log", level="INFO", encoding="utf-8")
    try:
        lost = check_missed()
        logger.info("check of the weekly decision done")
        return 1 if lost or _failed else 0
    except Exception as exc:          # noqa: BLE001 - a check that cannot check says so
        why = daily.scrub(f"{type(exc).__name__}: {exc}")
        logger.error("the check of the weekly decision failed: {}", why)
        alert(_key(now.date()), f"Weekly decision could NOT be checked (calendar week {_key(now.date())})",
              [f"reason: {why}", f"look at the forward log; if the week is not decided, run `{BY_HAND}` by hand before the deadline"], now)
        return 1
    finally:
        logger.remove(sink)


def main(argv=()) -> int:
    parser = argparse.ArgumentParser(description="The weekly decision on a schedule, with an alert.")
    parser.add_argument("--check-only", action="store_true", help="read the chain and write alerts; never call decide")
    args = parser.parse_args(list(argv))
    now = _now()
    _failed.clear()
    if args.check_only:
        return _check_only(now)
    log = fl.ForwardLog(_log_root(), guard=fl.CodeGuard())          # read only here: every block is written by the decide command
    try:
        if _head_lost(log, now):
            return 1
        live = log.go_live()
        if live is None:
            logger.info("no go-live date is on record: nothing to decide, no alert")
            return 0
        rc = _run(log, live, now)
        return rc or (1 if _failed else 0)          # an alert or its resolved line that did not get through is never a success
    except Exception as exc:          # noqa: BLE001 - any failure of the wrapper itself is an alert, never a silent exit
        why = daily.scrub(f"{type(exc).__name__}: {exc}")
        logger.error("the scheduled decision failed before it could run: {}", why)
        alert(_key(now.date()), f"Weekly decision NOT made (calendar week {_key(now.date())})",
              [f"reason: {why}", f"run `{BY_HAND}` by hand; the deadline is 09:00 IST of the next session"], now)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
