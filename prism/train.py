"""PRISM pretraining loop for one fold (PRISM_PREREG 1.2, 3, 5). Not run for real in P2: only tests and a smoke run.

Determinism: seed drives initialisation, the epoch order (a generator per (seed, epoch)), and the masks (one numpy
generator whose state is checkpointed). Dropout uses the torch generator, whose state is checkpointed too, so a resume
continues to the identical result.
"""
from __future__ import annotations

import hashlib
import json
import math
import time
from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path

import numpy as np
import torch

from prism import lineage, normalise, windows
from prism.model import PrismEncoder

BATCH = 512
FIRST_FOLD_LR = 3e-4
LATER_FOLD_LR = 1e-4
WARMUP_FRAC = 0.05
WEIGHT_DECAY = 0.05
BETAS = (0.9, 0.95)
CLIP_NORM = 1.0
FIRST_FOLD_EPOCHS = 10
LATER_FOLD_EPOCHS = 5

# Owner's pretraining conditions (2026-12-16, 11:05) for a REAL fold; the smoke does not use them.
CKPT_EVERY_MIN = 30.0                 # checkpoint by wall clock at least this often, as well as per epoch (resumable)
LOG_EVERY_MIN = 15.0                  # throughput and memory to the job log and MLflow at least this often
WATCHDOG_MIN = 60.0                   # mean throughput over the last 60 minutes ...
MIN_WINDOWS_PER_S = 848.0             # ... below 60% of the 1,413 windows/s smoke figure: checkpoint, log PAUSED-THROUGHPUT, stop
EXIT_PAUSED_THROUGHPUT = 75           # exit code of scripts/prism_pretrain.py when the watchdog stops a run; --resume continues it


@dataclass
class Monitor:
    """Wall-clock duties of a real fold. Not part of FoldConfig: it must not change config_hash, so a resume stays valid."""
    ckpt_every_min: float = CKPT_EVERY_MIN
    log_every_min: float = LOG_EVERY_MIN
    watchdog_min: float = WATCHDOG_MIN
    min_windows_per_s: float = MIN_WINDOWS_PER_S
    clock: object = time.monotonic          # injectable in tests


@dataclass
class FoldConfig:
    fold: int
    cutoff: date
    first_fold: bool
    seed: int = 0
    batch: int = BATCH
    epochs: int | None = None                 # None: the pre-registered 10 / 5
    max_steps: int | None = None              # smoke only
    max_minutes: float | None = None          # smoke only
    ckpt_every_steps: int | None = None       # smoke: also checkpoint every N steps
    peak_lr: float | None = None

    def n_epochs(self) -> int:
        return self.epochs if self.epochs is not None else (FIRST_FOLD_EPOCHS if self.first_fold else LATER_FOLD_EPOCHS)

    def lr_peak(self) -> float:
        return self.peak_lr if self.peak_lr is not None else (FIRST_FOLD_LR if self.first_fold else LATER_FOLD_LR)

    def config_hash(self) -> str:
        d = asdict(self)
        d["cutoff"] = self.cutoff.isoformat()
        return hashlib.sha256(json.dumps(d, sort_keys=True).encode()).hexdigest()


def lr_at(step: int, total_steps: int, peak: float) -> float:
    """Linear warm-up over 5% of the steps, then cosine to 0."""
    warm = max(1, int(round(WARMUP_FRAC * total_steps)))
    if step < warm:
        return peak * (step + 1) / warm
    prog = (step - warm) / max(1, total_steps - warm)
    return peak * 0.5 * (1.0 + math.cos(math.pi * min(1.0, prog)))


def assert_before_cutoff(index: windows.WindowIndex, cutoff: date) -> date | None:
    """N14 guard: every window fed ends strictly before the cutoff. Returns the latest window end fed."""
    if len(index) == 0:
        return None
    last = index.end_date.max()
    if not last < np.datetime64(cutoff, "D"):
        raise AssertionError(f"a window ending {last} is not before the cutoff {cutoff}")
    return date.fromisoformat(str(last))


def masked_mse(pred: torch.Tensor, target: torch.Tensor, loss_mask: torch.Tensor) -> torch.Tensor:
    """Mean squared error over the masked, non-missing entries of the 5 values (the flag column is never a target)."""
    err = (pred[..., :5].float() - target[..., :5].float()) ** 2
    keep = loss_mask.bool()
    return torch.where(keep, err, torch.zeros_like(err)).sum() / keep.sum().clamp_min(1).to(err.dtype)    # a NaN or huge unmasked target never reaches the sum


def make_batch(series_list, index: windows.WindowIndex, rows: np.ndarray, rng: np.random.Generator):
    """Gather, mask (a fresh 20-of-50 per window) and normalise one batch. Returns tensors on the CPU."""
    xs, losses, masks = [], [], []
    for r in rows:
        s = series_list[index.series_id[r]]
        e = int(index.end[r])
        w = s.values[e - windows.WINDOW + 1:e + 1].astype(np.float32)
        m = normalise.draw_mask(rng)
        x, loss = normalise.normalise_window(w, m)
        xs.append(x), losses.append(loss), masks.append(m)
    return (torch.from_numpy(np.stack(xs)), torch.from_numpy(np.stack(losses)), torch.from_numpy(np.stack(masks)))


def epoch_order(n: int, seed: int, epoch: int) -> np.ndarray:
    return np.random.default_rng([seed, epoch]).permutation(n)


def _rng_state(mask_rng: np.random.Generator) -> dict:
    return {"torch": torch.get_rng_state(), "cuda": torch.cuda.get_rng_state_all() if torch.cuda.is_available() else None,
            "numpy": mask_rng.bit_generator.state}


def save_checkpoint(path: Path, model, opt, scaler, step: int, mask_rng, cfg: FoldConfig, n_windows: int) -> None:
    tmp = Path(str(path) + ".tmp")
    torch.save({"model": model.state_dict(), "opt": opt.state_dict(), "scaler": scaler.state_dict(), "step": step,
                "rng": _rng_state(mask_rng), "config_hash": cfg.config_hash(), "n_windows": int(n_windows)}, tmp)
    tmp.replace(path)


def load_checkpoint(path: Path, model, opt, scaler, mask_rng, cfg: FoldConfig, n_windows: int) -> int:
    ck = torch.load(path, map_location="cpu", weights_only=True)
    if ck["config_hash"] != cfg.config_hash():
        raise RuntimeError("checkpoint belongs to a different fold configuration")
    if ck.get("n_windows") != int(n_windows):
        raise RuntimeError(f"checkpoint was written for a different window index ({ck.get('n_windows')} windows, now {n_windows})")
    model.load_state_dict(ck["model"])
    opt.load_state_dict(ck["opt"])
    scaler.load_state_dict(ck["scaler"])
    torch.set_rng_state(ck["rng"]["torch"])
    if ck["rng"]["cuda"] is not None and torch.cuda.is_available():
        torch.cuda.set_rng_state_all(ck["rng"]["cuda"])
    mask_rng.bit_generator.state = ck["rng"]["numpy"]
    return int(ck["step"])


@dataclass
class RunResult:
    steps: int = 0
    windows_seen: int = 0
    seconds: float = 0.0
    loss_first: float | None = None
    loss_last: float | None = None
    max_window_end: date | None = None
    eligible_count: int = 0
    weights_path: Path | None = None
    manifest_path: Path | None = None
    peak_alloc_mib: float = 0.0
    peak_reserved_mib: float = 0.0
    batch_used: int = 0
    paused: bool = False                      # the throughput watchdog stopped the run (checkpoint written; --resume continues)
    log: list = field(default_factory=list)


def train_fold(series_list, index: windows.WindowIndex, cfg: FoldConfig, out_dir: Path, *, parent_weights: Path | None = None,
               parent_manifest: Path | None = None, input_files=(), code_commit: str = "unknown", device: str = "cpu",
               tracker=None, logger=None, log_every: int = 50, resume: bool = False, stop_after_steps: int | None = None,
               monitor: Monitor | None = None) -> RunResult:
    """Train one fold on `index` (already restricted to eligible windows and including any replay). Everything is
    written under out_dir. `stop_after_steps` stops early after a checkpoint (used by the resume test)."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    result = RunResult(batch_used=cfg.batch)
    result.max_window_end = assert_before_cutoff(index, cfg.cutoff)
    result.eligible_count = len(index)
    if len(index) == 0:
        raise ValueError("no eligible windows")
    torch.manual_seed(cfg.seed)
    model = PrismEncoder().to(device)
    if parent_weights is not None:                          # warm start: model weights only, optimiser state is NOT carried
        model.load_state_dict(torch.load(parent_weights, map_location=device, weights_only=True))
    opt = torch.optim.AdamW(model.parameters(), lr=cfg.lr_peak(), betas=BETAS, weight_decay=WEIGHT_DECAY)
    use_amp = device.startswith("cuda")
    scaler = torch.amp.GradScaler(device="cuda", enabled=use_amp)
    mask_rng = np.random.default_rng([cfg.seed, 1_000_003])
    steps_per_epoch = max(1, -(-len(index) // cfg.batch))      # ceil: the last batch of an epoch is smaller, no window is dropped (VERIFIER finding 2)
    epochs = cfg.n_epochs()
    total = steps_per_epoch * epochs
    if cfg.max_steps is not None:
        total = min(total, cfg.max_steps)
    ckpt = out_dir / "checkpoint.pt"
    step = 0
    if resume and ckpt.exists():
        step = load_checkpoint(ckpt, model, opt, scaler, mask_rng, cfg, len(index))
    t0 = time.time()
    win_seen = 0
    if monitor is not None:
        m_start = last_ckpt = last_log = monitor.clock()
        log_win = 0
        samples = deque([(m_start, 0)])
    model.train()
    for ep in range(step // steps_per_epoch, epochs):
        order = epoch_order(len(index), cfg.seed, ep)
        for b in range(step - ep * steps_per_epoch, steps_per_epoch):
            if step >= total:
                break
            rows = order[b * cfg.batch:(b + 1) * cfg.batch]
            x, loss_mask, mask = make_batch(series_list, index, rows, mask_rng)
            x, loss_mask, mask = x.to(device), loss_mask.to(device), mask.to(device)
            lr = lr_at(step, total, cfg.lr_peak())
            for g in opt.param_groups:
                g["lr"] = lr
            with torch.autocast(device_type="cuda", dtype=torch.float16, enabled=use_amp):
                pred = model(x, mask)
            loss = masked_mse(pred, x, loss_mask)
            opt.zero_grad(set_to_none=True)
            scaler.scale(loss).backward()
            scaler.unscale_(opt)
            torch.nn.utils.clip_grad_norm_(model.parameters(), CLIP_NORM)
            scaler.step(opt)
            scaler.update()
            step += 1
            win_seen += len(rows)
            lv = float(loss.detach())
            if result.loss_first is None:
                result.loss_first = lv
            result.loss_last = lv
            if use_amp:
                result.peak_alloc_mib = torch.cuda.max_memory_allocated() / 2**20
                result.peak_reserved_mib = torch.cuda.max_memory_reserved() / 2**20
            if step % log_every == 0 or step == total:
                rec = {"step": step, "loss": lv, "lr": lr, "windows_per_s": win_seen / max(1e-9, time.time() - t0),
                       "peak_alloc_mib": result.peak_alloc_mib, "peak_reserved_mib": result.peak_reserved_mib}
                result.log.append(rec)
                if logger is not None:
                    logger.info("prism step {step} loss {loss:.5f} lr {lr:.2e} {windows_per_s:.0f} windows/s "
                                "alloc {peak_alloc_mib:.0f} MiB reserved {peak_reserved_mib:.0f} MiB", **rec)
                if tracker is not None:
                    tracker.log({k: v for k, v in rec.items() if k != "step"}, step)
            if monitor is not None:
                now = monitor.clock()
                samples.append((now, win_seen))
                horizon = now - monitor.watchdog_min * 60
                while len(samples) > 1 and samples[1][0] <= horizon:
                    samples.popleft()                                         # samples[0] is the latest one at or before the horizon
                if now - last_ckpt >= monitor.ckpt_every_min * 60:
                    save_checkpoint(ckpt, model, opt, scaler, step, mask_rng, cfg, len(index))
                    last_ckpt = now
                if now - last_log >= monitor.log_every_min * 60:
                    rec = {"windows_per_s": (win_seen - log_win) / max(1e-9, now - last_log), "peak_alloc_mib": result.peak_alloc_mib,
                           "peak_reserved_mib": result.peak_reserved_mib}
                    result.log.append({"step": step, **rec, "wall_clock": True})
                    if logger is not None:
                        logger.info("prism wall-clock log step {} {:.0f} windows/s alloc {:.0f} MiB reserved {:.0f} MiB", step, rec["windows_per_s"],
                                    rec["peak_alloc_mib"], rec["peak_reserved_mib"])
                    if tracker is not None:
                        tracker.log(rec, step)
                    last_log, log_win = now, win_seen
                t_a, w_a = samples[0]
                if now - m_start >= monitor.watchdog_min * 60 and now > t_a:
                    mean_wps = (win_seen - w_a) / (now - t_a)
                    if mean_wps < monitor.min_windows_per_s:
                        save_checkpoint(ckpt, model, opt, scaler, step, mask_rng, cfg, len(index))
                        if logger is not None:
                            logger.error("PAUSED-THROUGHPUT: mean {:.1f} windows/s over the last {:.0f} min is below {:.0f}; checkpoint written at step {}; "
                                         "exit code {}; --resume continues", mean_wps, (now - t_a) / 60, monitor.min_windows_per_s, step, EXIT_PAUSED_THROUGHPUT)
                        result.paused = True
                        result.steps, result.windows_seen, result.seconds = step, win_seen, time.time() - t0
                        return result
            end_of_epoch = (b + 1 == steps_per_epoch)
            if end_of_epoch or (cfg.ckpt_every_steps and step % cfg.ckpt_every_steps == 0):
                save_checkpoint(ckpt, model, opt, scaler, step, mask_rng, cfg, len(index))
            if stop_after_steps is not None and step >= stop_after_steps:
                save_checkpoint(ckpt, model, opt, scaler, step, mask_rng, cfg, len(index))
                result.steps, result.windows_seen, result.seconds = step, win_seen, time.time() - t0
                return result
            if cfg.max_minutes is not None and (time.time() - t0) > cfg.max_minutes * 60:
                total = step
                break
        if step >= total:
            break
    result.steps, result.windows_seen, result.seconds = step, win_seen, time.time() - t0
    save_checkpoint(ckpt, model, opt, scaler, step, mask_rng, cfg, len(index))       # the final state, so --resume has something to continue from
    weights = out_dir / f"prism_fold{cfg.fold}.pt"
    torch.save(model.state_dict(), weights)
    result.weights_path = weights
    result.manifest_path = lineage.write_manifest(
        weights_path=weights, fold=cfg.fold, cutoff=cfg.cutoff, parent_manifest=parent_manifest, input_files=list(input_files),
        eligible_count=result.eligible_count, max_window_end=result.max_window_end, code_commit=code_commit,
        config_hash=cfg.config_hash(), seed=cfg.seed)
    return result
