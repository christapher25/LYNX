"""Daily data refresh (R26): one NSE trading day, built on scripts/run_data_refresh.py (its steps, checks, downstream chain, checkpoint and guard
are reused, not copied).

    python -m scripts.run_data_refresh_daily [--date YYYY-MM-DD] [--final-attempt] [--step-timeout-hours H]

The day D defaults to today in IST. Per run:
  1. D a weekend or a holiday of the committed list (config.nse_holidays_path, through the forward log's extend_calendar): log "holiday,
     nothing to do", record it in the state file, exit 0. D's year without a usable committed list is REFUSED (never guessed).
  2. The ten ingesters (rdr.STEPS) for D only: `--start D --end D`, no --weekends pass (announcements: see 3); nsdl_fpi keeps its monthly
     fetch and its lag rule (a warning); fii_dii captures the day. A missing file for D is a FAILURE ("not yet published"), also when the
     ingester records `empty` or `holiday`; only a source in HOLIDAY_RECORD_OK may legitimately record `holiday` on a session.
  3. Announcements (ANN-1): a final chunk never holds an unfinished day, so the final fetch ends YESTERDAY (IST) and starts after the
     newest chunk on disk. When D is today, D is also fetched into the provisional folder, read by the corporate-actions step only.
     Corporate actions run only for the symbols named (CA_TERMS) in D's announcements and in the final chunks not yet acted on (state
     ann_unacted_from), so an announcement published after the evening run is acted on by the next run.
  4. The rest of the weekly chain (rebuilds, then the history guard); the first weekly step, the all-symbol corporate-actions refresh, is
     replaced by step 3. The steps of rdr.INCREMENTAL_STEPS run their incremental path (R26c): D is appended, symbols in the changed file are
     rebuilt, and a step that cannot prove its preconditions runs in full.
  5. A checkpoint keyed by D lets a rerun skip completed steps; the guard always runs again.
Any failure stops the run, keeps the previous data (every file written here goes through a temp file and os.replace; the ingesters do the
same), writes the state file (data/processed/data_refresh_state.json: last_complete_day, in_progress, last_failure) and puts a dated block
directly under the first line of the owner's file (config.OWNER_FILE, env LYNX_OWNER_FILE; unset: logs/data_refresh_daily_FAILED.md). A later
success for the same day adds one `resolved` line to that block. A live run (weekly or daily) holds the lock: a second run exits 0.
"""
from __future__ import annotations

import argparse
import importlib
import json
import os
import re
import sys
import time
import unicodedata
from collections import deque
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pyarrow.parquet as pq
from loguru import logger

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import ANNOUNCEMENTS_PROVISIONAL_DIR, CORPORATE_ACTIONS_DIR, OWNER_FILE, nse_holidays_path  # noqa: E402
from data import incremental as inc  # noqa: E402
from scripts import run_data_refresh as rdr  # noqa: E402
from vanta import forward_log as fl  # noqa: E402

IST = rdr.IST
RETRY_TIME = "22:30"
# The subject of an announcement is its CATEGORY and its TEXT together. A row triggers when either holds one of CA_TERMS (case-insensitive substring,
# after normalisation); a row that mentions a buyback never triggers, whatever else it says. The owner chose these terms (R26, "dividend" alone is out:
# a record date covers a dividend that has one). The Sunday full scan stays the safety net.
CA_TERMS = ("split", "sub-division", "sub division", "subdivision", "bonus", "consolidation", "face value", "rights issue", "demerger", "scheme of arrangement",
            "amalgamation", "merger", "capital reduction", "record date")
BUYBACK_TERMS = ("buyback", "buy-back", "buy back")
HOLIDAY_RECORD_OK: frozenset = frozenset()       # sources whose manifest may legitimately say `holiday` on a session (none known; evidence is logged)
PASS_STATUS = {"ok"}
FAIL_PREFIX = "ingest:"


def _now() -> datetime:
    return datetime.now(IST)


# ------------------------------------------------------------------------------------------ lock
class RefreshLock:
    """One data refresh at a time (weekly or daily): an O_EXCL lock file holding the owner's pid. A live owner whose lock was touched within
    `stale_seconds` keeps it; a dead owner's lock, or one untouched for longer than `stale_seconds` (the step timeout), is broken and logged."""

    def __init__(self, job: str, day: str | None = None):
        self.job, self.day = job, day
        self.held = False
        self.path = rdr.state_dir() / rdr.LOCK_NAME

    def acquire(self, stale_seconds: float) -> bool:
        from scripts.run_job import pid_alive
        self.path.parent.mkdir(parents=True, exist_ok=True)
        for _ in range(3):
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                try:
                    age = time.time() - self.path.stat().st_mtime
                    try:
                        info = json.loads(self.path.read_text(encoding="utf-8"))
                    except (OSError, ValueError):
                        info = {}
                except FileNotFoundError:
                    continue
                info = info if isinstance(info, dict) else {}
                alive = pid_alive(info.get("pid"))
                young_unreadable = not info and age < 5          # a lock its owner is still writing
                if (alive and age <= stale_seconds) or young_unreadable:
                    logger.info("data refresh: already running (lock {}: {}); exiting 0", self.path.name, info)
                    return False
                logger.warning("data refresh: breaking a stale lock {} (owner pid {} {}, untouched for {:.0f}s, limit {:.0f}s): {}",
                               self.path.name, info.get("pid"), "alive" if alive else "gone", age, stale_seconds, info)
                try:
                    self.path.unlink()
                except OSError:
                    return False
                continue
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(json.dumps({"pid": os.getpid(), "job": self.job, "day": self.day, "started": _now().isoformat()}))
            rdr._ACTIVE_LOCK = self
            self.held = True
            return True
        return False

    def touch(self) -> None:
        try:
            os.utime(self.path)
        except OSError:
            pass

    def release(self) -> None:
        if not self.held:                                             # a lock we did not take is never removed
            return
        self.held = False
        rdr._ACTIVE_LOCK = None
        try:
            info = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(info, dict) and info.get("pid") == os.getpid():
                self.path.unlink()
        except (OSError, ValueError):
            pass


# ------------------------------------------------------------------------------------------ scrubbing
_URL_CRED = re.compile(r"(?i)\b([a-z][a-z0-9+.-]{0,31}://)[^\s/@:]{0,256}(?::[^\s/@]{0,256})?@")        # the user part may be empty: redis://:pw@host
_BARE_CRED = re.compile(r"(?<![\w/:.@-])([\w.-]{1,64}):[^\s/@:]{1,256}@(?=[\w.-])")                    # user:pw@host without a scheme
_BEARER = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{16,512}")                  # a token-like value only: "basic checks passed" stays
_URL_SECRET_QS = re.compile(r"(?i)((?:^|[\s?&;,])(?:token|key|apikey|api_key|password|passwd|secret|access_token|auth)=)[^&\s]+")
# name=value or "name": "value" where the name CONTAINS a secret word (client_secret, PGPASSWORD, db_password, AWS_SECRET_ACCESS_KEY, access_token)
_NAMED_SECRET = re.compile(
    r"""(?ix)(?P<k>(?<![\w.-])[\w.-]{0,64}(?:token|secret|password|passwd|pwd|apikey|api_key|access_key|private_key|credential|authorization)[\w-]{0,64}["']?\s*[=:]\s*)"""
    r"""(?P<v>(?:(?:bearer|basic)\s+)?(?:"[^"]{0,512}"?|'[^']{0,512}'?|[^\s,;&}]{1,512}))""")
_SENSITIVE_NAME = re.compile(r"(?i)(key|secret|token|pass|pwd|credential|auth|database_url|dsn|^lynx_)")
REDACTED = "[REDACTED]"
_SECRET_WORDS = ("token", "secret", "password", "passwd", "pwd", "apikey", "api_key", "access_key", "private_key", "credential", "authorization")
_QS_WORDS = ("token", "key", "password", "passwd", "secret", "auth")
LINE_CAP = 2000                                                           # characters of one line that are scrubbed; the rest is dropped ("[cut]")


HARD_CAP = 100_000                                                        # characters worked on at all (bounds the work only)
WITHHELD = "[line withheld: scrub failed]"
_LAST_RUN = re.compile(r"\S+\Z")
_BEARER_WORD = re.compile(r"(?i)(\b(?:bearer|basic)\s+)")


def _cut_run(text: str, limit: int) -> str:
    """`text` cut to `limit` characters with "[cut]" added. A cut that lands inside a run of non-whitespace drops that whole partial run, so no
    part of a token survives the cut (R23-1c's rule)."""
    if len(text) <= limit:
        return text
    head = text[:limit]
    if not text[limit].isspace() and not head[-1].isspace():
        head = _LAST_RUN.sub("", head)
    return head + "[cut]"


def _hard_cut(text: str, limit: int = HARD_CAP) -> str:
    return _cut_run(text, limit)


def scrub(line: str) -> str:
    """A log line with credentials removed: URL credentials (the user may be empty), user:pw@host, Bearer and Basic tokens, name=value and JSON
    pairs whose name contains a secret word, secret query values, the value of any sensitive environment variable, and (when the API package
    imports) everything api.privacy.scrubber removes (emails, phone numbers, payment ids, cards). Order: a hard bound for the WORK only, then
    scrub the whole line, then cut to LINE_CAP (a partial run at the cut is dropped). Fails closed: any internal fault returns a fixed text,
    never the unscrubbed line."""
    try:
        return _scrub_line(line)
    except Exception:                                                     # noqa: BLE001 - fail closed
        return WITHHELD


def _scrub_line(line: str) -> str:
    line = line.replace("\x00", "\\x00")                                 # a NUL is escaped as the text \x00 (no in-band markers are used)
    line = _hard_cut(line)
    try:
        unified = importlib.import_module("api.privacy.scrubber")         # R23-2a: the one scrubber holds every rule below
    except ImportError:                                                   # it needs the API's dependencies; this fallback stands alone
        return _standalone_scrub(line)
    return _cut_run(unified.scrub(line), LINE_CAP)


def _standalone_scrub(line: str) -> str:
    """The fallback when api.privacy.scrubber cannot be imported: the credential rules only (no emails, phones or cards)."""
    if "://" in line:                                                     # plain substring tests first: most lines hold none of these shapes
        line = _URL_CRED.sub(r"\1" + REDACTED + "@", line)
    if "@" in line:
        line = _BARE_CRED.sub(r"\1:" + REDACTED + "@", line)
    low = line.lower()
    if "bearer" in low or "basic" in low:
        line = _BEARER.sub(lambda m: m.group(1) + " " + REDACTED, line)
        low = line.lower()
    if any(w in low for w in _SECRET_WORDS):
        line = _NAMED_SECRET.sub(lambda m: m.group("k") + REDACTED, line)
    if "=" in line and any(w in low for w in _QS_WORDS):
        line = _URL_SECRET_QS.sub(r"\1" + REDACTED, line)
    for name, value in os.environ.items():
        if len(value) >= 6 and _SENSITIVE_NAME.search(name):
            line = line.replace(value, REDACTED)
            for part in re.split(r"[\s,;]", value):                       # a URL value: its password part alone
                if "://" in part:
                    tail = part.split("://", 1)[1]
                    if "@" in tail:
                        cred = tail.split("@", 1)[0]
                        if len(cred) >= 4:
                            line = line.replace(cred, REDACTED)
    return _cut_run(line, LINE_CAP)


# ------------------------------------------------------------------------------------------ the notice
def _marker(day: str, n: str = "") -> str:
    return f"<!-- data_refresh_daily {day}{n} -->"


def _split_first_line(text: str) -> tuple[str, str, str]:
    """(first line without its end, the line ending, the rest)."""
    m = re.search(r"\r\n|\n|\r", text)
    if m is None:
        return text, "\n", ""
    return text[:m.start()], m.group(0), text[m.end():]


def _notice_target() -> Path:
    if OWNER_FILE:
        return Path(OWNER_FILE)
    return Path(rdr.LOG_DIR) / "data_refresh_daily_FAILED.md"


def write_notice(day: date, step: str, rc: int, lines: list[str], final: bool, when: datetime) -> Path:
    """Insert the dated block directly under the first line of the owner's file; every other line stays. Atomic."""
    target = _notice_target()
    if not OWNER_FILE:
        logger.warning("LYNX_OWNER_FILE is not set: the failure notice goes to {}", target)
    if not OWNER_FILE or not target.exists():
        if OWNER_FILE:
            logger.warning("the owner's file {} does not exist: the failure notice goes to logs/data_refresh_daily_FAILED.md", target)
            target = Path(rdr.LOG_DIR) / "data_refresh_daily_FAILED.md"
    fallback = Path(rdr.LOG_DIR) / "data_refresh_daily_FAILED.md"
    try:
        text = target.read_bytes().decode("utf-8") if target.exists() else "# Data refresh failures\n"
    except UnicodeDecodeError:                                            # never rewrite the owner's file in another encoding
        logger.warning("the owner's file {} is not valid UTF-8 and is left as it is: the failure notice goes to {}", target, fallback)
        target = fallback
        text = target.read_bytes().decode("utf-8") if target.exists() else "# Data refresh failures\n"
    first, eol, rest = _split_first_line(text)
    tail = [scrub(ln) for ln in lines if ln.strip()][-5:]
    block = [_marker(str(day)), f"### Data refresh failed for {day} ({when:%Y-%m-%d %H:%M} IST)",
             f"- day: {day}", f"- failed step: {step}", f"- exit code {rc}",
             "- " + ("final attempt" if final else f"will retry at {RETRY_TIME}"), "- last log lines:"]
    block += [f"    {ln}" for ln in tail] + [_marker(str(day), " end"), ""]
    new = first + eol + eol.join(block) + eol + rest if rest or eol else first + "\n" + "\n".join(block) + "\n"
    rdr.atomic_write_text(target, new)
    return target


def resolve_notice(day: date, when: datetime) -> None:
    """Add one `resolved <time>` line inside the newest unresolved block of that day, in EACH of the owner's file and logs/ (a block can sit in
    both after a fixed owner file). Nothing is removed."""
    seen = []
    for target in (_notice_target(), Path(rdr.LOG_DIR) / "data_refresh_daily_FAILED.md"):
        if target in seen or not target.exists():
            continue
        seen.append(target)
        try:
            text = target.read_bytes().decode("utf-8")
        except UnicodeDecodeError:                                        # an owner's file that is not UTF-8 holds no block of ours
            continue
        start, end = _marker(str(day)), _marker(str(day), " end")
        pos = 0
        while True:
            a = text.find(start, pos)
            if a < 0:
                break
            b = text.find(end, a)
            if b < 0:
                break
            if "resolved" not in text[a:b]:
                eol = "\r\n" if "\r\n" in text else "\n"
                rdr.atomic_write_text(target, text[:b] + f"- resolved {when:%H:%M}{eol}" + text[b:])
                break
            pos = b + len(end)


# ------------------------------------------------------------------------------------------ checks
def is_session(day: date) -> bool:
    """True when D is a trading day of the committed list. fl.Refused (no usable list for D's year) propagates: the day is never guessed."""
    d = pd.Timestamp(day)
    calendar = fl.extend_calendar(pd.DatetimeIndex([d - pd.Timedelta(days=1)]), d, nse_holidays_path)
    return d in calendar


def _has_file(step: rdr.Step, day: date) -> bool:
    """A data file of the step that holds day D: its name carries D, or a range name <prefix>_<a>_<b> covers it."""
    for path in Path(rdr.DATA_DIRS[step.name]).glob("*.parquet"):
        found = rdr._DATE_RE.findall(path.stem)
        try:
            dates = [date.fromisoformat(x) for x in found]
        except ValueError:
            continue
        if dates and dates[0] <= day <= dates[-1]:
            return True
    return False


def ingest_problem(step: rdr.Step, day: date) -> str | None:
    """Why the step's result for D is not acceptable, or None. A missing file is a failure even when the ingester exited 0 and recorded
    `empty` or `holiday`: the source has not published it yet."""
    if step.monthly:                                                  # the lag rule: NSDL trails; failed months only
        bad = rdr.failed_records(rdr.MANIFEST_DIR / f"{step.name}.jsonl", day.replace(day=1), day)
        rdr._check_nsdl_lag(rdr.nsdl_newest_day(), day)
        return f"the manifest records failed for {sorted(bad)}: {list(bad.values())[:1]}" if bad else None
    status = None
    if step.has_manifest:
        records = rdr.last_records(rdr.MANIFEST_DIR / f"{step.name}.jsonl")
        key = f"{day}_{day}" if step.range_chunks else str(day)
        status, error = records.get(key, (None, ""))
        if status == "failed":
            return f"the manifest records failed for {key}: {error[:200]}"
    present = _has_file(step, day)
    if status == "holiday" and step.name in HOLIDAY_RECORD_OK:
        logger.info("step {}: the manifest records `holiday` for {} (accepted for this source; calendar says session)", step.name, day)
        return None
    if not present or status not in PASS_STATUS | {None}:
        return f"not yet published: no file for {day} (manifest status {status or 'none'})"
    return None


def _norm(value) -> str:
    """strip, NFKC, casefold, collapse whitespace; NaN, None and anything that is not text count as empty."""
    if not isinstance(value, str):
        return ""
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def is_ca_subject(category, text) -> bool:
    """True when CATEGORY or TEXT holds a corporate-action term and neither holds a buyback term."""
    c, x = _norm(category), _norm(text)
    if any(b in c or b in x for b in BUYBACK_TERMS):
        return False
    return any(term in c or term in x for term in CA_TERMS)


def _read_announcements(path: Path) -> pd.DataFrame:
    have_cols = set(pq.read_schema(path).names)
    if "CATEGORY" not in have_cols:                       # per file: merged with others a missing column would become silent blanks
        raise KeyError(f"{path.name}: no CATEGORY column")
    return pd.read_parquet(path, columns=[c for c in ("PUBLISHED_DATE", "CATEGORY", "TEXT", "TICKER") if c in have_cols])


def ca_symbols(day: date, since: date | None = None) -> tuple[list[str], list[str]]:
    """(symbols to refresh, symbols named but without a corporate-actions file yet) from the corporate-action announcements of D (final
    chunks and D's provisional file) and, from `since`, of every final chunk not yet acted on."""
    frames = []
    for a, b, name in rdr.chunk_files("announcements"):
        unacted = since is not None and b >= since
        if unacted or a <= day <= b:
            frame = _read_announcements(Path(rdr.DATA_DIRS["announcements"]) / name)
            when = pd.to_datetime(frame["PUBLISHED_DATE"]).dt.date
            frames.append(frame[(when == day) | ((when >= since) if unacted else False)])
    provisional = Path(ANNOUNCEMENTS_PROVISIONAL_DIR) / f"announcements_{day}_{day}.parquet"
    if provisional.exists():
        frame = _read_announcements(provisional)
        frames.append(frame[pd.to_datetime(frame["PUBLISHED_DATE"]).dt.date == day])
    if not frames:
        return [], []
    frame = pd.concat(frames, ignore_index=True)
    cats = frame["CATEGORY"]                                           # a chunk without CATEGORY is an error (a notice), never a silent skip
    texts = frame["TEXT"] if "TEXT" in frame else pd.Series([None] * len(frame), index=frame.index)
    hit = frame[pd.Series([is_ca_subject(c, x) for c, x in zip(cats, texts)], index=frame.index, dtype=bool)]
    named = sorted({str(t).strip() for t in hit["TICKER"].dropna() if str(t).strip()})
    have = {p.stem.lower(): p.stem for p in Path(CORPORATE_ACTIONS_DIR).glob("*.parquet")}     # case-insensitive; the file's own spelling goes on
    found = sorted({have[s.lower()] for s in named if s.lower() in have})
    return found, [s for s in named if s.lower() not in have]


# ------------------------------------------------------------------------------------------ announcements (ANN-1)
def _announcements(step: rdr.Step, day: date, timeout: int) -> tuple[int, str | None]:
    """(exit code, problem). Final chunks up to yesterday (IST); D itself, when it is today, only into the provisional folder."""
    import subprocess
    today = _now().date()
    end = today - timedelta(days=1)
    _, newest = rdr.effective_start(step, end, today)
    start = newest + timedelta(days=1) if newest else end

    def child(a: date, b: date, *flags: str) -> int:
        cmd = [sys.executable, "-m", step.module, "--start", a.isoformat(), "--end", b.isoformat(), *flags]
        logger.info("step {}: {}", step.name, " ".join(cmd[1:]))
        try:
            return subprocess.run(cmd, cwd=str(rdr.REPO_ROOT), timeout=timeout).returncode
        except subprocess.TimeoutExpired:
            logger.error("step {} timed out after {}s", step.name, timeout)
            return 124

    if start <= end:
        pending = rdr.read_state().get("ann_unacted_from")
        rdr.update_state(ann_unacted_from=min(pending or start.isoformat(), start.isoformat()))      # before the fetch: a crash loses nothing
        rc = child(start, end)
        if rc != 0:
            return rc, None
        missing = [d for d in (start + timedelta(days=i) for i in range((end - start).days + 1)) if not _has_file(step, d)]
        if missing:
            return 0, f"not yet published: no file for {missing[0]}..{missing[-1]}"
    else:
        logger.info("step {}: chunks on disk end {}; nothing new to fetch", step.name, newest)
    if day != today:
        return 0, None
    rc = child(day, day, "--provisional")
    if rc != 0:
        return rc, None
    folder = Path(ANNOUNCEMENTS_PROVISIONAL_DIR)
    status, error = rdr.last_records(folder / "_manifest.jsonl").get(f"{day}_{day}", (None, ""))
    if status != "ok" or not (folder / f"announcements_{day}_{day}.parquet").exists():
        return 0, f"not yet published: no provisional file for {day} (manifest status {status or 'none'}) {error[:200]}"
    return 0, None


# ------------------------------------------------------------------------------------------ downstream chain (R26c)
def changed_file() -> Path:
    return rdr.state_dir() / "data_refresh_daily_changed.json"


def daily_chain(day: date, changed: Path) -> list[tuple[str, list[str]]]:
    """The weekly chain without its corporate-actions step, with D's incremental path where a block has one. The full commands stay when
    D's changed-symbols file cannot be read, or when a later day's bhavcopy is on disk (the incremental path stops at D)."""
    chain = [(n, c) for n, c in rdr.downstream_commands(day) if n != "corporate_actions"]
    newest = rdr.newest_on_disk(rdr.DATA_DIRS["bhavcopy"])
    try:
        inc.read_changed_file(changed, day)
    except ValueError as exc:
        inc.log_fallback("daily chain", None, str(exc))
        return chain
    if newest is not None and newest > day:
        inc.log_fallback("daily chain", None, f"data through {newest} is on disk, later than {day}")
        return chain
    return rdr.incremental_commands(chain, day, changed)


# ------------------------------------------------------------------------------------------ run
class _Tail:
    """The log lines for the notice: those up to the first ERROR when there was one, else all lines so far."""

    def __init__(self, live, frozen):
        self.live, self.frozen = live, frozen

    def __iter__(self):
        return iter(self.frozen or self.live)


def _parse(argv):
    p = argparse.ArgumentParser(description="Daily data refresh for one NSE trading day.")
    p.add_argument("--date", type=rdr._parse_date, help="the day D (default: today in IST)")
    p.add_argument("--final-attempt", action="store_true", help="say 'final attempt' instead of 'will retry' in a failure notice")
    p.add_argument("--step-timeout-hours", type=rdr._positive_float, default=rdr.DEFAULT_STEP_TIMEOUT_HOURS)
    return p.parse_args(argv)


def _ingest_args(step: rdr.Step, day: date) -> list[str]:
    if not step.takes_range:
        return []
    if step.monthly:
        return ["--start", day.replace(day=1).isoformat(), "--refresh-months", "1", "--refetch-start-month"]
    return ["--start", day.isoformat(), "--end", day.isoformat()]


def _fail(day: date, step: str, rc: int, tail, final: bool) -> int:
    when = _now()
    rdr.update_state(last_failure={"day": str(day), "step": step, "rc": rc, "at": when.isoformat()}, in_progress=None)
    try:
        where = write_notice(day, step, rc, list(tail), final, when)
        logger.error("data refresh daily FAILED for {} at step {} (exit {}); notice written to {}", day, step, rc, where)
    except (OSError, UnicodeError) as e:
        logger.error("data refresh daily FAILED for {} at step {} (exit {}); the notice could not be written: {}", day, step, rc, type(e).__name__)
    return rc


def _run_daily(args, day: date, tail) -> int:
    import subprocess
    timeout = int(args.step_timeout_hours * 3600)
    final = args.final_attempt
    rdr.update_state(in_progress={"day": str(day), "step": "calendar"})
    try:
        session = is_session(day)
    except fl.Refused as e:
        logger.error("data refresh daily REFUSED for {}: {}", day, e)
        return _fail(day, "calendar", 2, [str(e)], final)
    if not session:
        logger.info("{} is a weekend or a holiday of the committed list: holiday, nothing to do", day)
        rdr.update_state(last_complete_day=str(day), in_progress=None)
        return 0

    key = {"daily": str(day)}
    cp = rdr.state_dir() / "data_refresh_daily_checkpoint.json"          # its own file: a weekly run's checkpoint is never touched
    completed = rdr._read_checkpoint(key, cp)
    if completed:
        logger.info("daily checkpoint found for {}: completed {}", day, completed)
    rows: list = []
    t0 = time.monotonic()

    def step_done(name):
        completed.append(name)
        rdr._write_checkpoint(key, completed, cp)

    for step in rdr.STEPS:
        name = FAIL_PREFIX + step.name
        if name in completed:
            rows.append((name, "skipped (checkpoint)", 0.0))
            continue
        rdr._heartbeat()
        rdr.update_state(in_progress={"day": str(day), "step": name})
        began = time.monotonic()
        if step.range_chunks:
            rc, problem = _announcements(step, day, timeout)
            if rc != 0:
                logger.error("step {} FAILED with exit code {}", step.name, rc)
                return _fail(day, step.name, rc, tail, final)
        else:
            cmd = [sys.executable, "-m", step.module] + _ingest_args(step, day)
            logger.info("step {}: {}", step.name, " ".join(cmd[1:]))
            try:
                rc = subprocess.run(cmd, cwd=str(rdr.REPO_ROOT), timeout=timeout).returncode
            except subprocess.TimeoutExpired:
                logger.error("step {} FAILED: timed out after {}s", step.name, timeout)
                return _fail(day, step.name, 124, tail, final)
            if rc != 0:
                logger.error("step {} FAILED with exit code {}: {}", step.name, rc, " ".join(cmd[1:]))
                return _fail(day, step.name, rc, tail, final)
        if not step.range_chunks:
            problem = ingest_problem(step, day)
        if problem:
            logger.error("step {} FAILED: {}", step.name, problem)
            return _fail(day, step.name, 1, tail, final)
        rdr._currency(step)
        if step.name == "fii_dii":
            rdr._check_fii_dii(day)
        rows.append((name, "ok", time.monotonic() - began))
        step_done(name)

    if "corporate_actions" not in completed:
        rdr.update_state(in_progress={"day": str(day), "step": "corporate_actions"})
        pending = rdr.read_state().get("ann_unacted_from")
        symbols, unfiled = ca_symbols(day, date.fromisoformat(pending) if pending else None)
        if unfiled:
            logger.info("corporate actions: {} named symbol(s) have no corporate-actions file yet and are left to the weekly full scan: {}",
                        len(unfiled), unfiled)
        if not symbols:
            logger.info("corporate actions: no symbols named in {}'s corporate-action announcements; step skipped", day)
        else:
            cmd = [sys.executable, "-m", "data.ingest_corporate_actions", "--refresh-from", str(day), "--symbols", *symbols]
            logger.info("corporate actions: {}", " ".join(cmd[1:]))
            try:
                rc = subprocess.run(cmd, cwd=str(rdr.REPO_ROOT), timeout=timeout).returncode
            except subprocess.TimeoutExpired:
                return _fail(day, "corporate_actions", 124, tail, final)
            if rc != 0:
                logger.error("corporate actions FAILED with exit code {}", rc)
                return _fail(day, "corporate_actions", rc, tail, final)
        inc.write_changed_file(changed_file(), day, symbols)          # before the step is marked done: a rerun still knows them
        step_done("corporate_actions")
        rdr.update_state(ann_unacted_from=None)

    chain = daily_chain(day, changed_file())
    ns = SimpleNamespace(restart_downstream=False)
    rc = rdr._run_downstream(ns, day, day, timeout, rows, t0, commands=chain, key=key, checkpoint=cp,
                             on_step=lambda n: rdr.update_state(in_progress={"day": str(day), "step": n}))
    if rc != 0:
        failed = next((r[0] for r in reversed(rows) if str(r[1]).startswith("FAILED")), "downstream")
        return _fail(day, failed, rc, tail, final)
    rdr.update_state(last_complete_day=str(day), in_progress=None)
    resolve_notice(day, _now())
    logger.info("data refresh daily complete for {}: ten ingesters, corporate actions, downstream chain and the history guard passed", day)
    return 0


def main(argv=None) -> int:
    args = _parse(argv)
    day = date.fromisoformat(args.date) if args.date else _now().date()
    Path(rdr.LOG_DIR).mkdir(parents=True, exist_ok=True)
    live: deque = deque(maxlen=60)
    frozen: list = []                                              # the lines up to the first ERROR: the failing step's own output, not the wrap-up

    def keep(m):
        if not frozen:
            live.append(str(m).rstrip(chr(13) + chr(10)))
            if m.record["level"].name == "ERROR":
                frozen.extend(live)
    sinks = [logger.add(Path(rdr.LOG_DIR) / f"data_refresh_daily_{_now():%Y%m%d_%H%M%S}.log", level="INFO", encoding="utf-8"),
             logger.add(keep, level="INFO", format="{message}")]
    tail = _Tail(live, frozen)
    lock = RefreshLock("daily", str(day))
    try:
        if not lock.acquire(args.step_timeout_hours * 3600):
            return 0
        if rdr.read_state().get("last_complete_day") == str(day):
            logger.info("data refresh daily: {} is already complete; exiting 0", day)
            return 0
        try:
            return _run_daily(args, day, tail)
        except KeyboardInterrupt:
            logger.error("data refresh daily interrupted (Ctrl-C)")
            return 130
        except Exception as exc:                                   # noqa: BLE001 - any other error is a failure with a notice, never a silent exit
            step = (rdr.read_state().get("in_progress") or {}).get("step") or "crash"
            logger.error("data refresh daily CRASHED at step {}: {}: {}", step, type(exc).__name__, scrub(str(exc))[:300])
            logger.opt(exception=False).debug("crash")
            return _fail(day, step.removeprefix(FAIL_PREFIX), 1, tail, args.final_attempt)
    finally:
        rdr.print_refusals()                                       # holiday, skip and failure too
        lock.release()
        for s in sinks:
            logger.remove(s)


if __name__ == "__main__":
    sys.exit(main())
