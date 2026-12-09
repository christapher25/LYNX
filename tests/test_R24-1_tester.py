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


def test_KNOWN_GAP_a_half_written_block_makes_the_retry_of_that_week_refuse_and_verify_chain_fail_for_good(tmp_path):
    """LOW. After a crash between writing the file and appending the chain line, the same week cannot be retried (the file name is taken) and
    the orphan file stays: verify-chain reports it even after the week is later recorded as MISSED. Fails closed, but it needs a hand fix."""
    log = A.mklog(tmp_path, A.Clock("2027-01-09 12:00:00"))
    _orphan(log)
    with pytest.raises(fl.Refused, match="already exists"):
        A.add_week(log, "2027-01-08", "2027-01-11")
    assert log.blocks() == [] and any("not in the chain" in p for p in log.verify_chain())
    log.clock.set("2027-01-11 09:00:01")
    with pytest.raises(fl.LateRefused):                                    # a file-less MISSED block is still written
        A.add_week(log, "2027-01-08", "2027-01-11")
    assert [b["kind"] for b in log.blocks()] == ["missed"]
    assert any("not in the chain" in p for p in log.verify_chain())        # the orphan is still reported


def test_an_orphan_file_never_reaches_a_later_block_or_its_hash(tmp_path):
    log = A.mklog(tmp_path)
    _orphan(log, "2027-01-08")
    A.add_week(log, "2027-01-15", "2027-01-18")                           # another week is not blocked
    assert [list(b["files"]) for b in log.blocks()] == [["00000_decision_2027-01-15.parquet"]]
    assert any("00000_decision_2027-01-08" in p for p in log.verify_chain())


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
    assert [b["kind"] for b in w["log"].blocks()] == ["missed"]


def test_KNOWN_GAP_decide_for_any_past_date_after_its_deadline_writes_a_permanent_missed_block(tmp_path):
    """MEDIUM. decide(T) never checks that T is the last session of its week, that the log has gone live, or that T is not in the past.
    A mistyped past date writes MISSED for a week that was never a decision week; it can never be removed and interim counts it."""
    class Daily(A.FakeProvider):
        def next_session(self, d):
            return pd.Timestamp(d) + pd.Timedelta(days=1)
    w = A.make_world(tmp_path)
    wednesday = pd.Timestamp("2027-01-06")
    with pytest.raises(fl.LateRefused):
        fl.decide(wednesday, log=w["log"], provider=Daily(), models=w["store"], calibration=w["cal"])
    (b,) = w["log"].blocks()
    assert b["kind"] == "missed" and b["week"] == "2027-01-06"
    assert "missed weeks: 1" in fl.interim(w["log"]).lower()


def test_KNOWN_GAP_the_providers_next_session_guesses_the_next_business_day_when_the_calendar_ends(tmp_path):
    """MEDIUM (provider, needs LEAD's call). When the session calendar does not hold the next session, M4Provider.next_session returns T +
    1 business day. If that Monday is an exchange holiday, the deadline is computed one day early, and the irreversible MISSED block is
    written on the real next session before 09:00 IST."""
    from scripts.run_forward_log import M4Provider
    p = M4Provider(work_dir=tmp_path)
    p._sessions = pd.DatetimeIndex(["2027-01-05", "2027-01-06", "2027-01-07", "2027-01-08"])
    assert p.next_session(pd.Timestamp("2027-01-08")) == pd.Timestamp("2027-01-11")        # a guess, not a calendar fact
    log = A.mklog(tmp_path / "log", A.Clock("2027-01-12 08:00:00"))                         # Tuesday 08:00: the real next session if Monday is a holiday
    with pytest.raises(fl.LateRefused):
        A.add_week(log, "2027-01-08", str(p.next_session(pd.Timestamp("2027-01-08")).date()))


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


def test_KNOWN_GAP_a_revision_that_flips_back_to_the_original_is_not_listed(tmp_path):
    """LOW. Data 0.01 (outcome), revised to 0.5 (correction listed), revised back to 0.01: recheck compares with the first outcome as well
    as the last correction, finds a match and lists nothing, so the corrections list ends on 0.5 while the data say 0.01."""
    log = _decided_log(tmp_path)
    log.clock.set("2027-03-01 12:00:00")
    fl.mature(log, _Prov(0.01))
    fl.recheck(log, _Prov(0.5))
    out = fl.recheck(log, _Prov(0.01))
    assert out == {"corrections": 0, "same": 2}
    last = [b for b in log.blocks() if b["kind"] == "correction" and b["horizon"] == 20][-1]
    assert float(log._read_block_file(last)["y_net"].iloc[0]) == 0.5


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


# ---------------------------------------------------------------------------------------------------------------- the calibration file
def test_KNOWN_GAP_calibration_outcome_batches_are_not_covered_by_any_hash_in_the_chain(tmp_path):
    """LOW. The blocks carry only the hash of the calibration SCORES. The outcome batches that feed the gate are protected only by
    outcomes.jsonl, which Calibration.verify() trusts: removing the last line, or editing a batch file and its line together, verifies
    clean while the gate would see different calibration outcomes."""
    w = A.make_world(tmp_path)
    cal = w["cal"]
    assert cal.verify() == [] and len(cal._batches()) == 1
    scores_hash = cal.hash()
    full = cal.frame()
    cal.index_path.write_text("", encoding="utf-8")                      # the only outcome batch dropped from the index
    assert cal.verify() == [] and cal.hash() == scores_hash
    assert cal.frame()["y_net"].isna().all() and full["y_net"].notna().any()


def test_calibration_outcome_batch_edited_with_its_index_line_passes_verify(tmp_path):
    w = A.make_world(tmp_path)
    cal = w["cal"]
    (batch,) = cal._batches()
    path = cal.root / batch["file"]
    df = pd.read_parquet(path).assign(y_net=9.0)
    df.to_parquet(path)
    batch["sha256"] = fl.sha256_file(path)
    cal.index_path.write_text(json.dumps(batch) + "\n", encoding="utf-8")
    assert cal.verify() == []                                            # KNOWN_GAP, same finding


def test_a_calibration_outcome_batch_changed_alone_is_detected(tmp_path):
    w = A.make_world(tmp_path)
    cal = w["cal"]
    (batch,) = cal._batches()
    path = cal.root / batch["file"]
    pd.read_parquet(path).assign(y_net=9.0).to_parquet(path)
    assert cal.verify()


# ---------------------------------------------------------------------------------------------------------------- decide: the gate sees only what matured by T
def test_a_log_outcome_that_matured_after_T_does_not_change_the_next_decision(tmp_path):
    """Week 1 (2027-01-01) is decided, its h20 outcome (huge y_net, matured_at 2027-01-09, after week 2's T = 2027-01-08) is appended
    on the weekend, then week 2 is decided on time. The gate must ignore that outcome: the decision equals the one made without it."""
    frames = []
    for with_outcome in (False, True):
        w = A.make_world(tmp_path / str(with_outcome))
        w["clock"].set("2027-01-02 12:00:00")
        wk1 = pd.Timestamp("2027-01-01")

        class P(A.FakeProvider):
            def next_session(self, d):
                return pd.Timestamp(d) + pd.Timedelta(days=3)
        feats = A.FakeProvider().features(wk1, 20)
        fl.decide(wk1, log=w["log"], provider=P(last_price=wk1, features=feats), models=w["store"], calibration=w["cal"])
        if with_outcome:
            w["clock"].set("2027-01-10 12:00:00")
            out = pd.DataFrame({"decision_date": wk1, "symbol": feats["symbol"], "horizon": 20, "y_net": 50.0, "fill_status": "FILLED",
                                "matured_at": pd.Timestamp("2027-01-09")})
            w["log"].append_outcome(wk1, 20, out)
        w["clock"].set("2027-01-10 13:00:00")
        fl.decide(T, log=w["log"], provider=A.FakeProvider(features=feats), models=w["store"], calibration=w["cal"])
        frames.append(w["log"].read_decision(T).drop(columns=["decision_date"]).reset_index(drop=True))
    pd.testing.assert_frame_equal(frames[0], frames[1])


def test_the_regime_and_the_models_are_part_of_the_chain_not_only_the_week(tmp_path):
    w = A.make_world(tmp_path)
    A.run_decide(w)
    (b,) = w["log"].blocks()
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
