"""L4c: run the company-name invariance check with the model, template and settings of an extraction run.

    python -m scripts.llm_invariance --template A|C|<picked template file> --out invariance.json [--dry-run]

Invented fixtures only (llm/invariance.py). The real model passes llm_extract's gates first and is not started 20:30-23:00 IST."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import config
from llm import backend as backend_mod
from llm import gates, invariance
from scripts.llm_prompt_dev import resolve_template


def main(argv=None, *, backend=None, sessions=None, gate_fn=None, dev_log=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--template", default="A")
    ap.add_argument("--out", required=True)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    real = backend is None and not args.dry_run
    try:
        template_id = resolve_template(args.template, dev_log)
        if Path(args.out).exists():
            raise FileExistsError(f"{args.out} exists")
        if not args.dry_run:
            (gate_fn or gates.check_gates)(real_backend=real, real_training=real)
        if backend is None:
            backend = backend_mod.FakeBackend() if args.dry_run else backend_mod.TransformersBackend(
                config.LLM_MODEL_NAME, config.LLM_MODEL_REVISION, config.LLM_WEIGHTS_DIR)
        if sessions is None:
            from data.trading_calendar import trading_sessions
            sessions = trading_sessions()
        result = invariance.run(backend, sessions, template_id)
        with open(args.out, "x", encoding="utf-8") as fh:
            json.dump(result, fh, indent=1, sort_keys=True, default=str)
    except (OSError, ValueError, RuntimeError) as exc:                    # GateRefused is a RuntimeError
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    print(f"{result['fixtures']} fixtures, {len(result['changes'])} change(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
