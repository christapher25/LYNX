"""TESTER edge cases for R24-1 (the forward log). Synthetic data and tmp dirs only; no real data, no real model fit. DEV-A's fixtures are reused.
Tests marked KNOWN_GAP pin TODAY's behaviour that is reported to LEAD as a finding; they are meant to be updated if the behaviour changes."""
import importlib.util
import json
import os
import subprocess
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from vanta import forward_log as fl

ROOT = Path(__file__).resolve().parents[1]


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tests" / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


A = _load("r24_core_t", "test_R24-1_forward_log.py")
C = _load("r24_cli_t", "test_R24-1_cli.py")
T, NEXT = A.T, A.NEXT


def _lines(log):
    return (log.root / "chain.jsonl").read_text(encoding="utf-8").splitlines()


def _write_lines(log, lines):
    (log.root / "chain.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _three_weeks(log):
    for w, n in (("2027-01-08", "2027-01-11"), ("2027-01-15", "2027-01-18"), ("2027-01-22", "2027-01-25")):
        A.add_week(log, w, n)


# ---------------------------------------------------------------------------------------------------------------- chain tampering
def test_two_blocks_swapped_are_detected(tmp_path):
    log = A.mklog(tmp_path)
    _three_weeks(log)
    a, b, c = _lines(log)
    _write_lines(log, [a, c, b])
    assert log.verify_chain()


def test_a_whole_tail_rewritten_consistently_passes_alone_but_the_committed_head_catches_it(tmp_path):
    """Blocks 1 and 2 are rewritten with a different meta and every hash and link recomputed: the chain is self-consistent. Only the head
    file (the owner's committed latest hash) shows it."""
    log = A.mklog(tmp_path)
    _three_weeks(log)
    head = tmp_path / "head.txt"
    log.write_head(head)                                                  # names the real block 2
    lines = _lines(log)
    prev = json.loads(lines[0])["block_hash"]
    out = [lines[0]]
    for ln in lines[1:]:
        b = json.loads(ln)
        b["meta"] = {**b["meta"], "complete": False}
        b["prev_hash"] = prev
        b["block_hash"] = fl._block_hash(b)
        prev = b["block_hash"]
        out.append(json.dumps(b, sort_keys=True))
    _write_lines(log, out)
    assert log.verify_chain() == []                                       # self-consistent: by design only the head can tell
    assert any("head" in p for p in log.verify_chain(head_file=head))


def test_the_last_block_truncated_is_caught_by_its_orphan_file_and_by_the_head(tmp_path):
    log = A.mklog(tmp_path)
    _three_weeks(log)
    head = tmp_path / "head.txt"
    log.write_head(head)
    _write_lines(log, _lines(log)[:2])
    assert any("not in the chain" in p for p in log.verify_chain())
    last = sorted((log.root / "files").iterdir())[-1]
    last.unlink()                                                         # the file removed too: nothing orphaned any more
    assert log.verify_chain() == []
    assert any("head" in p for p in log.verify_chain(head_file=head))


def test_the_chain_file_emptied_is_not_a_valid_log_with_a_head(tmp_path):
    log = A.mklog(tmp_path)
    _three_weeks(log)
    head = tmp_path / "head.txt"
    log.write_head(head)
    (log.root / "chain.jsonl").write_text("", encoding="utf-8")
    assert log.verify_chain()                                             # every data file is now unlisted
    assert any("head" in p for p in log.verify_chain(head_file=head))


def test_a_garbage_line_stops_verification_with_a_problem_not_a_crash(tmp_path):
    log = A.mklog(tmp_path)
    _three_weeks(log)
    _write_lines(log, _lines(log)[:1] + ["{not json"] + _lines(log)[1:])
    assert any("not readable" in p for p in log.verify_chain())
    with pytest.raises(fl.Refused):
        log.blocks()


def test_a_block_whose_week_or_time_is_edited_without_rehashing_is_detected(tmp_path):
    for field, value in (("week", "2027-02-05"), ("time_ist", "2027-01-11T08:00:00+05:30"), ("commit", "deadbeef")):
        log = A.mklog(tmp_path / field)
        _three_weeks(log)
        lines = _lines(log)
        b = json.loads(lines[1])
        b[field] = value
        lines[1] = json.dumps(b, sort_keys=True)
        _write_lines(log, lines)
        assert any("block hash" in p for p in log.verify_chain()), field


# ---------------------------------------------------------------------------------------------------------------- a half-written block
def _orphan(log, week="2027-01-08"):
    """What a crash between the data file and the chain line leaves behind (the file for the next block, no chain line)."""
    seq = len(log.blocks())
    return log._write_file(f"{seq:05d}_decision_{week}.parquet", A.week_frame(week).to_parquet(index=False))


# ---------------------------------------------------------------------------------------------------------------- the deadline
@pytest.mark.parametrize("stamp,ok", [
    ("2027-01-11T09:00:00+05:30", True),
    ("2027-01-11T09:00:00.000001+05:30", False),
    ("2027-01-11T03:30:00+00:00", True),                                  # UTC clock
    ("2027-01-11T03:30:01+00:00", False),
    ("2027-01-10T22:30:00-05:00", True),                                  # US Eastern clock
    ("2027-01-10T22:30:01-05:00", False),
    ("2027-01-11T11:00:00+07:30", True),                                  # +07:30 clock: 03:30 UTC = 09:00 IST
])
def test_the_deadline_at_the_edges_in_other_zones(tmp_path, stamp, ok):
    moment = datetime.fromisoformat(stamp)
    log = A.mklog(tmp_path, lambda: moment)
    if ok:
        A.add_week(log, "2027-01-08", "2027-01-11")
        assert [b["kind"] for b in log.blocks()] == ["decision"]
    else:
        with pytest.raises(fl.LateRefused):
            A.add_week(log, "2027-01-08", "2027-01-11")
        assert [b["kind"] for b in log.blocks()] == ["missed"]


def test_the_recorded_time_is_ist_whatever_the_clock_zone(tmp_path):
    log = A.mklog(tmp_path, lambda: datetime.fromisoformat("2027-01-10T20:00:00-05:00"))
    A.add_week(log, "2027-01-08", "2027-01-11")
    assert log.blocks()[0]["time_ist"] == "2027-01-11T06:30:00+05:30"


def test_a_missed_week_cannot_be_filled_by_any_door(tmp_path):
    w = A.make_world(tmp_path)
    w["clock"].set("2027-01-11 09:00:01")
    with pytest.raises(fl.LateRefused):
        A.run_decide(w)
    w["clock"].set("2027-01-09 12:00:00")                                  # the clock put back
    with pytest.raises(fl.WeekClosed):
        A.run_decide(w)
    with pytest.raises(fl.WeekClosed):
        A.add_week(w["log"], str(T.date()), str(NEXT.date()))
    with pytest.raises(fl.Refused):
        w["log"].append_outcome(T, 20, A.outcome_frame(str(T.date()), 20).assign(matured_at=pd.Timestamp("2027-01-05")))
    assert [b["kind"] for b in A.after_go_live(w["log"])] == ["missed"]


# ---------------------------------------------------------------------------------------------------------------- outcomes and corrections
def _decided_log(tmp_path, weeks=("2027-01-08",)):
    log = A.mklog(tmp_path, A.Clock("2027-01-09 12:00:00"))
    for w in weeks:
        A.add_week(log, w, str((pd.Timestamp(w) + pd.Timedelta(days=3)).date()))
    return log


def test_an_outcome_is_refused_the_day_before_it_matures_and_accepted_on_the_day(tmp_path):
    log = _decided_log(tmp_path)
    frame = A.outcome_frame("2027-01-08", 20).assign(matured_at=pd.Timestamp("2027-03-01"))
    log.clock.set("2027-02-28 23:59:59")
    with pytest.raises(fl.NotMatured):
        log.append_outcome(T, 20, frame)
    log.clock.set("2027-03-01 00:00:00")
    log.append_outcome(T, 20, frame)
    assert [b["kind"] for b in log.blocks()] == ["decision", "outcome"]


def test_one_row_that_has_not_matured_holds_back_the_whole_outcome(tmp_path):
    log = _decided_log(tmp_path)
    frame = A.outcome_frame("2027-01-08", 20)
    frame.loc[0, "matured_at"] = pd.Timestamp("2027-09-01")
    log.clock.set("2027-03-01 12:00:00")
    with pytest.raises(fl.NotMatured):
        log.append_outcome(T, 20, frame)


@pytest.mark.parametrize("bad", ["empty", "other_week", "other_horizon", "no_matured_at", "nat"])
def test_a_malformed_outcome_frame_is_refused_and_writes_nothing(tmp_path, bad):
    log = _decided_log(tmp_path)
    log.clock.set("2027-03-01 12:00:00")
    f = A.outcome_frame("2027-01-08", 20).assign(matured_at=pd.Timestamp("2027-02-01"))
    f = {"empty": f.iloc[:0], "other_week": f.assign(decision_date=pd.Timestamp("2027-01-15")), "other_horizon": f.assign(horizon=60),
         "no_matured_at": f.drop(columns=["matured_at"]), "nat": f.assign(matured_at=pd.NaT)}[bad]
    with pytest.raises(fl.Refused):
        log.append_outcome(T, 20, f)
    assert [b["kind"] for b in log.blocks()] == ["decision"] and len(list((log.root / "files").iterdir())) == 1


def test_an_outcome_for_a_week_with_no_decision_is_refused(tmp_path):
    log = _decided_log(tmp_path)
    log.clock.set("2027-03-01 12:00:00")
    with pytest.raises(fl.Refused, match="no decision"):
        log.append_outcome(pd.Timestamp("2027-01-15"), 20, A.outcome_frame("2027-01-15", 20).assign(matured_at=pd.Timestamp("2027-02-01")))


def test_an_outcome_cannot_be_rewritten_with_other_values_or_on_another_day(tmp_path):
    log = _decided_log(tmp_path)
    log.clock.set("2027-03-01 12:00:00")
    f = A.outcome_frame("2027-01-08", 20).assign(matured_at=pd.Timestamp("2027-02-01"))
    log.append_outcome(T, 20, f)
    for later in ("2027-03-01 12:00:01", "2028-01-01 12:00:00"):
        log.clock.set(later)
        with pytest.raises(fl.Refused, match="never rewritten"):
            log.append_outcome(T, 20, f.assign(y_net=-0.9))
    assert float(log.read_outcome(T, 20)["y_net"].iloc[0]) == 0.01


def test_a_correction_needs_an_outcome_and_the_outcome_stays_as_it_was(tmp_path):
    log = _decided_log(tmp_path)
    f = A.outcome_frame("2027-01-08", 20).assign(matured_at=pd.Timestamp("2027-02-01"))
    with pytest.raises(fl.Refused, match="nothing to correct"):
        log.append_correction(T, 20, f, "x")
    log.clock.set("2027-03-01 12:00:00")
    log.append_outcome(T, 20, f)
    log.append_correction(T, 20, f.assign(y_net=0.5), "later data")
    assert float(log.read_outcome(T, 20)["y_net"].iloc[0]) == 0.01 and log.verify_chain() == []


class _Prov:
    """outcomes(w, h) returns whatever `value` currently says."""
    def __init__(self, value):
        self.value = value

    def outcomes(self, w, h):
        return A.outcome_frame(str(pd.Timestamp(w).date()), h, self.value).assign(matured_at=pd.Timestamp("2027-02-01"))


def test_a_repeated_identical_correction_is_listed_once(tmp_path):
    log = _decided_log(tmp_path)
    log.clock.set("2027-03-01 12:00:00")
    fl.mature(log, _Prov(0.01))
    for _ in range(3):
        fl.recheck(log, _Prov(0.5))
    assert [b["kind"] for b in log.blocks()].count("correction") == 2          # one per horizon, not one per recheck


# ---------------------------------------------------------------------------------------------------------------- interim and judge
def test_interim_never_opens_an_outcome_file_even_if_it_is_garbage_or_gone(tmp_path):
    log = A.mklog(tmp_path)
    A._populate(log, 3)
    log.clock.set("2027-02-01 12:00:00")
    before = fl.interim(log)
    files = sorted((log.root / "files").glob("*outcome*"))
    files[0].write_bytes(b"not a parquet file at all")
    files[1].unlink()
    assert fl.interim(log) == before


def test_interim_is_identical_for_two_logs_that_differ_only_in_outcome_values(tmp_path):
    texts = []
    for i, value in enumerate((0.01, -5.0)):
        log = A.mklog(tmp_path / str(i))
        weeks = []
        for k in range(3):
            w = pd.Timestamp("2027-01-08") + pd.Timedelta(days=7 * k)
            log.clock.set(f"{(w + pd.Timedelta(days=3)).date()} 08:00:00")
            A.add_week(log, str(w.date()), str((w + pd.Timedelta(days=3)).date()))
            weeks.append(w)
        log.clock.set("2029-01-01 12:00:00")
        for w in weeks:
            for h in fl.HORIZONS:
                log.append_outcome(w, h, A.outcome_frame(str(w.date()), h, value).assign(matured_at=pd.Timestamp("2027-06-01")))
        texts.append(fl.interim(log))
    assert texts[0] == texts[1]


def test_judge_counts_per_horizon_from_the_outcomes_on_file(tmp_path):
    """52 counted weeks; every week has an h20 outcome, but the last one has no h60 outcome yet."""
    log = A.mklog(tmp_path)
    weeks = A._populate(log, 52, matured=False)
    log.clock.set("2029-01-01 12:00:00")
    for k, w in enumerate(weeks):
        for h in fl.HORIZONS:
            if h == 60 and k == 51:
                continue
            log.append_outcome(w, h, A.outcome_frame(str(w.date()), h).assign(matured_at=pd.Timestamp("2027-06-01")))
    with pytest.raises(fl.Refused, match="later task"):
        fl.judge(log, 20)
    with pytest.raises(fl.Refused, match="51 of 52"):
        fl.judge(log, 60)


def test_a_missed_week_among_52_is_never_a_counted_week(tmp_path):
    log = A.mklog(tmp_path)
    A._populate(log, 51, matured=False)
    log.clock.set("2028-01-03 10:00:00")
    log.record_missed(pd.Timestamp("2027-12-31"), pd.Timestamp("2028-01-03"), "stale")
    assert len(log.counted_weeks()) == 51


def test_a_calibration_outcome_batch_changed_alone_is_detected(tmp_path):
    w = A.make_world(tmp_path)
    cal = w["cal"]
    (batch,) = cal._batches()
    path = cal.root / batch["file"]
    pd.read_parquet(path).assign(y_net=9.0).to_parquet(path)
    assert cal.verify()


def test_the_regime_and_the_models_are_part_of_the_chain_not_only_the_week(tmp_path):
    w = A.make_world(tmp_path)
    A.run_decide(w)
    (b,) = A.after_go_live(w["log"])
    assert b["model_hash"] == w["store"].model_hash(2027) and b["calibration_hash"] == w["cal"].hash()
    assert b["model_hash"] != b["calibration_hash"] and len(b["model_hash"]) == 64


# ---------------------------------------------------------------------------------------------------------------- CodeGuard on a real temp repo
def _git(repo, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}                 # the pre-commit hook sets GIT_DIR: never inherit it
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, env=env, check=True)


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    for rel in ("vanta/m.py", "scripts/s.py", "scripts/jobs.json", "config.py", "docs/n.txt"):
        (r / rel).parent.mkdir(parents=True, exist_ok=True)
        (r / rel).write_text("x = 1\n", encoding="utf-8")
    _git(r, "init", "-q")
    _git(r, "config", "user.email", "t@example.com")
    _git(r, "config", "user.name", "t")
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "init")
    return r


@pytest.mark.parametrize("how", ["delete", "rename", "staged_edit", "json_edit"])
def test_the_guard_sees_a_deleted_renamed_or_staged_tracked_file(repo, how):
    if how == "delete":
        (repo / "scripts/s.py").unlink()
    elif how == "rename":
        _git(repo, "mv", "vanta/m.py", "vanta/n.py")
    elif how == "staged_edit":
        (repo / "config.py").write_text("x = 2\n", encoding="utf-8")
        _git(repo, "add", "config.py")
    else:
        (repo / "scripts/jobs.json").write_text("{}", encoding="utf-8")
    with pytest.raises(fl.Refused, match="tracked code changed"):
        fl.CodeGuard(repo).check()


def test_an_untracked_new_module_and_a_docs_edit_are_allowed(repo):
    (repo / "vanta/new_module.py").write_text("y = 2\n", encoding="utf-8")
    (repo / "docs/n.txt").write_text("changed\n", encoding="utf-8")
    assert fl.CodeGuard(repo).check() == _git(repo, "rev-parse", "HEAD").stdout.strip()


def test_the_guard_ignores_a_hooks_git_dir_pointing_elsewhere(repo, tmp_path, monkeypatch):
    other = tmp_path / "other"
    other.mkdir()
    _git(other, "init", "-q")
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(other))
    (repo / "vanta/m.py").write_text("x = 3\n", encoding="utf-8")
    with pytest.raises(fl.Refused, match="tracked code changed"):
        fl.CodeGuard(repo).check()


def test_a_directory_that_is_not_a_repository_is_an_unknown_commit(tmp_path):
    with pytest.raises(fl.Refused, match="unknown"):
        fl.CodeGuard(tmp_path).check()


def test_every_writing_path_of_the_log_proves_the_code_and_writes_nothing_when_it_is_dirty(tmp_path, repo):
    (repo / "vanta/m.py").write_text("x = 3\n", encoding="utf-8")
    guard = fl.CodeGuard(repo)
    log = fl.ForwardLog(tmp_path / "log", clock=A.Clock(), guard=guard)
    with pytest.raises(fl.Refused):
        A.add_week(log, "2027-01-08", "2027-01-11")
    with pytest.raises(fl.Refused):
        log._append("missed", T, None, None, {})
    assert not (tmp_path / "log" / "chain.jsonl").exists() and not (tmp_path / "log" / "files").exists()


# ================================================================================================================ round 2 and 3 (re-review)
def _tree(root):
    return {p: p.read_bytes() for p in Path(root).rglob("*") if p.is_file()} if Path(root).exists() else {}


WEEK2 = pd.Timestamp("2027-01-15")


def _decide(w, date, **kw):
    return fl.decide(pd.Timestamp(date), log=w["log"], provider=kw.pop("provider", None) or A.FakeProvider(last_price=date),
                     models=w["store"], calibration=w["cal"])


# ---- which week: decide refuses, writing nothing
@pytest.mark.parametrize("date,match", [("2027-01-06", "last session of its week"), ("2027-01-07", "last session of its week"),
                                        ("2027-01-09", "not a session"), ("2027-01-01", "before the go-live"),
                                        ("2026-12-25", "before the go-live")])
def test_decide_for_a_wrong_date_refuses_and_writes_nothing_even_long_after_its_deadline(tmp_path, date, match):
    w = A.make_world(tmp_path)
    w["clock"].set("2027-03-01 12:00:00")
    before = _tree(tmp_path / "log")
    with pytest.raises(fl.Refused, match=match):
        _decide(w, date)
    assert _tree(tmp_path / "log") == before and not [b for b in w["log"].blocks() if b["kind"] in ("decision", "missed")]


def test_decide_refuses_without_a_recorded_go_live(tmp_path):
    w = A.make_world(tmp_path)
    log = fl.ForwardLog(tmp_path / "other_log", clock=w["clock"], commit="c0ffee")
    with pytest.raises(fl.Refused, match="no go-live"):
        fl.decide(T, log=log, provider=A.FakeProvider(), models=w["store"], calibration=w["cal"])
    assert not (tmp_path / "other_log").exists()


def test_a_calendar_that_ends_at_T_refuses_even_after_the_deadline_and_writes_no_missed_block(tmp_path):
    w = A.make_world(tmp_path)
    w["clock"].set("2027-01-12 08:00:00")
    short = A.FakeProvider(calendar=pd.bdate_range("2026-12-01", T))
    before = _tree(tmp_path / "log")
    with pytest.raises(fl.Refused, match="no next session"):
        fl.decide(T, log=w["log"], provider=short, models=w["store"], calibration=w["cal"])
    assert _tree(tmp_path / "log") == before


def test_the_weekly_picker_on_a_holiday_shortened_week_and_on_the_edges():
    cal = pd.bdate_range("2027-01-04", "2027-01-22").drop([pd.Timestamp("2027-01-08")])     # Friday 01-08 is a holiday
    assert fl.is_week_last_session(cal, pd.Timestamp("2027-01-07")) and not fl.is_week_last_session(cal, pd.Timestamp("2027-01-06"))
    assert fl.last_completed_week_session(cal, pd.Timestamp("2027-01-12")) == pd.Timestamp("2027-01-07")
    assert fl.last_completed_week_session(cal, pd.Timestamp("2027-01-15")) == pd.Timestamp("2027-01-15")
    with pytest.raises(fl.Refused):
        fl.last_completed_week_session(cal, pd.Timestamp("2027-01-05"))                    # no completed week yet
    with pytest.raises(fl.Refused):
        fl.is_week_last_session(cal, pd.Timestamp("2027-01-22"))                             # the calendar's last session: next unknown


def test_the_files_only_calendar_never_holds_the_next_session_in_time_which_is_why_the_holiday_list_exists(tmp_path):
    """Round 3 HIGH, fixed in round 4 by the committed holiday list (see the tests below). M4Provider.sessions() without `upto` is data.trading_calendar.trading_sessions(): the days for which a bhavcopy FILE exists.
    At decide time (after Friday's 19:00 run, before Monday 09:00 IST) the newest file is Friday's, so `next_session_of` refuses; after
    Monday's file arrives (Monday evening) the deadline has passed and decide writes MISSED. With this calendar EVERY week is refused or
    MISSED; the tests' FakeProvider calendar runs to 2028 and hides it. Needs a forward session list (a committed holiday list)."""
    from data.trading_calendar import trading_sessions
    d = tmp_path / "bhav"
    d.mkdir()
    for day in pd.bdate_range("2026-12-01", T):
        pd.DataFrame({"x": [1]}).to_parquet(d / f"{day.date()}.parquet")
    real = pd.DatetimeIndex(pd.to_datetime(trading_sessions([d])))
    assert real.max() == T
    with pytest.raises(fl.Refused, match="no next session"):
        fl.next_session_of(real, T)
    assert fl.last_completed_week_session(real, T) != T                                      # --auto cannot pick Friday either
    w = A.make_world(tmp_path / "w")
    w["clock"].set("2027-01-10 12:00:00")                                                    # Sunday: well inside the deadline
    with pytest.raises(fl.Refused, match="no next session"):
        fl.decide(T, log=w["log"], provider=A.FakeProvider(calendar=real), models=w["store"], calibration=w["cal"])
    withmon = real.append(pd.DatetimeIndex([NEXT]))                                          # Monday's file lands in the evening
    w["clock"].set("2027-01-11 19:30:00")
    with pytest.raises(fl.LateRefused):
        fl.decide(T, log=w["log"], provider=A.FakeProvider(calendar=withmon), models=w["store"], calibration=w["cal"])


# ---- go-live
def test_go_live_is_set_once_never_backdated_and_must_be_a_session_inside_the_calendar(tmp_path):
    log = fl.ForwardLog(tmp_path / "log", clock=A.Clock("2027-01-04 08:00:00"), commit="c0ffee")
    cal = pd.bdate_range("2026-12-01", "2028-02-29")
    with pytest.raises(fl.Refused, match="backdated"):
        log.record_go_live(pd.Timestamp("2027-01-03"), calendar=cal)
    with pytest.raises(fl.Refused, match="not a session"):
        log.record_go_live(pd.Timestamp("2027-01-09"), calendar=cal)                         # a Saturday
    assert not (tmp_path / "log" / "chain.jsonl").exists()
    log.record_go_live(pd.Timestamp("2027-01-04"), calendar=cal)                             # today: allowed
    with pytest.raises(fl.Refused, match="set once"):
        log.record_go_live(pd.Timestamp("2027-01-11"), calendar=cal)
    assert log.go_live() == pd.Timestamp("2027-01-04") and log.verify_chain() == []


def test_go_live_more_than_60_days_ahead_is_refused_and_exactly_60_is_allowed(tmp_path):
    log = fl.ForwardLog(tmp_path / "log", clock=A.Clock("2027-01-04 08:00:00"), commit="c0ffee")
    cal = pd.bdate_range("2026-12-01", "2028-02-29")
    for far in ("2072-01-04", "2027-03-06"):                                              # 61 days ahead (a Saturday too)
        with pytest.raises(fl.Refused, match="60 days"):
            log.record_go_live(pd.Timestamp(far), calendar=cal)
    assert not (tmp_path / "log" / "chain.jsonl").exists()
    log.record_go_live(pd.Timestamp("2027-03-05"), calendar=cal)                           # 60 days ahead, a Friday


def test_go_live_is_the_first_golive_block_and_interim_prints_it(tmp_path):
    w = A.make_world(tmp_path)
    assert "go-live: 2027-01-04" in fl.interim(w["log"]).lower()
    assert [b["kind"] for b in w["log"].blocks()] == ["golive"]


# ---- the pending area after a crash
def test_a_crash_before_the_chain_line_leaves_a_pending_file_that_the_retry_sets_aside(tmp_path):
    log = A.mklog(tmp_path, A.Clock("2027-01-09 12:00:00"))
    _orphan(log)                                                                              # now in pending/
    assert (log.root / "pending").is_dir() and not (log.root / "files").exists()
    problems, warnings = log.verify_chain_report()
    assert problems == [] and any("no chain line" in x for x in warnings)
    A.add_week(log, "2027-01-08", "2027-01-11")                                              # the retry now works
    assert [b["kind"] for b in log.blocks()] == ["decision"]
    problems, warnings = log.verify_chain_report()
    assert problems == [] and any("abandoned" in x for x in warnings)
    kept = list((log.root / "abandoned").rglob("*.parquet"))
    assert len(kept) == 1 and kept[0].read_bytes() == A.week_frame("2027-01-08").to_parquet(index=False)     # kept, never deleted


def test_a_crash_after_the_chain_line_is_completed_by_the_next_write(tmp_path):
    log = A.mklog(tmp_path, A.Clock("2027-01-09 12:00:00"))
    A.add_week(log, "2027-01-08", "2027-01-11")
    name = next((log.root / "files").iterdir()).name
    (log.root / "pending").mkdir(exist_ok=True)
    os.replace(log.root / "files" / name, log.root / "pending" / name)                       # promote never ran
    problems, warnings = log.verify_chain_report()
    assert problems == [] and any("not yet moved" in x for x in warnings)
    A.add_week(log, "2027-01-15", "2027-01-18")
    assert (log.root / "files" / name).exists() and not (log.root / "pending" / name).exists()
    assert log.verify_chain_report() == ([], [])


def test_a_pending_file_listed_in_the_chain_with_the_wrong_bytes_is_a_problem_and_blocks_the_next_write(tmp_path):
    log = A.mklog(tmp_path, A.Clock("2027-01-09 12:00:00"))
    A.add_week(log, "2027-01-08", "2027-01-11")
    name = next((log.root / "files").iterdir()).name
    (log.root / "pending").mkdir(exist_ok=True)
    os.replace(log.root / "files" / name, log.root / "pending" / name)
    (log.root / "pending" / name).write_bytes(b"tampered")
    assert log.verify_chain()
    with pytest.raises(fl.Refused, match="fails its hash"):
        A.add_week(log, "2027-01-15", "2027-01-18")


def test_a_decision_still_pending_is_settled_before_the_next_decide_reads_it(tmp_path):
    """Round 3 LOW, fixed in round 4: require_clean settles the pending area first, so the next decide finds the earlier week's file."""
    w = A.make_world(tmp_path)
    w["clock"].set("2027-01-09 12:00:00")
    _decide(w, "2027-01-08")
    name = next(f for f in (w["log"].root / "files").iterdir() if "decision" in f.name).name
    (w["log"].root / "pending").mkdir(exist_ok=True)
    os.replace(w["log"].root / "files" / name, w["log"].root / "pending" / name)
    w["clock"].set("2027-01-17 12:00:00")
    _decide(w, "2027-01-15")
    assert (w["log"].root / "files" / name).exists() and not (w["log"].root / "pending" / name).exists()
    assert w["log"].verify_chain_report() == ([], [])


# ---- calibration outcome batches
def _cal_with_two_batches(tmp_path):
    w = A.make_world(tmp_path)
    cal = w["cal"]
    assert len(cal._batches()) == 1
    return w, cal


def test_a_dropped_calibration_index_line_or_an_edited_batch_with_its_line_is_now_detected(tmp_path):
    w, cal = _cal_with_two_batches(tmp_path)
    assert cal.verify() == []
    good_index = cal.index_path.read_text(encoding="utf-8")
    cal.index_path.write_text("", encoding="utf-8")
    assert any("not in the index" in p for p in cal.verify())
    cal.index_path.write_text(good_index, encoding="utf-8")
    (batch,) = cal._batches()
    path = cal.root / batch["file"]
    pd.read_parquet(path).assign(y_net=9.0).to_parquet(path)
    batch["sha256"] = fl.sha256_file(path)                                                   # the attacker fixes the batch hash but not the line hash
    cal.index_path.write_text(json.dumps(batch) + "\n", encoding="utf-8")
    assert any("hash does not match" in p for p in cal.verify())
    batch["line_hash"] = fl._line_hash(batch)                                                # and fixes the line hash too: the anchor still shows it
    cal.index_path.write_text(json.dumps(batch, sort_keys=True) + "\n", encoding="utf-8")
    assert cal.verify() == []
    A.run_decide(w)                                                                          # a decision anchors the index head ...
    good_head = w["log"].blocks()[-1]["meta"]["calibration_outcomes_head"]
    assert good_head == cal.outcomes_head()
    batch["rows"] += 1                                                                       # ... later the newest line is rewritten again
    batch["line_hash"] = fl._line_hash(batch)
    cal.index_path.write_text(json.dumps(batch, sort_keys=True) + "\n", encoding="utf-8")
    problems = w["log"].verify_chain(calibration=cal)
    assert any("anchor" in p for p in problems), problems


def test_a_calibration_batch_dropped_with_its_file_after_a_decision_is_caught_by_the_anchor(tmp_path):
    w, cal = _cal_with_two_batches(tmp_path)
    A.run_decide(w)
    assert w["log"].verify_chain(calibration=cal) == []
    (batch,) = cal._batches()
    cal.index_path.write_text("", encoding="utf-8")
    (cal.root / batch["file"]).unlink()
    assert cal.verify() == []                                                                # the calibration folder alone is consistent again
    assert any("anchor" in p for p in w["log"].verify_chain(calibration=cal))


# ---- corrections
def test_a_revision_that_flips_back_is_now_listed(tmp_path):
    log = _decided_log(tmp_path)
    log.clock.set("2027-03-01 12:00:00")
    fl.mature(log, _Prov(0.01))
    fl.recheck(log, _Prov(0.5))
    assert fl.recheck(log, _Prov(0.01)) == {"corrections": 2, "same": 0}
    last = [b for b in log.blocks() if b["kind"] == "correction" and b["horizon"] == 20][-1]
    assert float(log._read_block_file(last)["y_net"].iloc[0]) == 0.01
    assert fl.recheck(log, _Prov(0.01)) == {"corrections": 0, "same": 2}                      # and then it settles


# ---- the gate still sees only what matured by T (week 2 decided after week 1's outcome arrived over the weekend)
def test_a_log_outcome_that_matured_after_T_does_not_change_the_next_decision(tmp_path):
    frames = []
    wk1 = pd.Timestamp("2027-01-08")
    feats = A.FakeProvider().features(wk1, 20)
    for with_outcome in (False, True):
        w = A.make_world(tmp_path / str(with_outcome))
        w["clock"].set("2027-01-09 12:00:00")
        fl.decide(wk1, log=w["log"], provider=A.FakeProvider(last_price=wk1, features=feats), models=w["store"], calibration=w["cal"])
        if with_outcome:
            w["clock"].set("2027-01-17 12:00:00")
            out = pd.DataFrame({"decision_date": wk1, "symbol": feats["symbol"], "horizon": 20, "y_net": 50.0, "fill_status": "FILLED",
                                "matured_at": pd.Timestamp("2027-01-16")})                    # after week 2's T (2027-01-15)
            w["log"].append_outcome(wk1, 20, out)
        w["clock"].set("2027-01-17 13:00:00")
        fl.decide(WEEK2, log=w["log"], provider=A.FakeProvider(last_price=WEEK2, features=feats), models=w["store"], calibration=w["cal"])
        frames.append(w["log"].read_decision(WEEK2).drop(columns=["decision_date"]).reset_index(drop=True))
    pd.testing.assert_frame_equal(frames[0], frames[1])


# ================================================================================================================ round 4: the holiday list
import config  # noqa: E402
from scripts import run_forward_log as rfl  # noqa: E402


def _bhav_dir(tmp_path, last=T):
    d = tmp_path / "bhav"
    d.mkdir(exist_ok=True)
    for day in pd.bdate_range("2026-12-01", last):
        pd.DataFrame({"x": [1]}).to_parquet(d / f"{day.date()}.parquet")
    return d


def _holiday_file(directory, year=2027, **over):
    data = {"year": year, "source": "NSE circular of test", "holidays": [], "special_sessions": [], **over}
    path = Path(directory) / f"nse_holidays_{year}.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


class RealCalendarProvider(A.FakeProvider):
    """The real M4Provider.sessions(upto) (bhavcopy file days plus the committed list), the rest from the fake."""
    def __init__(self, tmp_path, monkeypatch, last=T, **kw):
        super().__init__(last_price=last, **kw)
        from data.trading_calendar import trading_sessions
        from scripts import run_m3
        d = _bhav_dir(tmp_path, last)
        monkeypatch.setattr(run_m3, "trading_sessions", lambda *a, **k: trading_sessions([d]))
        self.real = rfl.M4Provider(work_dir=tmp_path / "work")

    def sessions(self, upto=None):
        return self.real.sessions(upto)


def test_the_real_provider_calendar_with_a_filled_list_lets_decide_run_on_the_weekend_and_before_monday_9(tmp_path, monkeypatch):
    lists = tmp_path / "lists"
    lists.mkdir()
    _holiday_file(lists)
    monkeypatch.setattr(config, "nse_holidays_path", lambda y: lists / f"nse_holidays_{int(y)}.json")
    prov = RealCalendarProvider(tmp_path, monkeypatch)
    w = A.make_world(tmp_path / "w")
    w["clock"].set("2027-01-10 12:00:00")                                                    # Sunday
    b = fl.decide(T, log=w["log"], provider=prov, models=w["store"], calibration=w["cal"])
    assert b["kind"] == "decision" and b["week"] == "2027-01-08"
    assert (prov.sessions() .max()) == T                                                      # the files-only calendar is unchanged


def test_a_2027_template_makes_decide_and_go_live_refuse_and_write_nothing(tmp_path, monkeypatch):
    lists = tmp_path / "lists"
    lists.mkdir()
    _holiday_file(lists, source="TO FILL")
    monkeypatch.setattr(config, "nse_holidays_path", lambda y: lists / f"nse_holidays_{int(y)}.json")
    prov = RealCalendarProvider(tmp_path, monkeypatch)                                       # the real provider over a synthetic TO-FILL file
    w = A.make_world(tmp_path / "w")
    before = _tree(tmp_path / "w" / "log")
    w["clock"].set("2027-01-10 12:00:00")
    with pytest.raises(fl.Refused, match="TO FILL"):
        fl.decide(T, log=w["log"], provider=prov, models=w["store"], calibration=w["cal"])
    assert _tree(tmp_path / "w" / "log") == before
    w["clock"].set("2027-01-12 09:30:00")                                                    # even after the deadline: refused, not MISSED
    with pytest.raises(fl.Refused, match="TO FILL"):
        fl.decide(T, log=w["log"], provider=prov, models=w["store"], calibration=w["cal"])
    assert _tree(tmp_path / "w" / "log") == before
    args = ["--root", str(tmp_path / "golive"), "go-live", "--date", "2027-01-11"]
    assert rfl.main(args, provider=prov, clock=A.Clock("2027-01-10 10:00:00"), guard=None) == 2
    assert not (tmp_path / "golive").exists()


@pytest.mark.parametrize("bad", [
    dict(source="TO FILL"), dict(source="to fill"), dict(source="   "), dict(year=2026), dict(holidays=["2027-13-45"]),
    dict(holidays=["2026-12-25"]), dict(special_sessions=["2028-01-01"]), dict(holidays="2027-01-26"), dict(holidays=[None]),
])
def test_a_malformed_or_unfilled_holiday_list_is_refused(tmp_path, bad):
    path = _holiday_file(tmp_path, **{k: v for k, v in bad.items() if k != "year"})            # the file is always nse_holidays_2027.json
    if "year" in bad:
        path.write_text(json.dumps({**json.loads(path.read_text(encoding="utf-8")), "year": bad["year"]}), encoding="utf-8")
    with pytest.raises(fl.Refused):
        fl.load_holidays(path)


def test_a_missing_or_non_object_holiday_list_is_refused(tmp_path):
    with pytest.raises(fl.Refused, match="missing"):
        fl.load_holidays(tmp_path / "nse_holidays_2027.json")
    (tmp_path / "nse_holidays_2027.json").write_text("[1, 2]", encoding="utf-8")
    with pytest.raises(fl.Refused, match="malformed"):
        fl.load_holidays(tmp_path / "nse_holidays_2027.json")
    (tmp_path / "nse_holidays_2027.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(fl.Refused, match="malformed"):
        fl.load_holidays(tmp_path / "nse_holidays_2027.json")


def test_a_listed_holiday_moves_the_next_session_and_the_deadline_and_a_special_session_is_added(tmp_path):
    lists = tmp_path
    _holiday_file(lists, holidays=["2027-01-11"], special_sessions=["2027-01-16"])            # Monday holiday, a working Saturday
    base = pd.DatetimeIndex(pd.bdate_range("2026-12-01", T))
    cal = fl.extend_calendar(base, "2027-01-22", lambda y: lists / f"nse_holidays_{y}.json")
    assert pd.Timestamp("2027-01-11") not in cal and pd.Timestamp("2027-01-16") in cal
    assert fl.next_session_of(cal, T) == pd.Timestamp("2027-01-12")
    assert fl.is_week_last_session(cal, T) and fl.is_week_last_session(cal, pd.Timestamp("2027-01-15")) is False   # Saturday 01-16 is the week's last
    log = A.mklog(tmp_path / "lg", A.Clock("2027-01-12 08:59:59"))
    A.add_week(log, "2027-01-08", str(fl.next_session_of(cal, T).date()))                      # on time: Tuesday 09:00 is the deadline
    assert [b["kind"] for b in log.blocks()] == ["decision"]


def test_extension_never_overrides_a_data_file_day_and_reads_no_list_when_the_files_reach_upto(tmp_path):
    base = pd.DatetimeIndex(pd.bdate_range("2026-12-01", "2027-01-22"))
    called = []
    out = fl.extend_calendar(base, "2027-01-20", lambda y: called.append(y))
    assert called == [] and list(out) == list(base)


def test_INFO_the_last_decision_weeks_of_a_year_need_next_years_list_and_a_go_live_in_the_old_year_needs_that_years_list(tmp_path):
    """INFO. The extension reaches T + 14 days: from 2027-12-18 on it needs nse_holidays_2028.json, and a go-live recorded in December 2026
    with the files ending in December 2026 needs nse_holidays_2026.json. Only the 2027 template is committed. Fails closed."""
    lists = tmp_path
    _holiday_file(lists, 2027)
    path_for = lambda y: lists / f"nse_holidays_{y}.json"                                      # noqa: E731
    base = pd.DatetimeIndex(pd.bdate_range("2027-01-01", "2027-12-24"))
    with pytest.raises(fl.Refused, match="2028"):
        fl.extend_calendar(base, pd.Timestamp("2027-12-24") + pd.Timedelta(days=14), path_for)
    old = pd.DatetimeIndex(pd.bdate_range("2026-12-01", "2026-12-07"))
    with pytest.raises(fl.Refused, match="2026"):
        fl.extend_calendar(old, "2027-01-04", path_for)


def test_INFO_a_holiday_missing_from_the_list_sets_the_deadline_a_day_early_and_the_missed_block_is_permanent(tmp_path):
    """INFO. If Monday 2027-01-11 is really a holiday but the list lacks it, the deadline is Monday 09:00 and a run on Tuesday 08:00 is
    recorded MISSED for good. The list is the owner's data entry; nothing in the code can know."""
    _holiday_file(tmp_path, holidays=[])
    base = pd.DatetimeIndex(pd.bdate_range("2026-12-01", T))
    cal = fl.extend_calendar(base, "2027-01-22", lambda y: tmp_path / f"nse_holidays_{y}.json")
    log = A.mklog(tmp_path / "lg", A.Clock("2027-01-12 08:00:00"))
    with pytest.raises(fl.LateRefused):
        A.add_week(log, "2027-01-08", str(fl.next_session_of(cal, T).date()))
