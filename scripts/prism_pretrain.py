"""R27-P2: PRISM pretraining of one fold, and a --smoke mode that measures speed and VRAM. LEAD runs it (main checkout,
through scripts/run_job.py). Writes only under config.PRISM_DIR (smoke: PRISM_DIR/smoke/<run_id>).

    python scripts/prism_pretrain.py --smoke [--max-steps 300] [--max-minutes 5] [--limit N]
    python scripts/prism_pretrain.py --fold 2016 --parent-dir <dir of the previous fold> --i-am-lead   (a real fold)

A real fold is refused without --i-am-lead: P2 delivers the loop and the smoke run, not pretraining.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np                                        # noqa: E402
import torch                                              # noqa: E402
from loguru import logger                                 # noqa: E402

import config                                             # noqa: E402
from prism import corpus, gates, tracking, train, windows  # noqa: E402

VRAM_CAP_GB = 3.2


def _commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=20,
                              cwd=Path(__file__).resolve().parents[1]).stdout.strip() or "unknown"
    except Exception:
        return "unknown"


def _load(limit):
    series, files = [], []
    nse = sorted(Path(config.ADJUSTED_PRICES_DIR).glob("*.parquet"))[: limit or None]
    series += corpus.load_nse(limit)
    files += nse
    series += corpus.load_indices(limit)
    files += sorted(Path(config.RAW_DATA_DIR, "indices").glob("*.parquet"))
    if config.SIGNALFORGE_OHLCV_DIR is not None:
        series += corpus.load_us(limit)
        files += sorted(Path(config.SIGNALFORGE_OHLCV_DIR).glob("*.csv"))[: limit or None]
    return series, files


def _is_oom(e: BaseException) -> bool:
    return isinstance(e, torch.cuda.OutOfMemoryError) or "out of memory" in str(e).lower()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--fold", type=int, default=2015)
    ap.add_argument("--parent-dir", type=Path, default=None)
    ap.add_argument("--max-steps", type=int, default=300)
    ap.add_argument("--max-minutes", type=float, default=5.0)
    ap.add_argument("--batch", type=int, default=train.BATCH)
    ap.add_argument("--limit", type=int, default=None, help="series per corpus (testing only)")
    ap.add_argument("--device", default="cuda" if torch.cuda.is_available() else "cpu")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--out-root", type=Path, default=None, help="override config.PRISM_DIR (worktree checks: never write under data/)")
    ap.add_argument("--mlflow-uri", default=None, help="override config.PRISM_MLFLOW_URI")
    ap.add_argument("--i-am-lead", action="store_true", help="required for a real (non-smoke) fold")
    ap.add_argument("--skip-gates", action="store_true", help="tests only")
    args = ap.parse_args(argv)
    if not args.smoke and not args.i_am_lead:
        print("refusing: a real fold is LEAD's; use --smoke, or pass --i-am-lead", file=sys.stderr)
        return 2
    tracking.require_mlflow()                             # refuses with a clear message when mlflow is missing
    on_gpu = args.device.startswith("cuda")
    if not args.skip_gates:
        gates.check_gates(need_gpu=on_gpu)
    if on_gpu:
        torch.cuda.set_per_process_memory_fraction(min(1.0, VRAM_CAP_GB * 2**30 / torch.cuda.get_device_properties(0).total_memory))
    from config import BHAVCOPY_DIR
    from data.trading_calendar import trading_sessions
    sessions = trading_sessions((BHAVCOPY_DIR,))
    fold = 2015 if args.smoke else args.fold
    cutoff = windows.fold_cutoff(fold, sessions)
    run_id = time.strftime("%Y%m%d_%H%M%S")
    out = Path(args.out_root or config.PRISM_DIR) / ("smoke" if args.smoke else f"fold{fold}") / run_id
    series, files = _load(args.limit)
    idx = windows.build_index(series)
    elig = windows.eligible(idx, cutoff)
    if not args.smoke and fold != 2015:
        prev = windows.fold_cutoff(fold - 1, sessions)
        rep = windows.replay(idx, prev, 0.2, 0)
        logger.info("replay: {} windows from before {}", len(rep), prev)
    logger.info("fold {} cutoff {} series {} eligible windows {}", fold, cutoff, len(series), len(elig))
    parent_w = parent_m = None
    if args.parent_dir is not None:
        parent_w = next(args.parent_dir.glob("prism_fold*.pt"))
        parent_m = Path(str(parent_w) + ".manifest.json")
    batch = args.batch
    while True:
        cfg = train.FoldConfig(fold=fold, cutoff=cutoff, first_fold=(fold == 2015), batch=batch,
                               max_steps=args.max_steps if args.smoke else None,
                               max_minutes=args.max_minutes if args.smoke else None,
                               ckpt_every_steps=100 if args.smoke else None)
        tr = tracking.Tracker(args.mlflow_uri or config.PRISM_MLFLOW_URI, "prism", f"{'smoke' if args.smoke else 'fold'}-{fold}-{run_id}",
                              {"fold": fold, "cutoff": cutoff, "batch": batch, "seed": cfg.seed, "device": args.device,
                               "config_hash": cfg.config_hash(), "commit": _commit()})
        try:
            res = train.train_fold(series, elig, cfg, out, parent_weights=parent_w, parent_manifest=parent_m, input_files=files,
                                   code_commit=_commit(), device=args.device, tracker=tr, logger=logger,
                                   log_every=50, resume=args.resume)
            tr.end({"manifest": str(res.manifest_path)})
            break
        except RuntimeError as e:
            tr.end({"failed": "oom" if _is_oom(e) else "error"})
            if _is_oom(e) and batch > 128:
                logger.warning("out of memory at batch {}: retrying at {}", batch, batch // 2)
                torch.cuda.empty_cache()
                batch //= 2
                continue
            raise
    wps = res.windows_seen / max(1e-9, res.seconds)
    print(f"SUMMARY steps={res.steps} windows_per_s={wps:.0f} peak_alloc_MiB={res.peak_alloc_mib:.0f} "
          f"peak_reserved_MiB={res.peak_reserved_mib:.0f} batch={res.batch_used if res.batch_used == batch else batch} "
          f"loss_first={res.loss_first:.5f} loss_last={res.loss_last:.5f} out={out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
