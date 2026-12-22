"""Resource and co-residence gates (L1 item 8): refuse when another job is running (a PRISM training job or a data job; the one-job-at-a-time rule),
when free RAM is under 3 GB, or, for the real backend, when free VRAM is under 3.2 GB. A real training or extraction run is also not started between
20:30 and 23:00 IST, and an extraction already going stops between items then, or when another job starts (pause_reason)."""
from __future__ import annotations

from datetime import time

from data.ist_clock import IST, now_ist

MIN_FREE_RAM_GB = 3.0
MIN_FREE_VRAM_GB = 3.2
OWN_JOB_NAMES = frozenset({"llm_extract"})
NO_GPU_FROM, NO_GPU_UNTIL = time(20, 30), time(23, 0)      # IST: kept free for the daily refresh and the forward log


class GateRefused(RuntimeError):
    pass


def running_jobs(ignore=OWN_JOB_NAMES) -> list[str]:
    """Names of jobs `run_job.py status` reports as starting or running (this job's own entry excluded)."""
    from scripts import run_job
    out = []
    for name in run_job.load_jobs():
        if name in ignore:
            continue
        st = run_job.refresh(name)
        if st and st.get("state") in {"starting", "running"}:
            out.append(name)
    return out


def free_ram_gb() -> float:
    import psutil
    return psutil.virtual_memory().available / 2 ** 30


def free_vram_gb() -> float | None:
    try:
        import torch
        if not torch.cuda.is_available():
            return None
        free, _ = torch.cuda.mem_get_info()
        return free / 2 ** 30
    except Exception:                                      # noqa: BLE001 - no usable GPU reading: the gate then refuses
        return None


def pause_reason(*, now=now_ist, jobs=running_jobs) -> str | None:
    """Why a run already going must stop before its next item, or None."""
    if NO_GPU_FROM <= now().astimezone(IST).time() < NO_GPU_UNTIL:
        return f"inside {NO_GPU_FROM:%H:%M}-{NO_GPU_UNTIL:%H:%M} IST the GPU is kept free"
    busy = jobs()
    return f"another job is running: {', '.join(sorted(busy))}" if busy else None


def check_gates(*, real_backend: bool, real_training: bool = False, jobs=running_jobs, ram=free_ram_gb, vram=free_vram_gb, now=now_ist) -> None:
    if real_training and NO_GPU_FROM <= now().astimezone(IST).time() < NO_GPU_UNTIL:      # a run already going is not stopped here
        raise GateRefused(f"no real training run (or other GPU run) starts between {NO_GPU_FROM:%H:%M} and {NO_GPU_UNTIL:%H:%M} IST")
    busy = jobs()
    if busy:
        raise GateRefused(f"another job is running: {', '.join(sorted(busy))} (no extraction beside a PRISM training or data job)")
    free = ram()
    if free < MIN_FREE_RAM_GB:
        raise GateRefused(f"free RAM {free:.1f} GB is under {MIN_FREE_RAM_GB} GB")
    if real_backend:
        v = vram()
        if v is None or v < MIN_FREE_VRAM_GB:
            raise GateRefused(f"free VRAM {'unknown' if v is None else f'{v:.1f} GB'} is under {MIN_FREE_VRAM_GB} GB")
