"""R24-2: the forward-log rehearsal driver (scripts/rehearse_forward_log.py). Fakes only; no real data, no real log. Every case that must
refuse is checked to write nothing."""
import importlib.util
import json
import os
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd
import pytest

import config
from vanta import forward_log as fl

ROOT = Path(__file__).resolve().parents[1]


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / file)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod                                   # dataclasses look the module up by name
    spec.loader.exec_module(mod)
    return mod


A = _load("r24_core_rh", "tests/test_R24-1_forward_log.py")
R = _load("rehearse_mod", "scripts/rehearse_forward_log.py")
IST = fl.IST
# a calendar with an Oct 2 holiday (a Friday) and a Sept 14 holiday (a Monday), files through mid-Dec 2026
CAL = pd.bdate_range("2026-01-01", "2026-12-11").drop([pd.Timestamp("2026-10-02"), pd.Timestamp("2026-09-14")])


def snap(root):
    return {p: p.read_bytes() for p in Path(root).rglob("*") if p.is_file()} if Path(root).exists() else {}


@pytest.fixture
def real(tmp_path, monkeypatch):
    d = tmp_path / "data" / "forward_log"
    monkeypatch.setattr(config, "FORWARD_LOG_DIR", d)
    return d


class StubProvider(A.FakeProvider):
    def __init__(self, work_dir=None):
        super().__init__(calendar=CAL)
        self.work_dir = work_dir

    def sessions(self, upto=None):
        return CAL


class Recorder:
    """Stands in for run_forward_log.main: records each call, returns the planned exit code per command."""

    def __init__(self, fail_on=None, code=3):
        self.calls, self.fail_on, self.code = [], fail_on, code

    def __call__(self, argv, **kw):
        cmd = next(a for a in argv if a in ("fit-models", "calibrate", "mature-calibration", "go-live", "decide", "mature", "recheck", "interim",
                                            "verify-chain"))
        self.calls.append((cmd, list(argv), kw, kw["clock"]() if kw.get("clock") else None))
        return self.code if self.fail_on == cmd else 0


def run(tmp_path, monkeypatch, rec=None, extra=(), **kw):
    rec = rec or Recorder()
    monkeypatch.setattr(R.rfl, "main", rec)
    code = R.main(["--out-base", str(tmp_path / "base"), *extra], provider_factory=StubProvider, now=datetime(2026, 12, 11, 10, 0, 0),
                  m4_rows=lambda T, h: None, **kw)
    return code, rec


# ---------------------------------------------------------------------------------------------------------------- the folder
def test_refuses_the_real_root(real, tmp_path, monkeypatch):
    real.mkdir(parents=True)
    before = snap(tmp_path)
    code, rec = run(tmp_path, monkeypatch, extra=[])
    assert code == 0                                                              # a sibling base is fine ...
    rec.calls.clear()
    monkeypatch.setattr(R.rfl, "main", rec)
    for bad in (real, real / "inner", real.parent, tmp_path / "data" / "forward_log" / ".." / "forward_log"):
        before = snap(tmp_path)
        assert R.main(["--out-base", str(bad)], provider_factory=StubProvider, now=datetime(2026, 12, 11, 11, 0, 0)) == 2, bad
        assert snap(tmp_path) == before and rec.calls == [], bad


def test_refuses_a_dotdot_route_and_a_symlink_to_the_real_root(real, tmp_path, monkeypatch):
    real.mkdir(parents=True)
    other = tmp_path / "other"
    other.mkdir()
    route = other / ".." / "data" / "forward_log"
    assert R.main(["--out-base", str(route)], provider_factory=StubProvider, now=datetime(2026, 12, 11, 11, 0, 0)) == 2
    link = tmp_path / "link"
    try:
        os.symlink(real, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks need a privilege on this machine")
    assert R.main(["--out-base", str(link)], provider_factory=StubProvider, now=datetime(2026, 12, 11, 11, 0, 0)) == 2
    assert list(real.iterdir()) == []


def test_refuses_a_base_that_already_holds_a_chain_and_an_existing_subfolder(tmp_path, monkeypatch, real):
    base = tmp_path / "base"
    base.mkdir()
    (base / "chain.jsonl").write_text("", encoding="utf-8")
    assert R.main(["--out-base", str(base)], provider_factory=StubProvider, now=datetime(2026, 12, 11, 10, 0, 0)) == 2
    (base / "chain.jsonl").unlink()
    (base / "20261211T100000").mkdir()
    (base / "20261211T100000" / "keep.txt").write_text("leftover", encoding="utf-8")
    before = snap(base)
    assert R.main(["--out-base", str(base)], provider_factory=StubProvider, now=datetime(2026, 12, 11, 10, 0, 0)) == 2
    assert snap(base) == before                                                    # the leftover is never deleted


def test_two_runs_use_two_subfolders_and_keep_the_first(tmp_path, monkeypatch, real):
    run(tmp_path, monkeypatch)
    monkeypatch.setattr(R.rfl, "main", Recorder())
    R.main(["--out-base", str(tmp_path / "base")], provider_factory=StubProvider, now=datetime(2026, 12, 11, 10, 5, 0), m4_rows=lambda T, h: None)
    subs = sorted(p.name for p in (tmp_path / "base").iterdir())
    assert subs == ["20261211T100000", "20261211T100500"]
    assert all((tmp_path / "base" / s / "rehearsal_report.md").exists() for s in subs)


def test_the_provider_gets_a_work_folder_inside_the_rehearsal_not_the_real_log(tmp_path, monkeypatch, real):
    code, rec = run(tmp_path, monkeypatch)
    prov = rec.calls[0][2]["provider"]
    sub = Path(rec.calls[0][1][1])
    assert prov.work_dir == sub / "work" and real not in prov.work_dir.parents


# ---------------------------------------------------------------------------------------------------------------- the calls
def test_main_is_called_with_the_real_guard_default_and_only_the_root_clock_and_provider(tmp_path, monkeypatch, real):
    code, rec = run(tmp_path, monkeypatch)
    assert code == 0 and rec.calls
    for cmd, argv, kw, _ in rec.calls:
        assert "guard" not in kw and set(kw) <= {"clock", "provider"}, (cmd, kw)
        assert argv[0] == "--root" and Path(argv[1]).parent == (tmp_path / "base").resolve() or Path(argv[1]).parent == tmp_path / "base"
        assert not any("guard" in a for a in argv)
    assert "guard" not in R._parser().format_help().lower().replace("codeguard", "")


def test_the_steps_run_in_order_and_decide_uses_the_fixed_clock_before_the_deadline(tmp_path, monkeypatch, real):
    code, rec = run(tmp_path, monkeypatch)
    cmds = [c[0] for c in rec.calls]
    assert cmds == ["fit-models", "calibrate", "mature-calibration", "go-live", "decide", "decide", "decide", "decide", "mature", "recheck",
                    "interim", "verify-chain"]
    decides = [c for c in rec.calls if c[0] == "decide"]
    ts = [pd.Timestamp(c[1][c[1].index("--date") + 1]) for c in decides]
    assert ts == sorted(ts) and len(ts) == 4
    for (cmd, argv, kw, now), T in zip(decides, ts):
        assert now == datetime(T.year, T.month, T.day, 20, 0, 0, tzinfo=IST)         # T 20:00 IST, long before the next session's 09:00
    live = [c for c in rec.calls if c[0] == "go-live"][0]
    d = pd.Timestamp(live[1][live[1].index("--date") + 1])
    assert live[3].date() == d.date() and live[3].hour == 8 and d <= ts[0]           # recorded on its own morning (never backdated)
    for c in rec.calls:
        if c[0] in ("fit-models", "calibrate", "mature-calibration", "mature", "recheck", "interim", "verify-chain"):
            assert c[3] is None                                                      # the real clock for everything but go-live and decide


def test_a_decision_one_minute_before_its_deadline_is_written_not_missed(tmp_path):
    w = A.make_world(tmp_path)
    T, nxt = A.T, A.NEXT
    log = fl.ForwardLog(tmp_path / "log", clock=R.at(nxt, "08:59"), commit="c0ffee")      # one minute before 09:00 IST on the next session
    block = fl.decide(T, log=log, provider=A.FakeProvider(), models=w["store"], calibration=w["cal"])
    assert block["kind"] == "decision"
    T2, nxt2 = pd.Timestamp("2027-01-15"), pd.Timestamp("2027-01-18")
    late = fl.ForwardLog(tmp_path / "log", clock=R.at(nxt2, "09:01"), commit="c0ffee")    # one minute after: MISSED
    with pytest.raises(fl.LateRefused):
        fl.decide(T2, log=late, provider=A.FakeProvider(last_price=T2), models=w["store"], calibration=w["cal"])
    assert A.after_go_live(late)[-1]["kind"] == "missed"


def test_the_chosen_weeks_cross_a_holiday_and_the_report_names_it(tmp_path, monkeypatch, real):
    code, rec = run(tmp_path, monkeypatch)
    sub = next((tmp_path / "base").iterdir())
    text = (sub / "rehearsal_report.md").read_text(encoding="utf-8")
    assert "2026-10-02" in text or "2026-09-14" in text
    assert "Holiday crossed: after" in text
    weeks, crosses = R.choose_weeks(CAL, "2026-09-01", "2026-10-31", 4)
    assert crosses and any(w[2] for w in weeks)
    ts = [w[0] for w in weeks]
    assert all(fl._week_key(b) != fl._week_key(a) for a, b in zip(ts, ts[1:])) and len(weeks) == 4          # consecutive week ends


def test_with_no_holiday_in_the_window_the_report_says_the_requirement_is_not_met(tmp_path, monkeypatch, real):
    plain = pd.bdate_range("2026-01-01", "2026-12-11")
    monkeypatch.setattr(StubProvider, "sessions", lambda self, upto=None: plain)
    code, rec = run(tmp_path, monkeypatch)
    sub = next((tmp_path / "base").iterdir())
    assert "NONE of the chosen weeks crosses a holiday" in (sub / "rehearsal_report.md").read_text(encoding="utf-8")


# ---------------------------------------------------------------------------------------------------------------- the report
def test_the_report_lists_every_step_with_an_exit_code_and_ram(tmp_path, monkeypatch, real):
    code, rec = run(tmp_path, monkeypatch)
    text = next((tmp_path / "base").iterdir()).joinpath("rehearsal_report.md").read_text(encoding="utf-8")
    assert code == 0 and "All steps ran and exited 0." in text
    for name in ("fit-models", "calibrate", "mature-calibration", "go-live", "decide 2026", "mature", "recheck", "interim", "verify-chain"):
        assert f"| {name}" in text or f"| {name} " in text, name
    assert "peak RSS MB" in text and "wall s" in text and "2027 integrity hash" in text and "Determinism" in text


def test_a_failing_step_stops_the_run_and_the_report_says_so(tmp_path, monkeypatch, real):
    code, rec = run(tmp_path, monkeypatch, rec=Recorder(fail_on="go-live", code=2))
    assert code == 1 and [c[0] for c in rec.calls] == ["fit-models", "calibrate", "mature-calibration", "go-live"]
    text = next((tmp_path / "base").iterdir()).joinpath("rehearsal_report.md").read_text(encoding="utf-8")
    assert "STOPPED at step 4 (go-live: exit code 2)" in text and "later steps did not run" in text
    assert "| 4 | go-live | 2 |" in text and "| 5 | decide" not in text


def test_a_missed_decide_is_a_failed_step(tmp_path, monkeypatch, real):
    code, rec = run(tmp_path, monkeypatch, rec=Recorder(fail_on="decide", code=3))
    assert code == 1 and [c[0] for c in rec.calls][-1] == "decide" and len([c for c in rec.calls if c[0] == "decide"]) == 1


def test_a_crash_inside_a_step_is_a_failed_step_with_the_message(tmp_path, monkeypatch, real):
    def boom(argv, **kw):
        raise RuntimeError("out of memory in the fit")
    monkeypatch.setattr(R.rfl, "main", boom)
    code = R.main(["--out-base", str(tmp_path / "base")], provider_factory=StubProvider, now=datetime(2026, 12, 11, 10, 0, 0), m4_rows=lambda T, h: None)
    text = next((tmp_path / "base").iterdir()).joinpath("rehearsal_report.md").read_text(encoding="utf-8")
    assert code == 1 and "out of memory in the fit" in text and "STOPPED at step 1 (fit-models: exit code 99)" in text


def test_the_weeks_section_reads_the_log_and_compares_with_m4(tmp_path, monkeypatch, real):
    """A real (fake-data) log in the subfolder: rows per horizon, M4's own rows, publications and matured outcomes appear per week."""
    sub = tmp_path / "base" / "x"
    sub.mkdir(parents=True)
    log = fl.ForwardLog(sub, clock=A.Clock("2027-01-09 12:00:00"), commit="c0ffee")
    A.add_week(log, "2027-01-08", "2027-01-11")
    weeks = [(pd.Timestamp("2027-01-08"), pd.Timestamp("2027-01-11"), [])]
    lines = R.week_section(sub, weeks, StubProvider(), lambda T, h: 6 if h == 20 else None)
    text = "\n".join(lines)
    assert "### 2027-01-08" in text and "next session 2027-01-11, deadline 2027-01-11T09:00:00+05:30" in text
    assert "inputs_fresh: True" in text and "h20:" in text and "M4's own scored rows for 2027-01-08: 6 (run 1)" in text
    assert "none on file" in text and "publications" in text and "matured outcome rows: none yet" in text
    assert "equal symbol count" in text
