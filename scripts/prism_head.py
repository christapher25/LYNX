"""R27-P3: the supervised head and R-GAT. Only a SYNTHETIC smoke is delivered; a real fold is LEAD's (and waits for LEAD's fold plan).

    python scripts/prism_head.py --smoke [--dates 40] [--stocks 60] [--epochs 3] [--edge-types same_sector,same_promoter_group,corr_knn]

--smoke builds synthetic candidate lists (no market data, nothing read from data/), trains one run (5 models), writes the weights and a lineage
manifest chained to a synthetic encoder manifest, logs to MLflow (config.PRISM_MLFLOW_URI) and prints seconds per model fit and peak VRAM.
The edge types are exactly those named by --edge-types (default the three available ones); a type that is not named is absent, never faked.
Exit codes: 0 done, 2 refused.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import torch                                              # noqa: E402

import config                                             # noqa: E402
from data.ist_clock import now_ist                        # noqa: E402
from prism import head_train as T, lineage, tracking      # noqa: E402

DEFAULT_TYPES = ("same_sector", "same_promoter_group", "corr_knn")        # index_comembership is absent until N1 (A1.2a)
KNOWN_TYPES = DEFAULT_TYPES + ("index_comembership",)


def _commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=20,
                              cwd=Path(__file__).resolve().parents[1]).stdout.strip() or "unknown"
    except Exception:
        return "unknown"


def synthetic_lists(n_dates: int, n_stocks: int, dim: int, relations, seed: int = 0) -> list:
    g = torch.Generator().manual_seed(seed)
    w = torch.randn(dim, generator=g)
    out = []
    for _ in range(n_dates):
        x = torch.randn(n_stocks, dim, generator=g)
        edges = {r: torch.randint(0, n_stocks, (2, 4 * n_stocks), generator=g) for r in relations}
        out.append(T.DateList(x, x @ w + torch.randn(n_stocks, generator=g), edges))
    return out


def main(argv=None) -> int:
    """Sets CUBLAS_WORKSPACE_CONFIG when the caller has not (before anything here starts CUDA; a different value is left and refused on CUDA) and
    puts the caller's environment back."""
    before = os.environ.get(T.CUBLAS_VAR)
    os.environ.setdefault(T.CUBLAS_VAR, T.CUBLAS_VALUE)
    try:
        return _main(argv)
    finally:
        if before is None:
            os.environ.pop(T.CUBLAS_VAR, None)


def _main(argv) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--dates", type=int, default=40)
    ap.add_argument("--stocks", type=int, default=60)
    ap.add_argument("--dim", type=int, default=64)
    ap.add_argument("--epochs", type=int, default=3)
    ap.add_argument("--edge-types", default=",".join(DEFAULT_TYPES))
    ap.add_argument("--device", default="cuda" if torch.cuda.is_available() else "cpu")
    ap.add_argument("--out-root", type=Path, default=None, help="override config.PRISM_DIR (worktree checks: never write under data/)")
    ap.add_argument("--mlflow-uri", default=None)
    ap.add_argument("--i-am-lead", action="store_true")
    args = ap.parse_args(argv)
    if not args.smoke:
        print("refusing: only --smoke (synthetic data) is delivered by P3; a real fold waits for LEAD's fold plan", file=sys.stderr)
        return 2
    rels = tuple(t for t in args.edge_types.split(",") if t)
    bad = [t for t in rels if t not in KNOWN_TYPES]
    if bad or not rels or len(set(rels)) != len(rels):
        print(f"refusing: edge types must be a non-empty set of {KNOWN_TYPES}; got {rels}", file=sys.stderr)
        return 2
    if args.device.startswith("cuda") and not torch.cuda.is_available():
        print("refusing: cuda requested but not available", file=sys.stderr)
        return 2
    if args.device.startswith("cuda") and os.environ[T.CUBLAS_VAR] != T.CUBLAS_VALUE:
        print(f"refusing: {T.CUBLAS_VAR} is {os.environ[T.CUBLAS_VAR]!r}, CUDA needs {T.CUBLAS_VALUE}", file=sys.stderr)
        return 2
    tracking.require_mlflow()
    run_id = now_ist().strftime("%Y%m%d_%H%M%S")
    out = Path(args.out_root or config.PRISM_DIR) / "head_smoke" / run_id
    out.mkdir(parents=True, exist_ok=False)
    enc = out / "encoder_synthetic.pt"
    enc.write_bytes(b"synthetic encoder stand-in")
    cutoff = date(2020, 1, 1)
    enc_m = lineage.write_manifest(weights_path=enc, fold="synthetic", cutoff=cutoff, parent_manifest=None, input_files=[enc], eligible_count=0,
                                   max_window_end=date(2019, 12, 30), code_commit=_commit(), config_hash="synthetic", seed=0)
    dates = synthetic_lists(args.dates, args.stocks, args.dim, rels)
    dev = torch.device(args.device)
    if dev.type == "cuda":
        torch.cuda.reset_peak_memory_stats()
        dates = [T.DateList(d.x.to(dev), d.gain.to(dev), {k: v.to(dev) for k, v in d.edges.items()}, None if d.mask is None else d.mask.to(dev)) for d in dates]
    tr = tracking.Tracker(args.mlflow_uri or config.PRISM_MLFLOW_URI, "prism-head", f"smoke-{run_id}",
                          {"edge_types": ",".join(rels), "dates": args.dates, "stocks": args.stocks, "epochs": args.epochs, "device": args.device, "commit": _commit(),
                           "deterministic_algorithms": True, "cublas_workspace_config": os.environ[T.CUBLAS_VAR]})
    secs = []
    models = []
    for k in range(T.MODELS_PER_RUN):
        t0 = time.monotonic()
        models.append(T.train_model(dates, rels, k, epochs=args.epochs))
        if dev.type == "cuda":
            torch.cuda.synchronize()
        secs.append(time.monotonic() - t0)
        tr.log({"seconds_per_fit": secs[-1]}, step=k)
    peak = torch.cuda.max_memory_allocated() / 2**20 if dev.type == "cuda" else 0.0
    tr.log({"peak_vram_mib": peak}, step=T.MODELS_PER_RUN)
    manifest = T.write_head_manifest(weights_path=out / "head_run0.pt", models=[m.cpu() for m in models], relations=rels, run=0, fold="synthetic", cutoff=cutoff,
                                     parent_manifest=enc_m, input_files=[enc], eligible_count=0, max_window_end=date(2019, 12, 30),
                                     code_commit=_commit(), config_hash="synthetic",
                                     corr_knn_direction="source_to_target" if "corr_knn" in rels else None)      # synthetic edges: any direction
    tr.end({"manifest": str(manifest)})
    print(f"SUMMARY edge_types={','.join(rels)} models={len(models)} seconds_per_fit={sum(secs)/len(secs):.2f} peak_vram_MiB={peak:.0f} out={out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
