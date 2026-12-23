"""L2: score an extractor's event table against a gold file.

    python -m scripts.llm_evaluate --gold labels.csv --items items.csv --pred events.parquet --role dev [--second other.csv] [--out report.json]

Writes nothing under data/ unless --out says so. The gold is one annotator's file; --second only measures agreement. Role `test` accepts only the locked
ids and files of docs/llm/label_split_v1, never overwrites a report, and refuses second labels once the test was opened. Role `test` is logged to LLM_OUTPUT_DIR/test_openings.jsonl; a second opening of the same test file
prints SECOND OPENING and exits 4 (the verdict is void). Exit 0 when the pass bar is met, 1 when it is not."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from llm import evaluate as ev
from llm import testlock


def main(argv=None, *, invariance_changes=None, commit=None, log_path=None, split=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--gold", required=True)
    ap.add_argument("--pred", required=True)
    ap.add_argument("--items", default=None, help="item_id, text: the announcement texts")
    ap.add_argument("--second", default=None, help="a second annotator's label file (agreement only)")
    ap.add_argument("--ledger", default=None, help="the extraction run's ledger.jsonl (required for role test)")
    ap.add_argument("--invariance", default=None, help="the result file of scripts.llm_invariance (required for role test)")
    ap.add_argument("--role", required=True, choices=["train", "dev", "test"])
    ap.add_argument("--adjudicated", default=None, help=argparse.SUPPRESS)       # removed; named only so that it is refused clearly
    ap.add_argument("--model-id", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--bootstrap", type=int, default=ev.BOOTSTRAP_N)
    args = ap.parse_args(argv)
    if args.adjudicated is not None:
        print("refused: there is no adjudication (owner, LLM_PREREG Amendment 1): the gold labels are the first annotator's file; "
              "--second only measures agreement", file=sys.stderr)
        return 3
    reserved, earlier_logged = None, False
    try:
        if args.role == "test" and log_path is None:                                   # the real ledger: main checkout only
            testlock.refuse_linked_worktree()
        gold = ev.load_gold(args.gold, args.items)                                     # everything that can refuse runs BEFORE the opening is logged,
        pred = ev.load_predictions(args.pred, set(gold))                               # so a typo cannot use up the one allowed test opening
        split = split or ev.load_split()          # an argument of main() for tests only: there is no command-line option or variable for it
        ev.check_against_split(gold, args.role, split, args.gold, args.items)
        if args.role == "test" and args.ledger is None:
            raise ev.EvalRefused("a test run needs --ledger: the extraction run's own statuses for these items")
        statuses = ev.load_run_statuses(args.ledger, gold, pred) if args.ledger else None
        run = ev.load_run(args.ledger) if args.role == "test" else None
        if args.role == "test":
            if args.invariance is None:
                raise ev.EvalRefused("a test run needs --invariance (scripts.llm_invariance)")
            if args.out is None:
                raise ev.EvalRefused("a test run needs --out: the one result must be kept")
            if run["input_sha256"].lower() != str(split["hashes"].get("items", "")).lower():
                raise ev.EvalRefused("the extraction run did not read the recorded item file")
            testlock.check_recorded(testlock.runs_path(Path(log_path).parent if log_path else None), Path(args.ledger).resolve().parent.name, run)
            own = Path(args.ledger).resolve().parent / "events.parquet"                # ids alone do not tie a prediction file to the run
            if not own.is_file() or own.read_bytes() != Path(args.pred).read_bytes():
                raise ev.EvalRefused("--pred is not the recorded run's own events.parquet (beside --ledger)")
        check = ev.load_invariance(args.invariance, run) if args.invariance else None
        if check is not None:
            invariance_changes = check["changes"]
        if args.role == "test":
            if args.second and ev.earlier_openings(args.gold, log_path=log_path):
                raise ev.EvalRefused("the test was already opened: second labels that arrive now change nothing, the stored result stands")
            if args.out and Path(args.out).exists():
                raise ev.EvalRefused(f"{args.out} exists: a stored result of the test is never overwritten")
        annotators = ev.human_agreement(args.gold, args.second, pred) if args.second else ev.SINGLE_ANNOTATOR
        if args.role == "test":                                        # created before the opening is logged: a bad path cannot lose the result
            reserved = open(args.out, "x", encoding="utf-8")
        earlier = ev.open_scored_file(args.gold, args.role, log_path=log_path, commit=commit, model_id=args.model_id, say=lambda m: print(m, file=sys.stderr))
        earlier_logged = args.role == "test"
        report = ev.evaluate(gold, pred, n_boot=args.bootstrap)
    except (ev.EvalRefused, testlock.LockRefused, OSError) as exc:
        if reserved is not None and not earlier_logged:
            reserved.close()
            Path(args.out).unlink()
        print(f"refused: {exc}", file=sys.stderr)
        return 3
    bar = ev.pass_bar(report, invariance_changes)
    if earlier:
        bar["overall"] = "VOID"                  # LLM_PREREG section 5: a second opening voids the verdict
    report["pass_bar"], report["second_opening"], report["annotators"] = bar, bool(earlier), annotators
    report["split_sha256"] = split["sha256"]
    report["event_type_rule"] = (f"A type with fewer than {ev.MIN_GOLD} test items never becomes a separate feature; it may only enter pooled "
                                 "with other types (owner, LLM_PREREG section 9).")
    if statuses is not None:
        report["unanswered"] = ev.unanswered_report(gold, pred, statuses)
    if run is not None:
        report["run"] = run
    if check is not None:
        report["invariance"] = check
    if args.out:
        try:
            with reserved or open(args.out, "w", encoding="utf-8") as fh:
                json.dump(report, fh, indent=1, sort_keys=True, default=str)
        except OSError as exc:                                         # the opening is used: the result must not be lost
            print(f"could not write {args.out}: {exc}; the full result follows", file=sys.stderr)
            print(json.dumps(report, indent=1, sort_keys=True, default=str))
    print(f"macro-F1 {report['macro_f1']:.3f} (classes {report['macro_classes']}; excluded with counts {report['excluded_classes']})")
    print(f"material precision {report['material_precision']} (n={report['material_predicted']})  span verbatim {report['span_verbatim']}  bar {bar}")
    low, high = report["intervals"]["event_accuracy"]
    silent = (f"{sum(report['unanswered']['counts'].values())} unanswered, read as not an event" if statuses is not None
              else "unanswered count unknown (no --ledger)")
    interval = "no interval" if low is None else f"95% {low:.3f}-{high:.3f}"
    print(f"event or not: accuracy {report['event_accuracy']:.3f} ({interval}), n={report['items']} items; {silent}; "
          "reported only, not part of the pass bar")
    print(f"not evaluated (fewer than {ev.MIN_GOLD} gold items): {', '.join(report['not_evaluated']) or 'none'}")
    print(report["event_type_rule"])
    if statuses is not None:
        u = report["unanswered"]
        print(f"unanswered {u['counts']} (gold non-events among them: {u['gold_non_event']}); macro-F1 counting them wrong "
              f"{u['macro_f1_counted_wrong']:.3f}, {u['note']}")
    if args.second:
        for field, v in annotators["fields"].items():
            print(f"agreement {field}: kappa {v['human_kappa']} (n={v['n']})")
        print(f"below {ev.KAPPA_NOTED_BELOW}: {', '.join(annotators['below_0.6']) or 'none'} (reported only)")
    else:
        print(annotators)
    return 4 if earlier else (0 if bar["overall"] == "PASS" else 1)


if __name__ == "__main__":
    sys.exit(main())
