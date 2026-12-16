"""L2: score an extractor's event table against a gold file.

    python -m scripts.llm_evaluate --gold gold.csv --pred events.parquet --role dev [--out report.json]

Writes nothing under data/ unless --out says so. Role `test` is logged to LLM_OUTPUT_DIR/test_openings.jsonl; a second opening of the same test file
prints SECOND OPENING and exits 4 (the verdict is void). Exit 0 when the pass bar is met, 1 when it is not."""
from __future__ import annotations

import argparse
import json
import sys

from llm import evaluate as ev


def main(argv=None, *, invariance_changes=None, commit=None, log_path=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--gold", required=True)
    ap.add_argument("--pred", required=True)
    ap.add_argument("--role", required=True, choices=["train", "dev", "test"])
    ap.add_argument("--model-id", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--bootstrap", type=int, default=ev.BOOTSTRAP_N)
    args = ap.parse_args(argv)
    try:
        gold = ev.load_gold(args.gold)                                                 # everything that can refuse runs BEFORE the opening is logged,
        pred = ev.load_predictions(args.pred, set(gold))                               # so a typo cannot use up the one allowed test opening
        earlier = ev.open_scored_file(args.gold, args.role, log_path=log_path, commit=commit, model_id=args.model_id, say=lambda m: print(m, file=sys.stderr))
        report = ev.evaluate(gold, pred, n_boot=args.bootstrap)
    except (ev.EvalRefused, OSError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 3
    bar = ev.pass_bar(report, invariance_changes)
    report["pass_bar"], report["second_opening"] = bar, bool(earlier)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=1, sort_keys=True, default=str)
    print(f"macro-F1 {report['macro_f1']:.3f} (classes {report['macro_classes']}; excluded with counts {report['excluded_classes']})")
    print(f"material precision {report['material_precision']}  span verbatim {report['span_verbatim']}  bar {bar}")
    return 4 if earlier else (0 if bar["overall"] == "PASS" else 1)


if __name__ == "__main__":
    sys.exit(main())
