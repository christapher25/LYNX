"""R24-1 round 2 (TESTER's findings, LEAD's order). A MISSED block is permanent, so decide must be unable to write one for the wrong week:
(1) decide refuses, writing nothing, unless T is a session, the last session of its week and on or after the recorded go-live date;
(2) the deadline comes from a real session of the calendar, never a guess; (3) no orphan data file after a crash: pending area, chain line,
move; (4) calibration outcome batches are hash-chained and anchored in the decision blocks; (5) recheck lists a flip back.
Synthetic data and tmp dirs only; every git call in a temp folder drops GIT_*."""
import importlib.util
import json
from pathlib import Path

import pandas as pd
import pytest

from vanta import forward_log as fl

ROOT = Path(__file__).resolve().parents[1]


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tests" / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


A = _load("r24_core_r2", "test_R24-1_forward_log.py")
C = _load("r24_cli_r2", "test_R24-1_cli.py")
T, NEXT = A.T, A.NEXT


def snapshot(root):
    return {p: p.read_bytes() for p in Path(root).rglob("*") if p.is_file()} if Path(root).exists() else {}


def decide_at(w, date, provider=None, clock=None):
    if clock:
        w["clock"].set(clock)
    return fl.decide(pd.Timestamp(date), log=w["log"], provider=provider or A.FakeProvider(last_price=date), models=w["store"],
                     calibration=w["cal"])


# ---------------------------------------------------------------------------------------------------------------- (1) which week
def test_decide_for_a_past_midweek_date_refuses_and_writes_nothing_even_after_its_deadline(tmp_path):
    w = A.make_world(tmp_path)
    before = snapshot(tmp_path / "log")
    with pytest.raises(fl.Refused, match="last session of its week"):
        decide_at(w, "2027-01-06", clock="2027-02-20 12:00:00")                      # a Wednesday, long past
    assert snapshot(tmp_path / "log") == before and all(b["kind"] != "missed" for b in w["log"].blocks())


def test_decide_for_a_date_that_is_not_a_session_refuses(tmp_path):
    w = A.make_world(tmp_path)
    for d in ("2027-01-09", "2027-01-10"):                                           # Saturday, Sunday
        with pytest.raises(fl.Refused, match="not a session"):
            decide_at(w, d, clock="2027-02-20 12:00:00")
    assert not [b for b in w["log"].blocks() if b["kind"] in ("decision", "missed")]


def test_a_holiday_shortened_week_ends_on_its_last_real_session(tmp_path):
    cal = pd.bdate_range("2026-12-01", "2028-02-29").drop([pd.Timestamp("2027-01-08")])           # Friday is a holiday
    w = A.make_world(tmp_path)
    with pytest.raises(fl.Refused, match="last session of its week"):
        decide_at(w, "2027-01-06", provider=A.FakeProvider(last_price="2027-01-06", calendar=cal), clock="2027-01-07 20:00:00")
    block = decide_at(w, "2027-01-07", provider=A.FakeProvider(last_price="2027-01-07", calendar=cal), clock="2027-01-08 20:00:00")
    assert block["week"] == "2027-01-07"


def test_decide_before_the_go_live_date_refuses(tmp_path):
    w = A.make_world(tmp_path)
    before = pd.Timestamp("2026-12-30")                                              # a Wednesday: also not a week end
    cal = pd.bdate_range("2026-12-01", "2028-02-29")
    with pytest.raises(fl.Refused):
        decide_at(w, "2026-12-31", provider=A.FakeProvider(last_price="2026-12-31", calendar=cal), clock="2027-01-02 12:00:00")
    with pytest.raises(fl.Refused, match="go-live"):
        decide_at(w, "2027-01-01", provider=A.FakeProvider(last_price="2027-01-01", calendar=cal), clock="2027-01-02 12:00:00")
    assert before and not [b for b in w["log"].blocks() if b["kind"] in ("decision", "missed")]


def test_decide_without_a_recorded_go_live_refuses(tmp_path):
    clock = A.Clock()
    log = A.mklog(tmp_path, clock)
    w = A.make_world(tmp_path / "w")
    w["log"] = log
    with pytest.raises(fl.Refused, match="go-live"):
        decide_at(w, str(T.date()))
    assert log.blocks() == []


def test_go_live_is_recorded_once_and_is_not_a_week(tmp_path):
    log = A.mklog(tmp_path, A.Clock("2027-01-04 08:00:00"))     # round 3: never backdated
    log.record_go_live(pd.Timestamp("2027-01-04"))
    assert log.go_live() == pd.Timestamp("2027-01-04") and log.blocks()[0]["kind"] == "golive"
    with pytest.raises(fl.Refused, match="already"):
        log.record_go_live(pd.Timestamp("2027-02-01"))
    assert log.counted_weeks() == [] and log.verify_chain() == []
    assert "go-live: 2027-01-04" in fl.interim(log).lower()


def test_the_last_completed_week_session_is_picked_from_the_calendar():
    cal = pd.bdate_range("2026-12-01", "2028-02-29").drop([pd.Timestamp("2027-01-08")])
    pick = fl.last_completed_week_session
    assert pick(cal, pd.Timestamp("2027-01-09")) == pd.Timestamp("2027-01-07")        # Saturday after a Friday holiday
    assert pick(cal, pd.Timestamp("2027-01-07")) == pd.Timestamp("2027-01-07")        # the same evening, the week's last session
    assert pick(cal, pd.Timestamp("2027-01-06")) == pd.Timestamp("2027-01-01")        # mid-week: the week before (my first expectation, 12-31, was wrong: Friday 01-01 ends that ISO week)
    full = pd.bdate_range("2026-12-01", "2028-02-29")
    assert pick(full, pd.Timestamp("2027-01-13")) == pd.Timestamp("2027-01-08")
    assert pick(full, pd.Timestamp("2027-01-11")) == pd.Timestamp("2027-01-08")        # Monday morning: still last Friday


def test_cli_go_live_and_decide_auto_pick_the_week_from_the_calendar(tmp_path):
    cli = C._cli()
    w = A.make_world(tmp_path)
    base = ["--root", str(tmp_path / "log"), "--models", str(tmp_path / "models"), "--calibration", str(tmp_path / "cal")]
    kw = dict(provider=A.FakeProvider(), loader=A.load_linear, cols=A.COLS, clock=w["clock"], guard=None)
    assert cli.main([*base, "go-live", "--date", "2027-01-04"], **kw) == 2             # already recorded by make_world
    w["clock"].set("2027-01-09 12:00:00")                                              # Saturday
    assert cli.main([*base, "decide", "--auto"], **kw) == 0
    assert [b["week"] for b in w["log"].blocks() if b["kind"] == "decision"] == ["2027-01-08"]
    with pytest.raises(SystemExit):                                                    # --date and --auto are exclusive, one is required
        cli.main([*base, "decide"], **kw)
    with pytest.raises(SystemExit):
        cli.main([*base, "decide", "--auto", "--date", "2027-01-08"], **kw)


# ---------------------------------------------------------------------------------------------------------------- (2) the next session
def test_decide_refuses_without_a_next_session_in_the_calendar_and_writes_no_missed(tmp_path):
    w = A.make_world(tmp_path)
    cal = pd.bdate_range("2026-12-01", "2027-01-08")                                   # ends on T: Monday unknown
    before = snapshot(tmp_path / "log")
    with pytest.raises(fl.Refused, match="next session"):
        decide_at(w, "2027-01-08", provider=A.FakeProvider(calendar=cal), clock="2027-03-01 12:00:00")
    assert snapshot(tmp_path / "log") == before


def test_the_deadline_comes_from_the_real_next_session_not_from_a_guess(tmp_path):
    """Monday 2027-01-11 is a holiday: the next real session is Tuesday the 12th, so the deadline is the 12th 09:00 IST. A guess of 'T + 1
    business day' would have called a run on Monday at 12:00 late and written MISSED."""
    cal = pd.bdate_range("2026-12-01", "2028-02-29").drop([pd.Timestamp("2027-01-11")])
    w = A.make_world(tmp_path)
    block = decide_at(w, "2027-01-08", provider=A.FakeProvider(calendar=cal), clock="2027-01-11 12:00:00")
    assert block["kind"] == "decision"
    w2 = A.make_world(tmp_path / "w2")
    w2["clock"].set("2027-01-12 09:00:01")
    with pytest.raises(fl.LateRefused):
        decide_at(w2, "2027-01-08", provider=A.FakeProvider(calendar=cal))
    assert [b["kind"] for b in w2["log"].blocks()][-1] == "missed"


def test_the_real_provider_no_longer_guesses_a_next_session():
    cli = C._cli()
    assert not hasattr(cli.M4Provider, "next_session")


# ---------------------------------------------------------------------------------------------------------------- (3) no orphan after a crash
def test_a_crash_before_the_chain_line_leaves_a_pending_file_that_is_set_aside_on_retry(tmp_path, monkeypatch):
    log = A.mklog(tmp_path)
    real = fl.ForwardLog._append_line

    def crash(self, block):
        raise RuntimeError("power cut")

    monkeypatch.setattr(fl.ForwardLog, "_append_line", crash)
    with pytest.raises(RuntimeError):
        A.add_week(log, "2027-01-08", "2027-01-11")
    monkeypatch.setattr(fl.ForwardLog, "_append_line", real)
    problems, warnings = log.verify_chain_report()
    assert problems == [] and any("pending" in x for x in warnings)
    assert log.verify_chain() == []
    A.add_week(log, "2027-01-08", "2027-01-11")                                        # the retry works: no "already exists"
    problems, warnings = log.verify_chain_report()
    assert problems == [] and any("abandoned" in x for x in warnings) and not any("pending" in x for x in warnings)
    leftovers = list((log.root / "abandoned").rglob("*.parquet"))
    assert len(leftovers) == 1 and leftovers[0].parent.name == "2027-01-09"            # the clock's IST date; never deleted
    assert len(log.blocks()) == 1 and log.verify_chain() == []


def test_a_crash_after_the_chain_line_is_completed_by_the_next_write(tmp_path, monkeypatch):
    log = A.mklog(tmp_path)
    real = fl.ForwardLog._promote
    monkeypatch.setattr(fl.ForwardLog, "_promote", lambda self, names: (_ for _ in ()).throw(RuntimeError("power cut")))
    with pytest.raises(RuntimeError):
        A.add_week(log, "2027-01-08", "2027-01-11")
    monkeypatch.setattr(fl.ForwardLog, "_promote", real)
    problems, warnings = log.verify_chain_report()
    assert problems == [] and any("pending" in x for x in warnings)
    A.add_week(log, "2027-01-15", "2027-01-18")
    problems, warnings = log.verify_chain_report()
    assert problems == [] and warnings == [] and len(log.blocks()) == 2
    assert len(list((log.root / "files").iterdir())) == 2


def test_a_pending_file_with_the_wrong_hash_is_a_problem_not_a_warning(tmp_path, monkeypatch):
    log = A.mklog(tmp_path)
    monkeypatch.setattr(fl.ForwardLog, "_promote", lambda self, names: (_ for _ in ()).throw(RuntimeError("power cut")))
    with pytest.raises(RuntimeError):
        A.add_week(log, "2027-01-08", "2027-01-11")
    (f,) = list((log.root / "pending").iterdir())
    f.write_bytes(b"tampered")
    assert any("hash" in p for p in log.verify_chain())


def test_the_cli_verify_chain_prints_warnings_and_still_exits_zero(tmp_path, monkeypatch, capsys):
    cli = C._cli()
    log = A.mklog(tmp_path)
    monkeypatch.setattr(fl.ForwardLog, "_append_line", lambda self, block: (_ for _ in ()).throw(RuntimeError("x")))
    with pytest.raises(RuntimeError):
        A.add_week(log, "2027-01-08", "2027-01-11")
    monkeypatch.undo()
    assert cli.main(["--root", str(tmp_path / "log"), "verify-chain"]) == 0
    assert "warning" in capsys.readouterr().out.lower()


# ---------------------------------------------------------------------------------------------------------------- (4) calibration chain
def cal_with_batches(tmp_path, n=3):
    clock = A.Clock("2026-12-31 12:00:00")
    cal = fl.Calibration(tmp_path / "cal", clock=clock)
    scores = A.cal_scores(4)
    cal.build(scores, last_week=pd.Timestamp("2026-12-25"))
    keys = scores[["decision_date", "symbol", "horizon"]].drop_duplicates()
    clock.set("2027-06-01 12:00:00")
    for i in range(n):
        part = keys[keys["decision_date"] == sorted(keys["decision_date"].unique())[i]]
        cal.append_outcomes(part.assign(y_net=0.01 * (i + 1), fill_status="FILLED", matured_at=pd.Timestamp("2027-02-01")))
    return cal


def _lines(cal):
    return [json.loads(l) for l in cal.index_path.read_text(encoding="utf-8").splitlines() if l.strip()]


def _write_lines(cal, lines):
    cal.index_path.write_text("".join(json.dumps(l, sort_keys=True) + "\n" for l in lines), encoding="utf-8")


def test_each_index_line_carries_the_previous_line_hash_and_the_batch_hash(tmp_path):
    cal = cal_with_batches(tmp_path)
    lines = _lines(cal)
    assert lines[0]["prev_hash"] == fl.GENESIS and all(l["sha256"] and l["line_hash"] for l in lines)
    assert lines[1]["prev_hash"] == lines[0]["line_hash"] and lines[2]["prev_hash"] == lines[1]["line_hash"]
    assert cal.verify() == [] and cal.outcomes_head() == lines[-1]["line_hash"]


def test_a_dropped_index_line_is_detected(tmp_path):
    cal = cal_with_batches(tmp_path)
    lines = _lines(cal)
    _write_lines(cal, [lines[0], lines[2]])                                            # middle dropped: the link breaks
    assert cal.verify()
    _write_lines(cal, lines[:2])                                                       # last dropped: its batch file is unlisted
    assert any("not in the index" in p for p in cal.verify())
    only = cal_with_batches(tmp_path / "one", n=1)
    only.index_path.write_text("", encoding="utf-8")                                   # the only line dropped
    assert any("not in the index" in p for p in only.verify())


def test_an_edited_batch_together_with_its_line_is_detected(tmp_path):
    cal = cal_with_batches(tmp_path)
    lines = _lines(cal)
    f = cal.root / lines[0]["file"]
    df = pd.read_parquet(f).assign(y_net=0.99)
    df.to_parquet(f)
    lines[0]["sha256"] = fl.sha256_file(f)
    lines[0]["line_hash"] = fl._line_hash(lines[0])                                    # a careful forger recomputes the line's own hash
    _write_lines(cal, lines)
    assert cal.verify()                                                                # but the next line no longer links to it


def test_the_newest_batch_edited_with_its_line_is_caught_by_the_decision_anchor(tmp_path):
    w = A.make_world(tmp_path)
    cal = w["cal"]
    w["clock"].set("2027-06-01 12:00:00")
    keys = pd.read_parquet(cal.scores_path)[["decision_date", "symbol", "horizon"]].drop_duplicates()
    first = sorted(keys["decision_date"].unique())[0]
    # the world already holds the matured outcomes of every calibration week; anchor to whatever head exists at decide time
    w["clock"].set("2027-01-09 12:00:00")
    A.run_decide(w)
    block = w["log"].blocks()[-1]
    assert block["meta"]["calibration_outcomes_head"] == cal.outcomes_head()
    assert w["log"].verify_chain(calibration=cal) == []
    lines = _lines(cal)
    f = cal.root / lines[-1]["file"]
    pd.read_parquet(f).assign(y_net=0.77).to_parquet(f)
    lines[-1]["sha256"] = fl.sha256_file(f)
    lines[-1]["line_hash"] = fl._line_hash(lines[-1])
    _write_lines(cal, lines)
    assert cal.verify() == []                                                          # self-consistent: only the anchor can tell
    assert any("anchor" in p for p in w["log"].verify_chain(calibration=cal)) and first is not None


def test_the_cli_verify_chain_checks_the_calibration_anchor(tmp_path):
    cli = C._cli()
    w = A.make_world(tmp_path)
    A.run_decide(w)
    base = ["--root", str(tmp_path / "log"), "--calibration", str(tmp_path / "cal")]
    assert cli.main([*base, "verify-chain"]) == 0
    lines = _lines(w["cal"])
    f = w["cal"].root / lines[-1]["file"]
    pd.read_parquet(f).assign(y_net=0.77).to_parquet(f)
    lines[-1]["sha256"] = fl.sha256_file(f)
    lines[-1]["line_hash"] = fl._line_hash(lines[-1])
    _write_lines(w["cal"], lines)
    assert cli.main([*base, "verify-chain"]) == 1


# ---------------------------------------------------------------------------------------------------------------- (5) a flip back
def test_a_revision_that_flips_back_to_the_original_value_is_listed(tmp_path):
    w = A.make_world(tmp_path)
    A.run_decide(w)
    w["clock"].set("2027-03-01 20:00:00")
    fl.mature(w["log"], C.OutcomeProvider())                                          # 0.01 stored
    revised = C.OutcomeProvider()
    revised.outcomes = lambda wk, h: C.OutcomeProvider().outcomes(wk, h).assign(y_net=0.5)
    assert fl.recheck(w["log"], revised) == {"corrections": 2, "same": 0}              # 0.5 listed
    assert fl.recheck(w["log"], revised) == {"corrections": 0, "same": 2}              # the same value again: not listed twice
    assert fl.recheck(w["log"], C.OutcomeProvider()) == {"corrections": 2, "same": 0}  # back to 0.01: listed
    assert fl.recheck(w["log"], C.OutcomeProvider()) == {"corrections": 0, "same": 2}
    last = w["log"]._of("correction", T, 20)[-1]
    assert float(w["log"]._read_block_file(last)["y_net"].iloc[0]) == 0.01
    assert float(w["log"].read_outcome(T, 20)["y_net"].iloc[0]) == 0.01                # the outcome itself never changed
