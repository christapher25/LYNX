"""R26d: scripts/run_job.py records the job's own exit code in an exit file (written by the bootstrap child), and a state whose wrapper is
gone is settled from that file when it belongs to the same run."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from scripts import run_job as rj

ROOT = Path(rj.__file__).resolve().parents[1]
RUN = "20261213_220001"


@pytest.fixture
def state_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(rj, "STATE_DIR", tmp_path)
    return tmp_path


def run_boot(tmp_path, body, run_id=RUN, name="jobx"):
    script = tmp_path / "job_script.py"
    script.write_text(body, encoding="utf-8")
    exit_file = tmp_path / f"{name}.exit.json"
    env = dict(os.environ, LYNX_JOB_EXIT_FILE=str(exit_file), LYNX_JOB_RUN_ID=run_id)
    proc = subprocess.run(rj.child_command({"script": str(script)}, []), cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=120)
    return proc, exit_file


def test_the_exit_file_is_written_on_a_normal_exit(tmp_path):
    proc, f = run_boot(tmp_path, "x = 1\n")
    assert proc.returncode == 0
    data = json.loads(f.read_text(encoding="utf-8"))
    assert data["run_id"] == RUN and data["exit_code"] == 0 and data["ended_at"]
    assert not Path(str(f) + ".tmp").exists()                              # written through tmp + os.replace


def test_the_exit_file_is_written_on_sys_exit_124(tmp_path):
    proc, f = run_boot(tmp_path, "import sys\nsys.exit(124)\n")
    assert proc.returncode == 124
    assert json.loads(f.read_text(encoding="utf-8"))["exit_code"] == 124


def test_the_exit_file_is_written_on_an_exception_with_code_1(tmp_path):
    proc, f = run_boot(tmp_path, "raise RuntimeError('boom')\n")
    assert proc.returncode == 1
    assert json.loads(f.read_text(encoding="utf-8"))["exit_code"] == 1


def test_the_exit_file_is_written_on_sys_exit_with_a_message(tmp_path):
    proc, f = run_boot(tmp_path, "import sys\nsys.exit('refused')\n")
    assert proc.returncode == 1 and json.loads(f.read_text(encoding="utf-8"))["exit_code"] == 1


def test_no_exit_file_without_the_environment_variable(tmp_path):
    script = tmp_path / "s.py"
    script.write_text("x = 1\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k != "LYNX_JOB_EXIT_FILE"}
    subprocess.run(rj.child_command({"script": str(script)}, []), cwd=str(ROOT), env=env, capture_output=True, timeout=120)
    assert not list(tmp_path.glob("*.exit.json"))


# ---------------------------------------------------------------------------------------------------------------- settling
def lost_state(state_dir, name="jobx", run_id=RUN, state="running"):
    st = {"name": name, "run_id": run_id, "state": state, "wrapper_pid": 111, "job_pid": 222, "exit_code": None,
          "launched_epoch": 0, "err_log": str(state_dir / "none.err.log")}
    rj.write_state(name, st)
    return st


def write_exit(state_dir, name="jobx", run_id=RUN, code=124):
    (state_dir / f"{name}.exit.json").write_text(json.dumps({"run_id": run_id, "exit_code": code, "ended_at": "2026-12-14T02:01:44"}))


def gone(monkeypatch, alive=()):
    monkeypatch.setattr(rj, "pid_alive", lambda pid: pid in alive)


def test_a_dead_wrapper_and_job_with_a_matching_exit_file_settles_to_failed_with_the_real_code(state_dir, monkeypatch):
    lost_state(state_dir)
    write_exit(state_dir, code=124)
    gone(monkeypatch)
    st = rj.refresh("jobx")
    assert st["state"] == "failed" and st["exit_code"] == 124 and st["note"] == "settled from exit file; wrapper lost"
    assert rj.read_state("jobx")["state"] == "failed"                      # and it is stored
    assert "exit 124" in rj.one_line(st)


def test_exit_code_0_settles_to_succeeded(state_dir, monkeypatch):
    lost_state(state_dir)
    write_exit(state_dir, code=0)
    gone(monkeypatch)
    st = rj.refresh("jobx")
    assert st["state"] == "succeeded" and st["exit_code"] == 0


def test_an_exit_file_of_another_run_is_ignored_and_the_job_reads_died(state_dir, monkeypatch):
    lost_state(state_dir)
    write_exit(state_dir, run_id="20261201_000000", code=0)
    gone(monkeypatch)
    st = rj.refresh("jobx")
    assert st["state"] == "died" and st["exit_code"] is None


def test_no_exit_file_reads_died_as_before(state_dir, monkeypatch):
    lost_state(state_dir)
    gone(monkeypatch)
    assert rj.refresh("jobx")["state"] == "died"


def test_a_live_job_pid_stays_running_even_with_an_exit_file(state_dir, monkeypatch):
    lost_state(state_dir)
    write_exit(state_dir, code=0)
    gone(monkeypatch, alive=(222,))
    st = rj.refresh("jobx")
    assert st["state"] == "running" and st["note"] == "wrapper lost; job still running"


def test_a_live_wrapper_is_left_alone(state_dir, monkeypatch):
    lost_state(state_dir)
    write_exit(state_dir, code=0)
    gone(monkeypatch, alive=(111,))
    assert rj.refresh("jobx")["state"] == "running"


def test_a_garbled_exit_file_is_ignored(state_dir, monkeypatch):
    lost_state(state_dir)
    (state_dir / "jobx.exit.json").write_text("{not json")
    gone(monkeypatch)
    assert rj.refresh("jobx")["state"] == "died"


def test_status_and_wait_settle_through_refresh(state_dir, monkeypatch, capsys):
    lost_state(state_dir)
    write_exit(state_dir, code=124)
    gone(monkeypatch)
    ns = type("A", (), {"name": "jobx", "heartbeat_min": 10.0, "poll_sec": 0.01, "timeout_hours": 0.0})()
    assert rj.cmd_status(ns) == 0
    assert "failed" in capsys.readouterr().out
    lost_state(state_dir)
    assert rj.cmd_wait(ns) == 1 and "exit 124" in capsys.readouterr().out


def test_start_sees_a_settled_job_as_finished_not_running(state_dir, monkeypatch):
    jobs = {"jobx": {"module": "x", "max_hours": 1}}
    monkeypatch.setattr(rj, "load_jobs", lambda: jobs)
    lost_state(state_dir)
    write_exit(state_dir, code=124)
    gone(monkeypatch)
    popen = []
    monkeypatch.setattr(rj.subprocess, "Popen", lambda *a, **k: popen.append(a) or type("P", (), {"pid": 5})())
    monkeypatch.setattr(rj, "REPO", state_dir)
    assert rj.cmd_start(type("A", (), {"name": "jobx", "resume": False})()) == 0 and popen
