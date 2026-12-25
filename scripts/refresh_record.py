"""DECIDE-GATE: the refresh's own record of a finished run, and the question the forward log asks before it reads the data.

A run that starts writing removes the record; only a run that finished (history guard passed) writes it, last and atomically, with a hash
of every file the forward log's inputs are built from. So a half-finished chain, a failed or killed later run, or any later change to a
block leaves no usable evidence. Holiday runs write nothing.

Forward amendment 6 (owner, 2026-12-23) adds one question to it: no circuit mark of a session from 3 August 2026 may have an unknown band
status in the built files, because the no-band rule keeps such a mark and false ones could come back unseen. The owner acknowledges a day by
name in a committed line of scripts/band_list_acknowledged.txt. Go-live and the recording of a missed week never ask."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from features.blocks.circuits import NO_BAND_RULE_FROM
from scripts import run_data_refresh as rdr

RECORD_NAME = "data_refresh_record.json"
DAILY_CHECKPOINT = "data_refresh_daily_checkpoint.json"
# step name -> folder under the state folder (PROCESSED_DATA_DIR); the block steps of the downstream chain, then adjusted and universe
OUTPUT_DIRS = {"delivery": "features/delivery", "pledging": "features/pledging", "circuits": "features/circuits", "fno": "features/fno",
               "flows": "features/flows", "breadth": "features/breadth"}
INPUT_DIRS = {"adjusted": "adjusted", "universe": "universe", **OUTPUT_DIRS}
ROOT = Path(__file__).resolve().parents[1]
ACKNOWLEDGED = "scripts/band_list_acknowledged.txt"
NO_FIGURE = "scripts/nsdl_no_figure_sessions.txt"          # forward amendment 8: days proven to have no NSDL figure


def _hashes(folder: Path) -> dict:
    out = {}
    for f in sorted(folder.glob("*.parquet")):
        with open(f, "rb") as fh:
            out[f.name] = hashlib.file_digest(fh, "sha256").hexdigest()
    return out


def current_files() -> dict:
    return {name: _hashes(rdr.state_dir() / sub) for name, sub in INPUT_DIRS.items()}


def read() -> dict:
    try:
        data = json.loads((rdr.state_dir() / RECORD_NAME).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _put(name: str, value: dict) -> None:
    rdr.atomic_write_text(rdr.state_dir() / name, json.dumps(value, indent=1, sort_keys=True))


def invalidate(why: str) -> None:
    """A run that is about to write: whatever was proven before is no longer proven."""
    _put(RECORD_NAME, {"invalid": why})


def drop_daily_checkpoint() -> None:
    """The day's completed steps may have been overwritten since: a retry redoes them."""
    _put(DAILY_CHECKPOINT, {})


def note_daily_write() -> None:
    """A daily run rewrites what a part-finished weekly run had built. The weekly checkpoint's key carries this count, so that run's retry
    no longer matches its checkpoint and redoes its steps (the file itself is not touched)."""
    rdr.update_state(daily_writes=int(rdr.read_state().get("daily_writes") or 0) + 1)


def write(day: date, job: str, lost: list | None = None, nsdl_final: bool = False) -> None:
    """`nsdl_final`: NSDL was asked on the day's final attempt or after the next session's day had begun (forward amendment 9)."""
    _put(RECORD_NAME, {"day": str(day), "job": job, "guard": "passed", "lost": list(lost or []), "nsdl_final": bool(nsdl_final),
                       "files": current_files()})


def missing_sessions(upto: date) -> list[date]:
    """Sessions of the committed calendar through `upto` with no bhavcopy file, from the first file on disk in the years that have a
    committed list (earlier history has none to compare with)."""
    from scripts import run_data_refresh_daily as daily          # its nse_holidays_path is the one the daily run reads
    from vanta import forward_log as fl
    have = {p.stem for p in Path(rdr.DATA_DIRS["bhavcopy"]).glob("*.parquet")}
    year = next((y for y in range(2016, upto.year + 1) if daily.nse_holidays_path(y).exists()), upto.year)
    on_disk = sorted(d for d in have if str(year) <= d <= str(upto))
    if not on_disk:
        return []
    first = pd.Timestamp(on_disk[0])
    calendar = fl.extend_calendar(pd.DatetimeIndex([first]), pd.Timestamp(upto), daily.nse_holidays_path)
    return [d.date() for d in calendar if str(d.date()) not in have]


def unknown_band_mark_days() -> list[str]:
    """Sessions from 3 August 2026 whose built circuit files hold a mark (upper or lower) with an unknown band status."""
    days: set = set()
    for f in sorted((rdr.state_dir() / OUTPUT_DIRS["circuits"]).glob("*.parquet")):
        x = pd.read_parquet(f, columns=["date", "hit_upper_circuit", "hit_lower_circuit", "is_missing_circuit_band"],
                            filters=[("date", ">=", NO_BAND_RULE_FROM)])
        marked = (x["hit_upper_circuit"] == 1.0) | (x["hit_lower_circuit"] == 1.0)
        days.update(x.loc[marked & x["is_missing_circuit_band"], "date"])
    return sorted(str(pd.Timestamp(d).date()) for d in days)


def _committed_days(name: str) -> set[str]:
    """The days of the lines "YYYY-MM-DD reason" of the file AS COMMITTED. An uncommitted line, or one without a reason, counts for nothing."""
    out = subprocess.run(["git", "-C", str(ROOT), "show", f"HEAD:{name}"], capture_output=True, encoding="utf-8-sig", errors="replace")
    if out.returncode != 0:
        return set()
    return set(re.findall(r"(?m)^(\d{4}-\d{2}-\d{2})[ \t]+\S", out.stdout))


def acknowledged_days() -> set[str]:
    """Forward amendment 6: the days whose unknown band marks the owner has acknowledged."""
    return _committed_days(ACKNOWLEDGED)


def no_figure_days() -> set[str]:
    """Forward amendment 8: the sessions the owner has listed as proven to have no NSDL figure."""
    return _committed_days(NO_FIGURE)


def day_without_figure(T, sessions, folder) -> date | None:
    """The session before T, if the NSDL files in `folder` hold no equity figure from it up to T (the three FII inputs of T are then missing);
    else None. A figure that is on disk is never treated as missing: an empty input then has another cause."""
    from features.blocks import flows
    T = pd.Timestamp(T).normalize()
    earlier = [d for d in (pd.Timestamp(s).normalize() for s in sessions) if d < T]
    if not earlier:
        return None
    before = max(earlier)
    have = flows.load_fpi_daily(folder).dropna(subset=["net_cr"])
    days = pd.to_datetime(have["date"]).dt.normalize()
    return None if ((days >= before) & (days < T)).any() else before.date()


def problem(day=None, at_least: bool = False) -> tuple[str | None, list]:
    """(why the data must not be read, or None; the sources recorded as lost). `day`: the decision session, whose own refresh must be on
    record (`at_least`: that day's or a later one). Without a day any finished, intact record will do."""
    day = None if day is None else pd.Timestamp(day).date()
    r = read()
    if not r.get("day") or r.get("guard") != "passed" or not isinstance(r.get("files"), dict):
        state = rdr.read_state()
        last = state.get("in_progress") or state.get("last_failure") or {}
        hint = f" (last run: {last.get('job', 'daily')} {last.get('day')}, step {last.get('step')})" if last else ""
        return f"no finished refresh with a passed history guard is on record{hint}: {r.get('invalid') or 'no record file'}", []
    have = date.fromisoformat(r["day"])
    if day is not None and (have < day if at_least else have != day):
        return f"the finished refresh on record is for {have}, not for {day}", []
    try:
        holes = missing_sessions(day or have)
    except Exception as exc:                                    # noqa: BLE001 - an unreadable calendar is a refusal, never a pass
        return f"the session calendar cannot be read: {exc}", []
    if holes:
        return f"no bhavcopy on disk for session(s) {', '.join(map(str, holes[:10]))}", []
    now = current_files()
    for name in INPUT_DIRS:
        was = r["files"].get(name) or {}
        if not was:
            return f"{name}: the finished refresh left no file there", []
        if now[name] != was:
            changed = sorted(set(now[name].items()) ^ set(was.items()))
            return f"{name}: files changed after the finished refresh ({', '.join(sorted({f for f, _ in changed})[:5])})", []
    try:
        unknown = unknown_band_mark_days()
        open_ = sorted(set(unknown) - acknowledged_days()) if unknown else []
    except Exception as exc:                                    # noqa: BLE001 - what cannot be checked is a refusal, never a pass
        return f"the circuit files cannot be checked for marks of unknown band status: {exc}", []
    if open_:
        return (f"circuit mark(s) with an unknown band status on {', '.join(open_[:10])}: rebuild the circuit files once NSE's band list of "
                f"the session before is on disk, or the owner commits a line 'YYYY-MM-DD reason' for the day in {ACKNOWLEDGED}"), []
    return None, list(r.get("lost") or []) + [f"band list unknown {d}" for d in unknown]


def intact(day: date) -> bool:
    """The record is for `day` and every file is as that run left it: the day needs no second run."""
    r = read()
    return r.get("day") == str(day) and r.get("files") == current_files()
