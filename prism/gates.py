"""GPU, RAM and job gates (PRISM_PREREG 5). Each check takes an injectable probe so tests need no GPU or job state."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

MIN_FREE_RAM_GB = 3.0
GPU_OTHER_MAX_MB = 512
DATA_JOBS = ("data_refresh", "data_refresh_daily")


class GateRefusal(RuntimeError):
    pass


def _job_state(name: str) -> str | None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    try:
        import run_job
        st = run_job.read_state(name)          # read only: never rewrites a job state
    finally:
        sys.path.pop(0)
    return None if not st else st.get("state")


def _gpu_other_mb() -> float:
    """GPU memory held by other processes, in MB. Windows (WDDM) drivers report per-process memory as [N/A]; then the
    whole-GPU `memory.used` is used instead. This gate runs before this process creates its CUDA context, so that figure
    contains no memory of ours."""
    import os
    run = lambda q: subprocess.run(["nvidia-smi", *q, "--format=csv,noheader,nounits"], capture_output=True, text=True,
                                   timeout=30, check=True).stdout
    total, na = 0.0, False
    for line in run(["--query-compute-apps=pid,used_memory"]).strip().splitlines():
        pid, mb = (x.strip() for x in line.split(","))
        if int(pid) == os.getpid():
            continue
        try:
            total += float(mb)
        except ValueError:
            na = True
    if na:
        return float(run(["--query-gpu=memory.used"]).strip().splitlines()[0])
    return total


def _free_ram_gb() -> float:
    import psutil
    return psutil.virtual_memory().available / 2**30


def check_gates(*, job_state=_job_state, gpu_other_mb=_gpu_other_mb, free_ram_gb=_free_ram_gb, need_gpu: bool = True) -> None:
    for name in DATA_JOBS:
        if job_state(name) in {"starting", "running"}:
            raise GateRefusal(f"refusing: data job {name} is running")
    if need_gpu:
        other = gpu_other_mb()
        if other > GPU_OTHER_MAX_MB:
            raise GateRefusal(f"refusing: another process holds {other:.0f} MB of GPU memory (limit {GPU_OTHER_MAX_MB})")
    ram = free_ram_gb()
    if ram < MIN_FREE_RAM_GB:
        raise GateRefusal(f"refusing: only {ram:.1f} GB RAM free (need {MIN_FREE_RAM_GB})")
