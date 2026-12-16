"""R27-P2 round 2 TESTER: the gates need no torch, so these run in CI. Boundaries, the real nvidia-smi parser on canned output, and the job-state probe."""
from __future__ import annotations

import os
import subprocess
import sys
import types

import pytest

from prism import gates

OK = dict(job_state=lambda n: None, gpu_other_mb=lambda: 0.0, free_ram_gb=lambda: 8.0)


def test_boundaries_exactly_at_the_limits_pass_and_just_over_refuse():
    gates.check_gates(**{**OK, "gpu_other_mb": lambda: 512.0, "free_ram_gb": lambda: 3.0})
    with pytest.raises(gates.GateRefusal):
        gates.check_gates(**{**OK, "gpu_other_mb": lambda: 512.1})
    with pytest.raises(gates.GateRefusal):
        gates.check_gates(**{**OK, "free_ram_gb": lambda: 2.99})


@pytest.mark.parametrize("state", ["running", "starting"])
@pytest.mark.parametrize("name", ["data_refresh", "data_refresh_daily"])
def test_either_data_job_running_or_starting_refuses(name, state):
    with pytest.raises(gates.GateRefusal):
        gates.check_gates(**{**OK, "job_state": lambda n: state if n == name else None})


@pytest.mark.parametrize("state", ["succeeded", "failed", "died", None])
def test_a_finished_or_unknown_data_job_does_not_refuse(state):
    gates.check_gates(**{**OK, "job_state": lambda n: state})


def _smi(monkeypatch, apps, used="0"):
    calls = []

    def run(cmd, **kw):
        calls.append(cmd)
        out = apps if any("compute-apps" in c for c in cmd) else used
        return types.SimpleNamespace(stdout=out)
    monkeypatch.setattr(gates.subprocess, "run", run)
    return calls


def test_per_process_memory_is_summed_and_our_own_pid_is_left_out(monkeypatch):
    _smi(monkeypatch, f"{os.getpid()}, 900\n4242, 100\n4343, 50\n")
    assert gates._gpu_other_mb() == 150.0


def test_na_per_process_memory_falls_back_to_the_whole_gpu_figure(monkeypatch):
    calls = _smi(monkeypatch, "4242, [N/A]\n", used="1234\n")
    assert gates._gpu_other_mb() == 1234.0 and len(calls) == 2


def test_no_compute_apps_means_zero(monkeypatch):
    _smi(monkeypatch, "")
    assert gates._gpu_other_mb() == 0.0


def test_a_missing_nvidia_smi_is_an_error_not_a_pass(monkeypatch):
    def boom(*a, **k):
        raise FileNotFoundError("nvidia-smi")
    monkeypatch.setattr(gates.subprocess, "run", boom)
    with pytest.raises(FileNotFoundError):
        gates.check_gates(**{**OK, "gpu_other_mb": gates._gpu_other_mb})
    gates.check_gates(**{**OK, "gpu_other_mb": gates._gpu_other_mb}, need_gpu=False)         # a CPU run never asks


def test_a_failing_nvidia_smi_is_an_error_not_a_pass(monkeypatch):
    def fail(*a, **k):
        raise subprocess.CalledProcessError(9, "nvidia-smi")
    monkeypatch.setattr(gates.subprocess, "run", fail)
    with pytest.raises(subprocess.CalledProcessError):
        gates._gpu_other_mb()


def test_the_job_state_probe_reads_only_and_leaves_sys_path_as_it_found_it(monkeypatch):
    seen = {}
    fake = types.ModuleType("run_job")
    fake.read_state = lambda name: seen.setdefault(name, {"state": "running"} if name == "data_refresh" else None)
    monkeypatch.setitem(sys.modules, "run_job", fake)
    before = list(sys.path)
    assert gates._job_state("data_refresh") == "running" and gates._job_state("data_refresh_daily") is None
    assert sys.path == before


def test_a_job_state_probe_that_raises_still_restores_sys_path(monkeypatch):
    fake = types.ModuleType("run_job")

    def bad(name):
        raise OSError("state file unreadable")
    fake.read_state = bad
    monkeypatch.setitem(sys.modules, "run_job", fake)
    before = list(sys.path)
    with pytest.raises(OSError):
        gates._job_state("data_refresh")
    assert sys.path == before


def test_nvidia_smi_is_run_with_check_and_a_timeout(monkeypatch):
    seen = []

    def run(cmd, **kw):
        seen.append(kw)
        return types.SimpleNamespace(stdout="")
    monkeypatch.setattr(gates.subprocess, "run", run)
    gates._gpu_other_mb()
    assert seen and all(k.get("check") is True and k.get("timeout") for k in seen)
