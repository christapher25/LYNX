"""TZ-1 TESTER: edges of the IST clock, the no-GPU window through the real script, job-state compatibility and the local-clock checker."""
import importlib.util
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from data import ist_clock

_spec = importlib.util.spec_from_file_location("tz1_checker", Path(__file__).parent / "invariants" / "test_tz1_no_local_clock.py")
checker = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(checker)


def at(monkeypatch, *utc):
    monkeypatch.setattr(ist_clock, "_utcnow", lambda: datetime(*utc, tzinfo=timezone.utc))


@pytest.mark.parametrize("utc, today", [((2026, 12, 22, 18, 29, 59), date(2026, 12, 22)), ((2026, 12, 22, 18, 30, 0), date(2026, 12, 23)),
                                        ((2028, 2, 28, 18, 30, 0), date(2028, 2, 29))])
def test_the_date_turns_at_ist_midnight(monkeypatch, utc, today):
    at(monkeypatch, *utc)
    assert ist_clock.today_ist() == today


@pytest.mark.parametrize("utc, refused", [((2027, 1, 8, 14, 59, 59), False), ((2027, 1, 8, 15, 0, 0), True),
                                          ((2027, 1, 8, 17, 29, 59), True), ((2027, 1, 8, 17, 30, 0), False)])
def test_the_gate_reads_the_ist_clock_by_default(monkeypatch, utc, refused):
    pytest.importorskip("psutil")
    from prism import gates
    at(monkeypatch, *utc)
    kw = dict(job_state=lambda n: None, gpu_other_mb=lambda: 0.0, free_ram_gb=lambda: 16.0, real_fold=True)
    if refused:
        with pytest.raises(gates.GateRefusal):
            gates.check_gates(**kw)
    else:
        gates.check_gates(**kw)


@pytest.mark.parametrize("extra", [[], ["--resume"]])
def test_a_real_fold_started_or_resumed_inside_the_window_is_refused_and_creates_nothing(monkeypatch, tmp_path, extra):
    pytest.importorskip("torch")
    from prism import gates
    from scripts import prism_pretrain as pp
    at(monkeypatch, 2027, 1, 8, 15, 30)                                   # 21:00 IST
    monkeypatch.setattr(pp.tracking, "require_mlflow", lambda: None)
    out = tmp_path / "out"
    with pytest.raises(gates.GateRefusal, match="20:30"):
        pp.main(["--fold", "2015", "--i-am-lead", "--device", "cpu", "--out-root", str(out), *extra])
    assert not out.exists()


def test_an_ist_run_folder_sorts_after_a_us_central_name_made_at_the_same_instant_over_new_year(monkeypatch):
    pytest.importorskip("torch")
    from scripts import prism_pretrain as pp
    at(monkeypatch, 2026, 12, 31, 20, 0)
    assert pp.run_folder_name() == "20270101_013000" > "20261231_140000"


def test_a_dead_job_with_old_naive_stamps_is_settled_with_an_ist_end(monkeypatch, tmp_path):
    from scripts import run_job as rj
    monkeypatch.setattr(rj, "STATE_DIR", tmp_path)
    monkeypatch.setattr(rj, "pid_alive", lambda pid: False)
    at(monkeypatch, 2026, 12, 22, 5, 43)
    rj.state_path("old").write_text(json.dumps({"name": "old", "run_id": "r", "state": "running", "started_at": "2026-12-21T23:00:00"}), encoding="utf-8")
    st = rj.refresh("old")
    assert st["state"] == "died" and st["started_at"] == "2026-12-21T23:00:00" and st["ended_at"] == "2026-12-22T11:13:00+05:30"


def test_the_helper_is_a_fixed_offset():
    assert ist_clock.IST.utcoffset(None) == timedelta(hours=5, minutes=30)


_F1 = pytest.mark.xfail(strict=True, reason="TZ-1 TESTER F1: forms the AST checker does not see")


@pytest.mark.parametrize("source", [
    "pd.Timestamp('now')", "pd.Timestamp('today')", pytest.param("pd.to_datetime('today')", marks=_F1), pytest.param("np.datetime64('today')", marks=_F1),
    "date.fromtimestamp(0)", "from datetime import datetime as dt\ndt.now()", "from datetime import date as D\nD.today()",
    pytest.param("from time import localtime\nlocaltime()", marks=_F1), pytest.param("time.localtime(None)", marks=_F1),
])
def test_the_checker_catches_other_spellings_of_a_local_read(source):
    assert checker.local_clock_reads(source), source


def test_an_injected_clock_in_us_central_is_converted_before_the_window_is_applied():
    pytest.importorskip("psutil")
    from prism import gates
    central = timezone(timedelta(hours=-6))
    with pytest.raises(gates.GateRefusal):                               # 09:00 Central is 20:30 IST
        gates.check_gates(job_state=lambda n: None, gpu_other_mb=lambda: 0.0, free_ram_gb=lambda: 16.0, real_fold=True,
                          now=lambda: datetime(2027, 1, 8, 9, 0, tzinfo=central))
