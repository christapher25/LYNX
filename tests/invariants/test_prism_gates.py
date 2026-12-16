"""R27-P2: PRISM gates (data job, GPU, RAM) and the mlflow refusal. No torch needed: these run in CI."""
from __future__ import annotations

import sys

import pytest

from prism import gates, tracking

# ---- gates and mlflow -------------------------------------------------------------------------------------
OK = dict(job_state=lambda n: "succeeded", gpu_other_mb=lambda: 0.0, free_ram_gb=lambda: 8.0)


def test_gates_pass_when_everything_is_clear():
    gates.check_gates(**OK)


@pytest.mark.parametrize("name", ["data_refresh", "data_refresh_daily"])
def test_gate_refuses_while_a_data_job_runs(name):
    with pytest.raises(gates.GateRefusal, match=name):
        gates.check_gates(**{**OK, "job_state": lambda n: "running" if n == name else None})


def test_gate_refuses_when_another_process_holds_the_gpu():
    with pytest.raises(gates.GateRefusal, match="GPU"):
        gates.check_gates(**{**OK, "gpu_other_mb": lambda: 900.0})


def test_gate_refuses_on_low_ram_and_skips_the_gpu_check_when_asked():
    with pytest.raises(gates.GateRefusal, match="RAM"):
        gates.check_gates(**{**OK, "free_ram_gb": lambda: 2.0})
    gates.check_gates(**{**OK, "gpu_other_mb": lambda: 9999.0}, need_gpu=False)


def test_the_run_refuses_without_mlflow(monkeypatch):
    monkeypatch.setitem(sys.modules, "mlflow", None)       # makes `import mlflow` raise ImportError
    with pytest.raises(RuntimeError, match="mlflow"):
        tracking.require_mlflow()
