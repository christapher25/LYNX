"""L3: QLoRA training job. There is NO flag for any training value (they are fixed in llm.train_qlora.CONFIG, LLM_PREREG O-3).

    python -m scripts.llm_train --assignment assignment.csv --labels labels_train.csv --items items.csv --symbol-master master.csv --smoke --max-steps 4
    python -m scripts.llm_train --resume <run folder> --smoke

--smoke swaps the model for a tiny random one built in-process (no download, CPU) and may cap steps; nothing else changes. Without --smoke the run needs
a pinned LLM_MODEL_REVISION, the weights on disk and VRAM headroom (LEAD's first run). Every run writes a NEW folder holding: run.json, train.log,
metrics.jsonl, checkpoint.pt, adapter/, manifest.json. MLflow's file store is LLM_MLFLOW_URI. Gates as L1: no other job, RAM >= 3 GB, VRAM headroom; no real run starts 20:30-23:00 IST."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

import config
from llm import gates
from llm import train_qlora as tq
from llm.extract import SymbolMaster

EXIT_OK, EXIT_REFUSED = 0, 2
INPUTS = ("assignment", "labels", "items", "symbol_master")
OWN_JOBS = {"llm_train", "llm_extract"}


def _commit():
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, cwd=str(config.PROJECT_ROOT), timeout=20).stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def _write(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _import_mlflow():
    try:
        import mlflow
        os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")      # mlflow 3.x refuses a file store without this opt-in; a local file store is what OWNER AA.2 approved
        return mlflow
    except ImportError as exc:
        raise tq.TrainRefused("mlflow is not importable; LEAD installs the owner-approved pin (OWNER AA.2) before any training") from exc


def main(argv=None, *, gate_fn=None, mlflow_uri=None, import_mlflow=None, on_step=None, clock=None, log_every=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--assignment")
    ap.add_argument("--labels")
    ap.add_argument("--items")
    ap.add_argument("--symbol-master")
    ap.add_argument("--template", default="A", choices=["A", "C"])
    ap.add_argument("--out-root", default=None)
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--max-steps", type=int, default=None)
    ap.add_argument("--checkpoint-every", type=int, default=None)
    ap.add_argument("--resume", default=None)
    args = ap.parse_args(argv)
    if (args.max_steps is not None or args.checkpoint_every is not None) and not args.smoke:
        print("refused: --max-steps and --checkpoint-every are for --smoke only", file=sys.stderr)
        return EXIT_REFUSED
    if args.max_steps is not None and args.max_steps <= 0:
        print("refused: --max-steps must be positive (0 is not 'no cap')", file=sys.stderr)
        return EXIT_REFUSED
    if args.checkpoint_every is not None and args.checkpoint_every <= 0:
        print("refused: --checkpoint-every must be positive", file=sys.stderr)
        return EXIT_REFUSED
    cfg = tq.CONFIG
    try:
        mlflow = (import_mlflow or _import_mlflow)()
        if gate_fn is not None:
            gate_fn(real_backend=not args.smoke, real_training=not args.smoke)
        else:
            gates.check_gates(real_backend=not args.smoke, real_training=not args.smoke, jobs=lambda: gates.running_jobs(ignore=OWN_JOBS))
        if args.resume:
            folder = Path(args.resume)
            meta = json.loads((folder / "run.json").read_text(encoding="utf-8"))
            paths = {k: Path(meta["inputs"][k]) for k in INPUTS}
            template = meta["template"]
            for k, h in meta["input_sha256"].items():
                if tq.sha256_file(paths[k]) != h:
                    raise tq.TrainRefused(f"{k} changed since the run started")
        else:
            if not all([args.assignment, args.labels, args.items, args.symbol_master]):
                ap.error("--assignment, --labels, --items and --symbol-master are required (or --resume)")
            paths = {"assignment": Path(args.assignment), "labels": Path(args.labels), "items": Path(args.items), "symbol_master": Path(args.symbol_master)}
            template, folder = args.template, None
        assignment = tq.load_assignment(paths["assignment"])
        rows = tq.load_labelled(assignment, paths["labels"], paths["items"], {"train", "tune"})      # a test id anywhere in the file refuses the file
        master = SymbolMaster(pd.read_csv(paths["symbol_master"], dtype=str))
        if args.smoke:
            tok = tq.HashWordTokenizer()
            base = tq.tiny_model(tok.vocab_size, cfg.seed)
            model_id, revision = "tiny-random-qwen3", None
        else:
            base, tok = tq.real_model(config.LLM_MODEL_NAME, config.LLM_MODEL_REVISION, config.LLM_WEIGHTS_DIR)
            model_id, revision = config.LLM_MODEL_NAME, config.LLM_MODEL_REVISION
        if args.resume and meta.get("model") != {"id": model_id, "revision": revision}:
            raise tq.TrainRefused(f"the base model {{'id': {model_id!r}, 'revision': {revision!r}}} is not the run's model {meta.get('model')}")
        train_ex, train_stats = tq.build_examples([r for r in rows if assignment[r["item_id"]] == "train"], master, tok, template, cfg)
        tune_ex, tune_stats = tq.build_examples([r for r in rows if assignment[r["item_id"]] == "tune"], master, tok, template, cfg)
        if not train_ex:
            raise tq.TrainRefused("no usable training example")
    except (tq.TrainRefused, gates.GateRefused, OSError, KeyError, ValueError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return EXIT_REFUSED

    chash = tq.config_hash(cfg, template)
    hashes = {k: tq.sha256_file(p) for k, p in paths.items()}
    if folder is None:
        root = Path(args.out_root) if args.out_root else config.LLM_OUTPUT_DIR
        root.mkdir(parents=True, exist_ok=True)
        stamp = (clock() if clock else datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%S")
        folder = root / f"train_{stamp}_{hashes['assignment'][:8]}_{chash[:8]}"
        folder.mkdir()                                                    # never an existing folder: a second run cannot overwrite the first
        _write(folder / "run.json", json.dumps({"inputs": {k: str(p) for k, p in paths.items()}, "input_sha256": hashes, "template": template, "config_hash": chash,
                                                "model": {"id": model_id, "revision": revision}, "smoke": bool(args.smoke), "code_commit": _commit(), "started_at": datetime.now(timezone.utc).isoformat()}, indent=1))
    from loguru import logger
    run_id = folder.name
    sink = logger.add(folder / "train.log", level="INFO", filter=lambda r: r["extra"].get("run") == run_id, format="{time:YYYY-MM-DD HH:mm:ss} {message}")
    log = logger.bind(run=run_id).info
    mlflow.set_tracking_uri(mlflow_uri or config.LLM_MLFLOW_URI)
    mlflow.set_experiment("llm_qlora")
    try:
        with mlflow.start_run(run_name=run_id):
            mlflow.log_params({**{k: str(v) for k, v in tq.asdict(cfg).items()}, "template": template, "model": model_id, **{f"sha256_{k}": v for k, v in hashes.items()}})
            model = tq.add_lora(base, cfg)
            result = tq.train(model, train_ex, tune_ex, folder, cfg=cfg, max_steps=args.max_steps, checkpoint_every=args.checkpoint_every, log_every=log_every,
                              on_step=on_step, log=log, device="cpu" if args.smoke else "cuda", track=lambda step, rec: mlflow.log_metrics({k: v for k, v in rec.items() if isinstance(v, (int, float)) and v is not None}, step=step))
        model.save_pretrained(folder / "adapter")
    finally:
        logger.remove(sink)
    _write(folder / "metrics.jsonl", "\n".join(json.dumps(h) for h in result["history"]) + "\n")
    adapter_file = folder / "adapter" / "adapter_model.safetensors"
    manifest = {"adapter_sha256": tq.sha256_file(adapter_file), "base_model": model_id, "base_model_revision": revision, "assignment_sha256": hashes["assignment"],
                "labels_sha256": hashes["labels"], "items_sha256": hashes["items"], "code_commit": _commit(), "config_hash": chash, "template": template,
                "train_examples": train_stats, "tune_examples": tune_stats, "steps": result["steps"], "total_steps": result["total_steps"], "smoke": bool(args.smoke),
                "resource_triggers": tq.resource_triggers(result, cfg), "final_tune_loss": result["history"][-1]["tune_loss"] if result["history"] else None,
                "first_train_loss": result["history"][0]["train_loss"] if result["history"] else None}
    _write(folder / "manifest.json", json.dumps(manifest, indent=1, sort_keys=True, default=str))
    print(f"{folder.name}: {result['steps']}/{result['total_steps']} steps; adapter {manifest['adapter_sha256'][:12]}")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
