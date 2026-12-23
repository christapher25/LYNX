"""DECIDE-SCHED: the scheduled wrapper of `decide --auto` and its alert. Stand-in calendar, chain and decide command; the owner's file is the
conftest redirect (daily.OWNER_FILE)."""
from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime
from pathlib import Path

import pandas as pd
import pytest

import config
from scripts import forward_decide_scheduled as sched
from scripts import run_data_refresh as rdr
from scripts import run_data_refresh_daily as daily
from scripts import run_forward_log as cli
from scripts import run_job
from vanta import forward_log as fl

CAL = pd.bdate_range("2026-12-28", "2027-01-29")
LIVE = "2027-01-04"


def central(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=sched.CENTRAL)


class World:
    """A stand-in chain folder, a fixed clock and a decide command that answers what the test says."""

    def __init__(self, tmp_path, monkeypatch):
        self.mp = monkeypatch
        self.root = tmp_path / "forward_log"
        self.now = central("2027-01-08T09:45")          # Friday of the first live week
        self.calls: list[list[str]] = []
        self.answer = (2, "refused: stale input (nothing was written)")
        monkeypatch.setattr(sched, "_log_root", lambda: self.root)
        self.head = tmp_path / "forward_log_head.txt"
        monkeypatch.setattr(sched, "_head_file", lambda: self.head)
        self.jobs = tmp_path / "jobs"
        self.jobs.mkdir()
        monkeypatch.setattr(run_job, "STATE_DIR", self.jobs)
        monkeypatch.setattr(rdr, "LOG_DIR", tmp_path / "logs")
        monkeypatch.setattr(sched, "_now", lambda: self.now)
        monkeypatch.setattr(sched, "_calendar", lambda today: CAL)
        monkeypatch.setattr(sched, "_run_decide", self.decide)

    def log(self):
        return fl.ForwardLog(self.root, clock=lambda: self.now)

    def go_live(self, day=LIVE):
        real, self.now = self.now, central("2027-01-02T12:00")
        self.log().record_go_live(pd.Timestamp(day))
        self.now = real

    def decide(self, extra):
        self.calls.append(extra)
        rc, out = self.answer
        if rc == 0:
            self.log()._append("decision", pd.Timestamp("2027-01-08"), None, b"stand-in", {})
        return rc, out

    @property
    def owner(self) -> str:
        return Path(daily.OWNER_FILE).read_text(encoding="utf-8")


@pytest.fixture
def world(tmp_path, monkeypatch):
    return World(tmp_path, monkeypatch)


def test_no_go_live_is_no_alert(world):
    before = world.owner
    assert sched.main() == 0
    assert world.calls == [] and world.owner == before


def test_before_go_live_week_nothing_runs(world):
    world.go_live()
    world.now = central("2027-01-02T10:00")          # the newest completed week ends on 1 January, before go-live
    before = world.owner
    assert sched.main() == 0
    assert world.calls == [] and world.owner == before


def test_refusal_makes_one_block_at_the_top_updated_by_each_attempt(world):
    world.go_live()
    assert sched.main() == 2
    first = world.owner
    assert first.startswith("# OWNER NOTES")
    assert first.splitlines()[1] == "<!-- forward_decide 2027-W01 -->"
    assert "week: 2027-01-08" in first and "refused: stale input" in first
    assert "hard deadline: Sunday 10 January 21:30 Central" in first          # 09:00 IST Monday, winter
    assert "next attempt: Friday 08 January 11:45 Central" in first
    world.now = central("2027-01-08T11:45")
    world.answer = (2, "refused: a data refresh or another reader holds the lock")
    assert sched.main() == 2
    second = world.owner
    assert second.count("<!-- forward_decide 2027-W01 -->") == 1
    assert "holds the lock" in second and "stale input" not in second
    assert "next attempt: Saturday 09 January 10:00 Central" in second
    assert world.calls == [["--auto"], ["--auto"]]


def test_sunday_says_last_attempt(world):
    world.go_live()
    world.now = central("2027-01-10T13:00")          # already Monday in IST
    assert sched.main() == 2
    assert "this was the LAST attempt" in world.owner and sched.BY_HAND in world.owner


def test_summer_deadline_is_an_hour_later(world):
    deadline = fl.deadline_for(pd.Timestamp("2027-03-22")).astimezone(sched.CENTRAL)
    assert (deadline.strftime("%a %H:%M")) == "Sun 22:30"


def test_success_resolves_and_a_later_run_does_not_decide_again(world):
    world.go_live()
    sched.main()
    world.now = central("2027-01-08T11:45")
    world.answer = (0, "week 2027-01-08 on file")
    assert sched.main() == 0
    assert world.owner.count("- resolved") == 1
    world.now = central("2027-01-09T10:00")
    assert sched.main() == 0
    assert world.calls == [["--auto"], ["--auto"]] and world.owner.count("- resolved") == 1


def test_success_without_an_earlier_refusal_writes_nothing(world):
    world.go_live()
    world.answer = (0, "")
    before = world.owner
    assert sched.main() == 0
    assert world.owner == before


def test_success_reported_but_nothing_on_file_is_an_alert(world, monkeypatch):
    world.go_live()
    monkeypatch.setattr(sched, "_run_decide", lambda extra: (0, ""))
    assert sched.main() == 1
    assert "no decision is on file" in world.owner


def test_missed_week_is_recorded_by_the_real_command_and_alerted(world, monkeypatch):
    """Laptop off for all four attempts: the next run, a week later, records the old week through `decide --date` and says so."""
    world.go_live()

    class Sessions:
        def sessions(self, upto=None):
            return CAL

    def real(extra):
        world.calls.append(extra)
        if extra[0] == "--auto":
            return 2, "refused: stale input"
        rc = cli.main(["--root", str(world.root), "decide", *extra], provider=Sessions(), guard=None, clock=lambda: world.now)
        return rc, "MISSED: stand-in"

    monkeypatch.setattr(sched, "_run_decide", real)
    world.now = central("2027-01-15T09:45")          # the next Friday: --auto alone would never come back to 8 January
    assert sched.main() == 2
    block = world.log().week_block(pd.Timestamp("2027-01-08"))
    assert block["kind"] == "missed"
    assert world.calls == [["--date", "2027-01-08"], ["--auto"]]
    assert "Weekly decision MISSED for the week of 2027-01-08" in world.owner and sched.FINAL in world.owner
    assert "<!-- forward_decide 2027-W02 -->" in world.owner          # this week's own refusal, a second block
    world.calls.clear()
    world.now = central("2027-01-15T11:45")
    sched.main()
    assert world.calls == [["--auto"]] and world.owner.count("forward_decide 2027-W01 -->") == 1


def test_missed_that_could_not_be_recorded_says_so_and_is_tried_again(world):
    world.go_live()
    world.now = central("2027-01-11T09:00")          # Monday: the deadline passed last evening
    world.answer = (2, "refused: a data refresh holds the lock")
    assert sched.main() == 2
    assert world.calls == [["--date", "2027-01-08"]]
    assert "NOT yet recorded as MISSED" in world.owner and sched.FINAL not in world.owner


def test_missed_written_by_hand_replaces_the_refusal_block_once(world):
    world.go_live()
    sched.main()
    world.now = central("2027-01-11T09:00")
    world.log().record_missed(pd.Timestamp("2027-01-08"), pd.Timestamp("2027-01-11"), "stand-in reason")
    sched.main()
    text = world.owner
    assert sched.FINAL in text and "stand-in reason" in text and "NOT made" not in text
    sched.main()
    assert world.owner == text


def test_a_failure_of_the_wrapper_is_an_alert_and_is_resolved_later(world, monkeypatch):
    world.go_live()

    def broken(today):
        raise fl.Refused("the NSE holiday list is missing")

    monkeypatch.setattr(sched, "_calendar", broken)
    assert sched.main() == 1
    assert "holiday list is missing" in world.owner
    monkeypatch.setattr(sched, "_calendar", lambda today: CAL)
    world.answer = (0, "")
    assert sched.main() == 0
    assert "- resolved" in world.owner and world.owner.count("forward_decide 2027-W01 -->") == 1


def test_crlf_owner_file_keeps_its_other_lines(world):
    world.go_live()
    Path(daily.OWNER_FILE).write_bytes(b"# OWNER NOTES\r\nkeep me\r\n")
    sched.main()
    sched.main()
    data = Path(daily.OWNER_FILE).read_bytes()
    assert data.startswith(b"# OWNER NOTES\r\n<!-- forward_decide") and data.endswith(b"keep me\r\n")
    assert data.count(b"\n") == data.count(b"\r\n")


def test_owner_file_that_is_not_utf8_is_left_alone(world):
    world.go_live()
    Path(daily.OWNER_FILE).write_bytes(b"\xff\xfe broken")
    sched.main()
    assert Path(daily.OWNER_FILE).read_bytes() == b"\xff\xfe broken"
    assert "forward_decide 2027-W01" in (Path(rdr.LOG_DIR) / "forward_decide_FAILED.md").read_text(encoding="utf-8")


def _lock(world, monkeypatch, how="write"):
    """The owner's file open in an editor: it cannot be read, or cannot be replaced."""
    owner = Path(daily.OWNER_FILE)
    if how == "write":
        real = rdr.atomic_write_text

        def write(path, text):
            if Path(path) == owner:
                raise PermissionError("locked")
            real(path, text)

        monkeypatch.setattr(rdr, "atomic_write_text", write)
    else:
        real_read = Path.read_bytes

        def read(path):
            if path == owner:
                raise PermissionError("locked")
            return real_read(path)

        monkeypatch.setattr(Path, "read_bytes", read)


def _in_logs() -> str:
    return (Path(rdr.LOG_DIR) / "forward_decide_FAILED.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("how", ["write", "read"])
def test_a_locked_owner_file_sends_the_alert_to_logs(world, monkeypatch, how):
    world.go_live()
    before = world.owner
    with monkeypatch.context() as locked:          # not monkeypatch.undo(): that would also drop the redirects
        _lock(world, locked, how)
        assert sched.main() == 2
    assert "forward_decide 2027-W01" in _in_logs() and "stale input" in _in_logs()
    assert world.owner == before


def test_a_resolved_line_that_cannot_be_written_is_noted_in_logs_and_is_not_a_success(world, monkeypatch):
    world.go_live()
    sched.main()
    world.answer = (0, "")
    _lock(world, monkeypatch)
    assert sched.main() == 1
    assert "resolved" in _in_logs() and "- resolved" not in world.owner


def test_a_missed_alert_that_reached_only_logs_gets_to_the_owner_later(world, monkeypatch):
    world.go_live()
    world.now = central("2027-01-11T09:00")
    world.log().record_missed(pd.Timestamp("2027-01-08"), pd.Timestamp("2027-01-11"), "stand-in reason")
    with monkeypatch.context() as locked:
        _lock(world, locked)
        assert sched.main() == 1
        assert sched.FINAL in _in_logs() and sched.FINAL not in world.owner
    assert sched.main() == 0
    assert sched.FINAL in world.owner


def test_when_nothing_can_be_written_the_run_still_ends_non_zero(world, monkeypatch):
    world.go_live()

    def never(path, text):
        raise PermissionError("locked")

    monkeypatch.setattr(rdr, "atomic_write_text", never)
    assert sched.main() == 2


def test_the_daily_check_alerts_a_missed_week_and_never_decides(world):
    world.go_live()
    world.now = central("2027-01-11T09:00")
    sched.check_missed()
    assert world.calls == [] and world.log().week_block(pd.Timestamp("2027-01-08")) is None
    assert "Weekly decision MISSED for the week of 2027-01-08" in world.owner and "NOT yet recorded" in world.owner


def test_the_daily_check_is_silent_without_go_live_and_before_the_first_attempt(world, monkeypatch):
    def never(today):
        raise AssertionError("the calendar is not read while no go-live is on record")

    before = world.owner
    monkeypatch.setattr(sched, "_calendar", never)
    sched.check_missed()
    world.go_live()
    monkeypatch.setattr(sched, "_calendar", lambda today: CAL)
    for early in ("2027-01-08T09:00", "2027-01-08T10:00"):          # Friday: before the first attempt, and while it may be running
        world.now = central(early)
        sched.check_missed()
    assert world.owner == before and world.calls == []


@pytest.mark.parametrize("error", [RuntimeError("stand-in"), SystemExit(3)])
@pytest.mark.parametrize("rc", [0, 1])
def test_a_crash_in_the_check_never_changes_the_daily_result(world, monkeypatch, error, rc):
    def crash():
        raise error

    monkeypatch.setattr(sched, "check_missed", crash)
    monkeypatch.setattr(daily, "_run_daily", lambda args, day, tail: rc)
    assert daily.main(["--date", "2027-01-08"]) == rc


@pytest.mark.parametrize("now,says", [("2027-01-08T11:00", "next attempt: Friday 08 January 11:45"),
                                      ("2027-01-09T09:00", "next attempt: Saturday 09 January 10:00"),
                                      ("2027-01-10T10:30", "next attempt: Sunday 10 January 13:00"),
                                      ("2027-01-10T14:00", "this was the LAST attempt")])
def test_a_week_not_decided_is_warned_before_the_deadline(world, now, says):
    """run_job refused every start, say: no attempt has written anything."""
    world.go_live()
    world.now = central(now)
    sched.check_missed()
    text = world.owner
    assert "not decided yet" in text and says in text and "hard deadline: Sunday 10 January 21:30 Central" in text
    assert world.calls == [] and text.count("forward_decide 2027-W01 -->") == 1


def test_the_check_keeps_the_reason_an_attempt_wrote(world):
    world.go_live()
    sched.main()          # Friday 09:45: refused, stale input
    world.now = central("2027-01-09T09:00")
    sched.check_missed()
    sched.check_missed()
    assert "not decided yet" in world.owner and "stale input" in world.owner
    world.now = central("2027-01-11T09:00")          # past the deadline
    sched.check_missed()
    assert "NOT yet recorded as MISSED" in world.owner and "stale input" in world.owner
    assert world.owner.count("forward_decide 2027-W01 -->") == 1


def test_the_check_resolves_a_week_decided_by_hand(world):
    world.go_live()
    sched.main()
    world.log()._append("decision", pd.Timestamp("2027-01-08"), None, b"stand-in", {})
    world.now = central("2027-01-11T09:00")
    sched.check_missed()
    sched.check_missed()
    assert world.owner.count("- resolved") == 1 and "Weekly decision MISSED" not in world.owner


@pytest.mark.parametrize("now,says", [("2027-01-09T12:00", "next attempt: Sunday 10 January 13:00"),
                                      ("2027-01-10T15:00", "this was the LAST attempt"),
                                      ("2027-01-10T18:00", "this was the LAST attempt")])
def test_check_only_warns_at_its_three_times_and_never_decides(world, now, says):
    world.go_live()
    world.now = central(now)
    assert sched.main(["--check-only"]) == 0
    assert "not decided yet" in world.owner and says in world.owner and world.calls == []
    assert world.log().week_block(pd.Timestamp("2027-01-08")) is None


def test_check_only_is_silent_without_go_live(world):
    before = world.owner
    assert sched.main(["--check-only"]) == 0 and world.owner == before


def test_check_only_takes_no_lock_and_a_held_one_changes_nothing(world):
    world.go_live()
    held = daily.RefreshLock("daily")
    assert held.acquire(3600)
    try:
        world.now = central("2027-01-09T12:00")
        assert sched.main(["--check-only"]) == 0
    finally:
        held.release()
    assert "not decided yet" in world.owner


def test_a_crash_of_check_only_is_an_alert(world, monkeypatch):
    world.go_live()

    def broken(today):
        raise fl.Refused("the NSE holiday list is missing")

    monkeypatch.setattr(sched, "_calendar", broken)
    assert sched.main(["--check-only"]) == 1
    assert "could NOT be checked" in world.owner and "holiday list is missing" in world.owner


def test_the_alert_names_the_job_that_blocks_and_no_dead_or_finished_one(world):
    world.go_live()
    for name, state, pid in (("data_refresh", "running", os.getpid()), ("old_job", "succeeded", os.getpid()), ("lost_job", "running", None)):
        (world.jobs / f"{name}.json").write_text(json.dumps({"name": name, "state": state, "wrapper_pid": pid, "started_at": "stand-in"}),
                                                 encoding="utf-8")
    (world.jobs / "broken.json").write_text("{", encoding="utf-8")
    before = sorted((p.name, p.read_bytes()) for p in world.jobs.iterdir())
    world.now = central("2027-01-09T12:00")
    assert sched.main(["--check-only"]) == 0
    assert "job data_refresh is running (since stand-in)" in world.owner
    assert "old_job" not in world.owner and "lost_job" not in world.owner
    assert sorted((p.name, p.read_bytes()) for p in world.jobs.iterdir()) == before          # read only


def test_the_daily_run_calls_the_check(world, monkeypatch):
    seen = []
    monkeypatch.setattr(sched, "check_missed", lambda: seen.append(True))
    monkeypatch.setattr(daily, "_run_daily", lambda args, day, tail: 0)
    assert daily.main(["--date", "2027-01-08"]) == 0 and seen == [True]


def test_the_script_registers_the_same_four_attempts_and_the_check():
    script = (Path(__file__).resolve().parents[1] / "scripts" / "register_weekly_decide_tasks.ps1").read_text(encoding="utf-8")
    decide, check = script.split("$checks = @(")
    for day, (weekday, at) in zip(("Friday", "Friday", "Saturday", "Sunday"), sched.ATTEMPTS):
        assert ("Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()[weekday]) == day
        assert f"Day = '{day}'" in decide and f"T{at:%H:%M}:00'" in decide
    for day, start in (("Saturday", "2027-01-02T12:00:00"), ("Sunday", "2027-01-03T15:00:00"), ("Sunday", "2027-01-03T18:00:00")):
        assert f"Day = '{day}'" in check and f"Start = '{start}'" in check
    assert "'scripts\\run_job.py start forward_decide_scheduled'" in script
    # the check is started by python itself: a job that blocks run_job cannot block it
    assert "'-m scripts.forward_decide_scheduled --check-only'" in script and "-Minutes 10" in script
    assert "Unregister-ScheduledTask" not in script
    # the daily tasks are touched only behind the switch, which is off unless given
    before, behind = script.split("if ($FixDailyOffset) {")
    assert "param([switch]$FixDailyOffset)" in before and "Set-ScheduledTask" not in before
    assert "'LYNX daily refresh', 'LYNX daily refresh retry'" in behind and "Set-ScheduledTask -TaskName $daily -Trigger" in behind


@pytest.mark.parametrize("chain", [None, b""])
@pytest.mark.parametrize("argv", [[], ["--check-only"]])
def test_a_chain_lost_after_go_live_is_an_alert_and_is_not_repaired(world, chain, argv):
    world.head.write_text("abc123\n", encoding="utf-8")
    if chain is not None:
        world.root.mkdir(parents=True)
        (world.root / "chain.jsonl").write_bytes(chain)
    assert sched.main(argv) == 1
    assert "has no go-live" in world.owner and world.calls == []
    path = world.root / "chain.jsonl"
    assert (not path.exists()) if chain is None else path.read_bytes() == chain


@pytest.mark.parametrize("head", [None, ""])
def test_no_head_and_no_chain_stays_silent(world, head):
    if head is not None:
        world.head.write_text(head, encoding="utf-8")
    before = world.owner
    assert sched.main() == 0 and sched.main(["--check-only"]) == 0 and world.owner == before


def test_check_only_fails_and_says_why_when_the_alert_reaches_only_logs(world):
    world.go_live()
    Path(daily.OWNER_FILE).write_bytes("# OWNER NOTES\n".encode("utf-16"))
    before = Path(daily.OWNER_FILE).read_bytes()
    world.now = central("2027-01-09T12:00")
    assert sched.main(["--check-only"]) == 1
    assert Path(daily.OWNER_FILE).read_bytes() == before and "not decided yet" in _in_logs()
    log = next(Path(rdr.LOG_DIR).glob("forward_decide_check_*.log")).read_text(encoding="utf-8")
    assert "did NOT reach the owner's file" in log and "not valid UTF-8" in log


def test_every_missed_week_without_an_alert_is_reported_not_only_the_newest(world):
    world.go_live()
    world.now = central("2027-01-18T09:00")
    for week, after in (("2027-01-08", "2027-01-11"), ("2027-01-15", "2027-01-18")):
        world.log().record_missed(pd.Timestamp(week), pd.Timestamp(after), "stand-in reason")
    sched.check_missed()
    text = world.owner
    assert "MISSED for the week of 2027-01-08" in text and "MISSED for the week of 2027-01-15" in text
    assert text.index("forward_decide 2027-W02 -->") < text.index("forward_decide 2027-W01 -->")          # newest on top
    world.now = central("2027-01-18T12:00")          # later, so a rewrite would show in the block's time
    sched.check_missed()
    assert world.owner == text


def test_write_head_works_with_only_the_go_live_block_and_the_head_is_then_the_witness(world):
    world.go_live()
    assert cli.main(["--root", str(world.root), "write-head", "--head", str(world.head)]) == 0
    assert world.head.read_text(encoding="utf-8").strip() == world.log().blocks()[0]["block_hash"]
    (world.root / "chain.jsonl").write_bytes(b"")
    assert sched.main() == 1 and "has no go-live" in world.owner


def test_an_uncommitted_head_file_does_not_make_the_code_guard_refuse(tmp_path):
    """decide runs the guard: the head file written after go-live, new or changed, must not count as changed code."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    repo = tmp_path / "repo"
    head = repo / config.FORWARD_LOG_HEAD_FILE.relative_to(config.PROJECT_ROOT)

    def git(*args):
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                       check=True, capture_output=True, env=env)

    for path in ("vanta/a.py", "scripts/b.py", "config.py"):
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text("x = 1", encoding="utf-8")
    git("init", "-q")
    git("add", "vanta", "scripts", "config.py")
    git("commit", "-q", "-m", "code")
    guard = fl.CodeGuard(repo)
    head.parent.mkdir(parents=True)
    head.write_text("abc", encoding="utf-8")          # new, not yet committed
    guard.check()
    git("add", "docs")
    git("commit", "-q", "-m", "head")
    head.write_text("def", encoding="utf-8")          # changed, not yet committed
    guard.check()
    (repo / "scripts" / "b.py").write_text("x = 2", encoding="utf-8")
    with pytest.raises(fl.Refused):          # the guard is live here: a code change is still refused
        guard.check()


@pytest.mark.parametrize("argv", [[], ["--check-only"]])
def test_a_chain_cut_back_behind_the_head_is_alerted_and_not_written_to(world, argv):
    world.go_live()
    path = world.root / "chain.jsonl"
    short = path.read_bytes()
    world.log()._append("decision", pd.Timestamp("2027-01-08"), None, b"stand-in", {})
    world.head.write_text(world.log().blocks()[-1]["block_hash"] + "\n", encoding="utf-8")
    path.write_bytes(short)                                      # an older copy put back
    world.now = central("2027-01-15T09:45")                      # the decided week is past its deadline on this copy
    assert sched.main(argv) == 1
    assert world.calls == [] and path.read_bytes() == short
    assert "shorter than the head file says" in world.owner and "Weekly decision MISSED" not in world.owner
    assert sched.check_missed() is True and path.read_bytes() == short


def test_a_head_older_than_the_end_of_the_chain_passes(world):
    world.go_live()
    world.head.write_text(world.log().blocks()[-1]["block_hash"] + "\n", encoding="utf-8")
    world.log()._append("decision", pd.Timestamp("2027-01-08"), None, b"stand-in", {})
    world.now = central("2027-01-11T09:00")
    assert sched.main() == 0 and sched.main(["--check-only"]) == 0
    assert "CANNOT run" not in world.owner
