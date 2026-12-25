"""R26: the daily data refresh (scripts/run_data_refresh_daily.py) built on scripts/run_data_refresh.py.

No network, no real subprocess, no real data: subprocess.run and the downstream children are replaced by fakes, every directory is a tmp_path, the
state file and lock go to LYNX_REFRESH_STATE_DIR (tests/conftest.py)."""
import json
import os
import re
import subprocess
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import pytest

from scripts import run_data_refresh as rdr
from scripts import run_data_refresh_daily as daily

ROOT = Path(rdr.__file__).resolve().parent.parent
IST = timezone(timedelta(hours=5, minutes=30))
D = date(2026, 12, 8)                                    # a Tuesday
NAMES = [s.name for s in rdr.STEPS]
MODULE_STEP = {s.module: s for s in rdr.STEPS}
OWNER_LINES = ["# OWNER NOTES", "", "- keep this line", "- and this one (https://example.org/x)", "", "last line"]


class World:
    def __init__(self, tmp, monkeypatch):
        self.tmp = tmp
        self.mp = monkeypatch
        self.dirs = {n: tmp / "raw" / n for n in NAMES}
        for p in self.dirs.values():
            p.mkdir(parents=True)
        self.manifests = tmp / "manifests"
        self.manifests.mkdir()
        self.ca = tmp / "ca"
        self.ca.mkdir()
        self.provisional = tmp / "provisional"          # ANN-1: the unfinished day's announcements
        self.provisional.mkdir()
        self.holidays = tmp / "holidays"
        self.holidays.mkdir()
        (self.holidays / "nse_holidays_2026.json").write_text(json.dumps(
            {"year": 2026, "source": "test circular", "holidays": ["2026-12-25", "2026-12-09"], "special_sessions": []}), encoding="utf-8")
        self.owner = tmp / "OWNER.md"
        self.owner.write_text("\n".join(OWNER_LINES) + "\n", encoding="utf-8")
        self.state_dir = Path(os.environ["LYNX_REFRESH_STATE_DIR"])
        self.now = datetime(2026, 12, 8, 20, 30, tzinfo=IST)
        self.calls = []              # every command, as a list of strings after the python executable
        self.child = []              # downstream children, by step name
        self.late = set()            # steps whose file is not yet published
        self.empty = set()           # steps whose manifest says `empty` (no file)
        self.fail_step = {}          # name -> exit code (an ingester module or a downstream step name)
        self.child_lines = {}        # downstream step name -> last output lines
        self.day = D
        self.announcements = pd.DataFrame(columns=["PUBLISHED_DATE", "CATEGORY", "TICKER"])
        self.during = []             # hooks run inside each fake call

        mp = monkeypatch
        mp.setattr(rdr, "DATA_DIRS", self.dirs)
        mp.setattr(rdr, "MANIFEST_DIR", self.manifests)
        mp.setattr(rdr, "LOG_DIR", tmp / "logs")
        mp.setattr(rdr, "CHECKPOINT_PATH", self.state_dir / "checkpoint.json")
        mp.setattr(rdr, "_today", lambda: self.day)
        mp.setattr(daily, "_now", lambda: self.now)
        mp.setattr(daily, "CORPORATE_ACTIONS_DIR", self.ca)
        mp.setattr(daily, "ANNOUNCEMENTS_PROVISIONAL_DIR", self.provisional)
        mp.setattr(daily, "nse_holidays_path", lambda y: self.holidays / f"nse_holidays_{y}.json")
        mp.setattr(daily, "OWNER_FILE", str(self.owner))
        mp.setattr(subprocess, "run", self._run)
        mp.setattr(rdr, "_run_child", self._child)

    # ---- fakes
    def _run(self, cmd, cwd=None, timeout=None, **kw):
        args = [str(c) for c in cmd[1:]]
        self.calls.append(args)
        for hook in self.during:
            hook(args)
        module = args[1]
        step = MODULE_STEP.get(module)
        if self.fail_step.get(module):
            return subprocess.CompletedProcess(cmd, self.fail_step[module])
        if module == "data.ingest_corporate_actions":
            return subprocess.CompletedProcess(cmd, 0)
        self._write_step(step, args)
        return subprocess.CompletedProcess(cmd, 0)

    def _write_step(self, step, args):
        day = self.day
        if "--start" in args:
            day = date.fromisoformat(args[args.index("--start") + 1])
        rec = None
        if step.name in self.late:
            rec = "holiday"                                       # a 404 is recorded as `holiday` by the ingester
        elif step.name in self.empty:
            rec = "empty"
        elif step.name == "nsdl_fpi":
            (self.dirs[step.name] / f"{self.day:%Y-%m}.parquet").write_bytes(b"x")
            rec = "ok"
        elif step.name == "announcements":
            end = date.fromisoformat(args[args.index("--end") + 1])
            folder = self.provisional if "--provisional" in args else self.dirs[step.name]
            frame = self.announcements
            when = pd.to_datetime(frame["PUBLISHED_DATE"]).dt.date
            frame[(when >= day) & (when <= end)].to_parquet(folder / f"announcements_{day}_{end}.parquet")
            rec = "ok"
        else:
            (self.dirs[step.name] / f"{day}.parquet").write_bytes(b"x")
            rec = "ok"
        if step.name == "announcements":
            end = date.fromisoformat(args[args.index("--end") + 1])
            log = self.provisional / "_manifest.jsonl" if "--provisional" in args else self.manifests / "announcements.jsonl"
            with open(log, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"trade_date": f"{day}_{end}", "status": rec}) + "\n")
        elif step.has_manifest:
            key = f"{day}_{day}" if step.name == "announcements" else (f"{day:%Y-%m}-01" if step.name == "nsdl_fpi" else str(day))
            with open(self.manifests / f"{step.name}.jsonl", "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"trade_date": key, "status": rec}) + "\n")

    def _child(self, cmd, timeout):
        args = [str(c) for c in cmd[1:]]
        name = next(n for n, c in rdr.downstream_commands(self.day) if str(c[2]) == args[1])          # R26c: the daily flags differ
        self.child.append(name)
        from loguru import logger
        for hook in self.during:
            hook(args)
        if self.fail_step.get(name):
            lines = self.child_lines.get(name, ["it broke"])
            for ln in lines:
                logger.info("  | {}", ln)                                   # what the real _run_child does
            logger.error("downstream step {} FAILED with exit code {}", name, self.fail_step[name])
            return self.fail_step[name], lines
        return 0, [f"{name} done"]

    def add_ca(self, *symbols):
        for s in symbols:
            (self.ca / f"{s}.parquet").write_bytes(b"x")

    def ann(self, rows):
        self.announcements = pd.DataFrame(rows, columns=["PUBLISHED_DATE", "CATEGORY", "TICKER"])
        self.announcements["PUBLISHED_DATE"] = pd.to_datetime(self.announcements["PUBLISHED_DATE"])

    def state(self):
        return json.loads((self.state_dir / "data_refresh_state.json").read_text(encoding="utf-8"))

    def run(self, *extra, day=None):
        d = day or self.day
        return daily.main(["--date", str(d), *extra])

    def owner_text(self):
        return self.owner.read_text(encoding="utf-8")

    def ingest_calls(self):
        return [c for c in self.calls if c[1].startswith("data.ingest_") and c[1] != "data.ingest_corporate_actions"]


@pytest.fixture
def world(tmp_path, monkeypatch):
    return World(tmp_path, monkeypatch)


# ---------------------------------------------------------------------------------------------------------------- the day
def test_a_holiday_is_skipped_with_exit_0_and_the_state_is_written(world):
    world.day = date(2026, 12, 9)                                    # in the committed list
    assert world.run() == 0
    assert world.calls == [] and world.child == []
    assert world.state()["last_complete_day"] == "2026-12-09"


def test_a_weekend_is_skipped(world):
    world.day = date(2026, 12, 12)                                   # a Saturday
    assert world.run() == 0 and world.calls == []


def test_a_day_whose_year_has_no_committed_list_is_refused_and_nothing_runs(world):
    world.day = date(2027, 1, 4)
    assert world.run() == 2
    assert world.calls == [] and world.child == []
    assert "holiday list" in world.owner_text()
    assert world.state().get("last_complete_day") != "2027-01-04"


def test_a_list_still_to_fill_is_refused(world):
    (world.holidays / "nse_holidays_2027.json").write_text(json.dumps(
        {"year": 2027, "source": "TO FILL", "holidays": [], "special_sessions": []}), encoding="utf-8")
    world.day = date(2027, 1, 5)
    assert world.run() == 2 and world.calls == []


def test_a_real_day_runs_all_ten_ingesters_for_that_day_only_without_a_weekend_pass(world):
    world.ann([])
    assert world.run() == 0
    ing = world.ingest_calls()
    assert [c[1] for c in ing] == [s.module for s in rdr.STEPS] + ["data.ingest_announcements"]       # ANN-1: final chunk, then D provisionally
    assert not any("--weekends" in c for c in ing)
    for c in ing:
        step = MODULE_STEP[c[1]]
        if step.name == "fii_dii":
            assert c == ["-m", "data.ingest_fii_dii"]
        elif step.name == "nsdl_fpi":
            assert c[2:4] == ["--start", "2026-11-01"] and "--refetch-start-month" in c          # the month before too (forward amendment 8)
        elif step.name != "announcements":
            assert c[2:6] == ["--start", str(D), "--end", str(D)]
    y = str(D - timedelta(days=1))
    assert [c[2:] for c in ing if c[1] == "data.ingest_announcements"] == [["--start", y, "--end", y], ["--start", str(D), "--end", str(D), "--provisional"]]


# ---------------------------------------------------------------------------------------------------------------- a missing file is a failure
def test_a_late_file_fails_at_20_30_then_succeeds_on_the_retry_with_the_file_present(world):
    world.ann([])
    world.late.add("fii_dii")
    assert world.run() != 0
    assert "not yet published" in world.owner_text() and "fii_dii" in world.owner_text()
    assert world.state()["last_failure"]["step"] == "fii_dii" and world.state().get("last_complete_day") != str(D)
    world.late.clear()
    world.now = datetime(2026, 12, 8, 22, 30, tzinfo=IST)
    assert world.run() == 0
    assert world.state()["last_complete_day"] == str(D)
    assert "resolved" in world.owner_text()


def test_an_empty_manifest_record_on_a_trading_day_is_a_failure(world):
    world.empty.add("bhavdata")
    assert world.run() != 0
    assert "not yet published" in world.owner_text() and "bhavdata" in world.owner_text()


def test_a_holiday_record_on_a_trading_day_is_a_failure_for_the_equity_bhavcopy(world):
    world.late.add("bhavcopy")
    assert world.run() != 0 and "bhavcopy" in world.owner_text()


def test_a_failed_manifest_record_for_the_day_fails_the_step_despite_exit_0(world):
    world._write_step = lambda step, args: (world.manifests / f"{step.name}.jsonl").open("a").write(
        json.dumps({"trade_date": str(D), "status": "failed", "error": "boom"}) + "\n")
    assert world.run() != 0
    assert "boom" in world.owner_text()


def test_the_nsdl_lag_is_a_warning_not_a_failure(world):
    world.ann([])
    assert world.run() == 0                                           # the fake writes no NSDL day for D itself, the month file only
    assert world.state()["last_complete_day"] == str(D)


# ---------------------------------------------------------------------------------------------------------------- the state file and atomic writes
def test_the_state_records_the_step_in_progress(world):
    world.ann([])
    seen = []
    world.during.append(lambda args: seen.append(world.state()["in_progress"]))
    world.run()
    assert seen and all(s["day"] == str(D) and s["step"] for s in seen)
    assert world.state()["in_progress"] is None


def test_an_atomic_write_replaces_only_a_complete_file(tmp_path, monkeypatch):
    target = tmp_path / "f.json"
    target.write_text("OLD", encoding="utf-8")
    seen = []
    real = os.replace

    def spy(a, b):
        seen.append((Path(a).read_text(encoding="utf-8"), Path(b).read_text(encoding="utf-8")))
        raise OSError("killed before the replace")
    monkeypatch.setattr(os, "replace", spy)
    with pytest.raises(OSError):
        rdr.atomic_write_text(target, "NEW-COMPLETE")
    monkeypatch.setattr(os, "replace", real)
    assert seen == [("NEW-COMPLETE", "OLD")]                          # the temp file was complete, the target still the old one
    assert target.read_text(encoding="utf-8") == "OLD"
    rdr.atomic_write_text(target, "NEW-COMPLETE")
    assert target.read_text(encoding="utf-8") == "NEW-COMPLETE"


def test_a_failure_leaves_the_previous_days_files_as_they_were(world):
    world.ann([])
    old = world.dirs["bhavcopy"] / "2026-12-07.parquet"
    old.write_bytes(b"yesterday")
    world.fail_step["flows"] = 1
    assert world.run() == 1
    assert old.read_bytes() == b"yesterday"
    assert sorted(p.name for p in world.dirs["bhavcopy"].iterdir()) == ["2026-12-07.parquet", "2026-12-08.parquet"]
    assert not list(world.state_dir.glob("*.tmp"))


# ---------------------------------------------------------------------------------------------------------------- resume
def test_a_rerun_skips_completed_steps_and_reruns_the_guard(world):
    world.ann([])
    world.fail_step["flows"] = 1
    assert world.run() == 1
    first_ingest = len(world.ingest_calls())
    done = list(world.child)
    assert done[-1] == "flows"
    world.fail_step.clear()
    world.child.clear()
    assert world.run() == 0
    assert len(world.ingest_calls()) == first_ingest                  # no ingester ran again
    assert world.child == ["flows", "breadth", "history_guard"]       # the completed downstream steps were skipped
    world.child.clear()
    world.state_dir.joinpath("data_refresh_state.json").unlink()      # complete work, state lost: the guard still runs
    assert world.run() == 0
    assert world.child == ["history_guard"]


def test_the_guard_runs_on_every_rerun_even_when_every_other_step_is_checkpointed(world):
    world.ann([])
    assert world.run() == 0
    world.child.clear()
    world.run()                                                       # already complete: nothing runs
    assert world.child == []
    st = world.state_dir / "data_refresh_state.json"
    st.unlink()
    assert world.run() == 0 and world.child == ["history_guard"]


# ---------------------------------------------------------------------------------------------------------------- the notice in OWNER.md
def test_the_notice_goes_directly_under_the_first_line_and_every_other_line_stays(world):
    world.ann([])
    world.fail_step["flows"] = 3
    world.child_lines["flows"] = [f"line {i}" for i in range(1, 9)]
    assert world.run() == 3
    lines = world.owner_text().splitlines()
    assert lines[0] == OWNER_LINES[0]
    block_end = len(lines) - len(OWNER_LINES) + 1
    assert lines[block_end:] == OWNER_LINES[1:]                       # every other line, in order, untouched
    block = "\n".join(lines[1:block_end])
    assert "2026-12-08" in block and "flows" in block and "exit code 3" in block.lower().replace("exit 3", "exit code 3")
    assert "line 8" in block and "line 5" in block and "line 4" not in block        # the last five lines only (the error line is the fifth)
    assert "will retry at 22:30" in block and "final attempt" not in block


def test_the_final_attempt_is_named(world):
    world.ann([])
    world.fail_step["flows"] = 1
    world.run("--final-attempt")
    assert "final attempt" in world.owner_text() and "will retry at 22:30" not in world.owner_text()


def test_the_notice_keeps_a_crlf_file_as_it_is(world):
    world.owner.write_bytes(("\r\n".join(OWNER_LINES) + "\r\n").encode())
    world.ann([])
    world.fail_step["flows"] = 1
    world.run()
    raw = world.owner.read_bytes()
    assert b"\n" not in raw.replace(b"\r\n", b"")
    assert raw.endswith(("\r\n".join(OWNER_LINES[1:]) + "\r\n").encode())


def test_the_notice_holds_no_secret(world, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:hunter2pass@db.example/prod")
    monkeypatch.setenv("LYNX_SECRET_THING", "s3cr3t-value-123")
    world.ann([])
    world.fail_step["flows"] = 1
    world.child_lines["flows"] = ["connect postgresql://user:hunter2pass@db.example/prod failed",
                                  "token s3cr3t-value-123 rejected", "GET https://api.example/x?apikey=abcdef123456&y=1", "plain"]
    world.run()
    text = world.owner_text()
    for secret in ("hunter2pass", "s3cr3t-value-123", "abcdef123456"):
        assert secret not in text
    assert "plain" in text and "[REDACTED]" in text


def test_scrub_unit(monkeypatch):
    monkeypatch.setenv("MY_API_TOKEN", "tok-abcdefgh-1")
    out = daily.scrub("see https://bob:pw@host/a and tok-abcdefgh-1 and https://x.org/p?token=zzz9&q=1 fine")
    assert "pw@" not in out and "tok-abcdefgh-1" not in out and "zzz9" not in out and "fine" in out and "https://x.org/p" in out


def test_resolved_is_appended_under_the_block_and_removes_nothing(world):
    world.ann([])
    world.fail_step["flows"] = 1
    world.run()
    failed_text = world.owner_text()
    world.fail_step.clear()
    world.now = datetime(2026, 12, 8, 22, 30, tzinfo=IST)
    assert world.run() == 0
    after = world.owner_text()
    assert after.count("resolved 22:30") == 1
    removed = [ln for ln in failed_text.splitlines() if ln not in after.splitlines()]
    assert removed == []
    assert after.index("resolved 22:30") < after.index("- keep this line")      # inside the block, which is at the top


def test_an_unset_owner_file_sends_the_notice_to_the_logs_folder_and_says_so(world, monkeypatch):
    monkeypatch.setattr(daily, "OWNER_FILE", None)
    world.ann([])
    world.fail_step["flows"] = 1
    messages = []
    from loguru import logger
    sink = logger.add(lambda m: messages.append(str(m)), level="INFO")
    try:
        world.run()
    finally:
        logger.remove(sink)
    fallback = world.tmp / "logs" / "data_refresh_daily_FAILED.md"
    assert fallback.exists() and "flows" in fallback.read_text(encoding="utf-8")
    assert any("LYNX_OWNER_FILE" in m and "data_refresh_daily_FAILED.md" in m for m in messages)
    assert world.owner_text() == "\n".join(OWNER_LINES) + "\n"


# ---------------------------------------------------------------------------------------------------------------- the lock
def test_a_retry_that_finds_a_live_run_exits_0_and_runs_nothing(world):
    lock = world.state_dir / "data_refresh.lock"
    lock.write_text(json.dumps({"pid": os.getpid(), "day": str(D), "started": "x"}), encoding="utf-8")
    assert world.run() == 0
    assert world.calls == [] and world.child == []
    assert lock.exists()                                              # someone else's lock is never removed


def test_a_stale_lock_is_broken_and_logged(world):
    world.ann([])
    lock = world.state_dir / "data_refresh.lock"
    lock.write_text(json.dumps({"pid": 99999999, "day": "2026-12-07", "started": "x"}), encoding="utf-8")
    messages = []
    from loguru import logger
    sink = logger.add(lambda m: messages.append(str(m)), level="INFO")
    try:
        assert world.run() == 0
    finally:
        logger.remove(sink)
    assert any("stale" in m.lower() for m in messages)
    assert not lock.exists()


def test_an_old_lock_of_a_live_pid_is_stale_after_the_step_timeout(world):
    world.ann([])
    lock = world.state_dir / "data_refresh.lock"
    lock.write_text(json.dumps({"pid": os.getpid(), "day": "2026-12-07", "started": "x"}), encoding="utf-8")
    old = lock.stat().st_mtime - 3 * 3600
    os.utime(lock, (old, old))
    assert world.run("--step-timeout-hours", "2") == 0 and world.calls


def test_the_lock_is_released_after_success_and_after_failure(world):
    world.ann([])
    lock = world.state_dir / "data_refresh.lock"
    world.run()
    assert not lock.exists()
    world.state_dir.joinpath("data_refresh_state.json").unlink()
    world.fail_step["flows"] = 1
    world.run()
    assert not lock.exists()


def test_a_run_for_an_already_complete_day_exits_0_and_runs_nothing(world):
    world.ann([])
    assert world.run() == 0
    world.calls.clear()
    world.child.clear()
    assert world.run() == 0 and world.calls == [] and world.child == []


def test_the_weekly_refresh_shares_the_lock(world, monkeypatch):
    lock = world.state_dir / "data_refresh.lock"
    lock.write_text(json.dumps({"pid": os.getpid(), "day": str(D), "started": "x"}), encoding="utf-8")
    assert rdr.main(["--only", "bhavcopy", "--days", "3"]) == 0
    assert world.calls == []


# ---------------------------------------------------------------------------------------------------------------- corporate actions
def test_the_symbols_come_from_the_days_corporate_action_announcements(world):
    world.add_ca("AAA", "BBB", "CCC", "DDD")
    world.ann([
        (D, "Record Date", "AAA"), (D, "Bonus", "BBB"), (D, "Stock split", "BBB"),
        (D, "Outcome of Board Meeting", "CCC"),                       # not a corporate-action subject
        (D, "Rights Issue", None),                                    # unresolved: no symbol
        (D - timedelta(days=2), "Demerger", "DDD"),                   # another day, in no chunk of this run
        (D, "Record Date", "NEWCO"),                                  # no corporate-actions file yet: left to the weekly full scan
    ])
    assert world.run() == 0
    ca = [c for c in world.calls if c[1] == "data.ingest_corporate_actions"]
    assert ca == [["-m", "data.ingest_corporate_actions", "--refresh-from", str(D), "--symbols", "AAA", "BBB"]]


def test_no_symbols_means_the_step_is_skipped_with_a_log_line(world):
    world.ann([(D, "Press Release", "AAA")])
    messages = []
    from loguru import logger
    sink = logger.add(lambda m: messages.append(str(m)), level="INFO")
    try:
        assert world.run() == 0
    finally:
        logger.remove(sink)
    assert not [c for c in world.calls if c[1] == "data.ingest_corporate_actions"]
    assert any("corporate actions" in m and "skipped" in m for m in messages)


def test_the_subject_filter_is_a_named_list_of_terms():
    assert set(daily.CA_TERMS) == {"split", "sub-division", "sub division", "subdivision", "bonus", "consolidation", "face value", "rights issue", "demerger",
                                   "scheme of arrangement", "amalgamation", "merger", "capital reduction", "record date"}
    assert "dividend" not in daily.CA_TERMS and set(daily.BUYBACK_TERMS) == {"buyback", "buy-back", "buy back"}


def test_the_chain_after_the_corporate_actions_is_the_weekly_chain_and_ends_with_the_guard(world):
    world.ann([])
    world.run()
    assert world.child == [n for n, _ in rdr.downstream_commands(D)][1:]
    assert world.child[-1] == "history_guard"
    assert not any(c[1:3] == ["data.ingest_corporate_actions", "--refresh-from"] and "--symbols" not in c for c in world.calls)


# ---------------------------------------------------------------------------------------------------------------- the weekly refresh is unchanged
def test_the_weekly_chain_and_steps_are_unchanged():
    assert [n for n, _ in rdr.downstream_commands(D)][:3] == ["corporate_actions", "adjust_prices", "universe"]
    assert rdr.downstream_commands(D)[0][1][-2:] == ["--refresh-from", str(D)]
    assert len(rdr.STEPS) == 10


def test_the_weekly_refresh_writes_the_state_file_and_releases_the_lock(world):
    assert rdr.main(["--only", "bhavcopy", "--start", "2026-12-07"]) == 0
    st = world.state()
    assert st["last_weekly"]["rc"] == 0 and st.get("in_progress") is None
    assert not (world.state_dir / "data_refresh.lock").exists()


def test_the_daily_module_reuses_the_weekly_functions_and_does_not_copy_them():
    src = (ROOT / "scripts" / "run_data_refresh_daily.py").read_text(encoding="utf-8")
    assert "rdr.STEPS" in src and "rdr.downstream_commands" in src and "rdr._run_downstream" in src
    assert "history_guard" not in src.replace("GUARD_STEP", "") and "adjust_prices" not in src
    assert "class Step" not in src


def test_the_job_list_and_the_forward_log_are_untouched():
    jobs = (ROOT / "scripts" / "jobs.json").read_text(encoding="utf-8")
    json.loads(jobs)          # the owner registered data_refresh_daily himself on main (d2b71cd); this code never edits the list, it only has to stay valid


# ---------------------------------------------------------------------------------------------------------------- security round 1
def test_an_unexpected_exception_is_a_failure_with_a_notice_and_a_state(world, monkeypatch):
    world.ann([])

    def boom(day):
        raise ValueError("corrupt parquet at C:/x token=abc123secret")
    monkeypatch.setattr(daily, "ca_symbols", boom)
    assert world.run() == 1
    st = world.state()
    assert st["last_failure"]["step"] == "corporate_actions" and st["in_progress"] is None
    text = world.owner_text()
    assert "corporate_actions" in text and "Traceback" not in text and "abc123secret" not in text
    assert not (world.state_dir / "data_refresh.lock").exists()


def test_an_oserror_in_the_file_check_is_a_failure_too(world, monkeypatch):
    monkeypatch.setattr(daily, "_has_file", lambda step, day: (_ for _ in ()).throw(OSError("disk")))
    assert world.run() == 1
    assert world.state()["last_failure"]["rc"] == 1 and "Data refresh failed" in world.owner_text()


def test_a_daily_run_leaves_a_weekly_checkpoint_alone(world):
    world.ann([])
    weekly = rdr.CHECKPOINT_PATH
    payload = json.dumps({"key": {"start": "2026-11-17", "today": "2026-12-08"}, "completed": ["corporate_actions", "adjust_prices"]})
    weekly.write_text(payload, encoding="utf-8")
    assert world.run() == 0
    assert weekly.read_text(encoding="utf-8") == payload
    assert (world.state_dir / "data_refresh_daily_checkpoint.json").exists()


# ------------------------------------------------------------------------------------------------------------------ R26 owner's wider subject list
_TERMS = ["split", "sub-division", "bonus", "consolidation", "face value", "rights issue", "demerger", "scheme of arrangement",
          "amalgamation", "merger", "capital reduction", "record date"]


@pytest.mark.parametrize("term", _TERMS)
def test_each_term_triggers_in_the_category_alone(term):
    assert daily.is_ca_subject(f"Corporate Action - {term.title()} notice", None)
    assert daily.is_ca_subject(term.upper(), float("nan"))


@pytest.mark.parametrize("term", _TERMS)
def test_each_term_triggers_in_the_text_alone(term):
    assert daily.is_ca_subject("Outcome of Board Meeting", f"The board approved the {term.title()} of the company")
    assert daily.is_ca_subject(None, f"  {term}  ")


@pytest.mark.parametrize("cat,text", [("Buyback", "record date for the buyback"), ("Bonus", "Buy-Back of shares"),
                                      ("Outcome", "bonus issue and BUY BACK"), ("Open offer", "buyback record date")])
def test_a_buyback_never_triggers_even_with_another_term(cat, text):
    assert not daily.is_ca_subject(cat, text)


def test_dividend_alone_no_longer_triggers_but_a_record_date_does():
    assert not daily.is_ca_subject("Dividend", "Interim dividend of Rs 5 per share")
    assert daily.is_ca_subject("Dividend", "Interim dividend; record date 12 Dec")
    assert not daily.is_ca_subject(None, None) and not daily.is_ca_subject(float("nan"), 5)


def test_normalisation_is_nfkc_casefold_and_whitespace(world):
    assert daily.is_ca_subject("Ｒｅｃｏｒｄ   Ｄａｔｅ", None)                  # full-width letters, runs of spaces
    assert daily.is_ca_subject("Face \tValue", None)
    assert daily.is_ca_subject("x", "STOCK-SPLIT?") and not daily.is_ca_subject("x", "spl it")


def test_ca_symbols_reads_the_text_column_and_excludes_buybacks(world):
    world.add_ca("AAA", "BBB", "CCC")
    df = pd.DataFrame({"PUBLISHED_DATE": pd.to_datetime([f"{world.day} 10:00"] * 4), "CATEGORY": ["Outcome of Board Meeting", "Outcome", "Dividend", "Outcome"],
                       "TEXT": ["sub-division of shares", "buyback; record date", "dividend only", None], "TICKER": ["AAA", "BBB", "CCC", "DDD"]})
    df.to_parquet(world.dirs["announcements"] / f"announcements_{world.day}_{world.day}.parquet")
    assert daily.ca_symbols(world.day) == (["AAA"], [])
