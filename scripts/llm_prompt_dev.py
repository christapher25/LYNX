"""L4: prompt development on the 20 'tune' items only (LLM_PREREG Amendment 1).

    python -m scripts.llm_prompt_dev run --gold dev_labels.csv --items items.csv --symbol-master master.csv --template A|C|<text file> [--dry-run]
    python -m scripts.llm_prompt_dev pick

`run` scores one template version and logs its hash and score. At most 5 distinct versions, A and C included. Only the recorded 20 items and files are
accepted, a locked test item is never read into a prompt, and nothing runs once the test was opened. A template holding the full text of any
item of the item file is refused (the examples are invented). The real model passes llm_extract's gates first, and is not started 20:30-23:00 IST.
--dry-run uses the fake model and writes nothing. `pick` applies the amendment's rule: most correct
type decisions on the 20 items, then most exact source_spans, then the earlier version. A dropped, refused or cut answer is never a correct decision."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

import config
from llm import backend as backend_mod
from llm import evaluate as ev
from llm import gates, testlock
from llm import prompt as prompt_mod
from llm.extract import Extractor, Item, SymbolMaster

MAX_VERSIONS = 5
EXIT_OK, EXIT_REFUSED = 0, 2


def default_log_path() -> Path:
    return Path(config.LLM_LEDGER_DIR) / "prompt_dev.jsonl"


def read_log(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]      # a broken line stops the run: fail closed


def pick(entries: list[dict]) -> dict:
    """The winning version's latest entry, among the runs of the model used last."""
    if not entries:
        raise ev.EvalRefused("nothing has been run")
    model = (entries[-1]["model_id"], entries[-1]["model_revision"])
    latest = {e["version"]: e for e in entries if (e["model_id"], e["model_revision"]) == model}
    return max(latest.values(), key=lambda e: (e["correct_types"], e["exact_spans"], -e["version"]))


def load_dev(gold_path, items_path, split: dict) -> tuple[dict, dict]:
    """(gold, item rows) for exactly the recorded development items; every other row of the item file is dropped unread."""
    gold = ev.load_gold(gold_path)
    ev.check_against_split(gold, "dev", split, gold_path, items_path)
    if set(gold) != split["tune"]:
        raise ev.EvalRefused(f"the gold ids are not the {len(split['tune'])} development ids")
    for name, path in (("gold_dev", gold_path), ("items", items_path)):
        if hashlib.sha256(Path(path).read_bytes()).hexdigest() != split["hashes"][name].lower():
            raise ev.EvalRefused(f"{Path(path).name} is not the file recorded in the split (SHA-256 differs)")
    frame = pd.read_csv(items_path, dtype=str).fillna("")
    rows = {r["item_id"]: r for r in frame[frame["item_id"].isin(split["tune"])].to_dict("records")}
    if set(rows) != split["tune"]:
        raise ev.EvalRefused("the item file lacks a development item")
    return gold, rows


def resolve_template(arg: str, log_path=None) -> str:
    """The template id for `arg`: A or C as built in, or a template file, accepted only when its SHA-256 is the version picked in the development log."""
    if arg in ("A", "C"):
        return arg
    text = Path(arg).read_text(encoding="utf-8")
    best = pick(read_log(Path(log_path or default_log_path())))
    if hashlib.sha256(text.encode("utf-8")).hexdigest() != best["template_sha256"]:
        raise ev.EvalRefused(f"{Path(arg).name} is not the template picked in the development log (version {best['version']})")
    template_id = f"v{best['version']}"
    prompt_mod.TEMPLATES[template_id] = text
    return template_id


def refuse_item_text(template: str, items_path) -> None:
    """Every item's text is compared (none is sent anywhere): line breaks, spacing and case do not hide a copy."""
    flat = lambda t: " ".join(str(t).split()).casefold()                   # noqa: E731
    body = flat(template)
    frame = pd.read_csv(items_path, dtype=str).fillna("")
    for item_id, text in zip(frame["item_id"], frame["text"]):
        if flat(text) and flat(text) in body:
            raise ev.EvalRefused(f"the template holds the full item text of {item_id}; examples must be invented")


def score(extractor: Extractor, gold: dict, rows: dict, isins: dict) -> tuple[int, int, dict]:
    """(correct type decisions, exact source_spans, {dropped, refused, answer_cut: how many})."""
    types = spans = 0
    unanswered = dict.fromkeys(ev.UNANSWERED, 0)
    for item_id in sorted(gold):
        row, g = rows[item_id], gold[item_id]
        stamp = pd.Timestamp(row["published_at"])
        stamp = stamp.tz_localize("Asia/Kolkata") if stamp.tzinfo is None else stamp               # NSE publishes in IST
        res = extractor.extract(Item(item_id, row["ticker"], isins.get(row["ticker"], ""), stamp.to_pydatetime(), row["text"]))
        if res.status in unanswered:
            unanswered[res.status] += 1
        if res.status == "non_event":
            types += g["is_event"] == "no"
        elif res.status == "event":
            types += g["is_event"] == "yes" and res.row["event_type"] == g["event_type"]
            spans += g["is_event"] == "yes" and res.row["source_span"] == g["source_span"]
    return int(types), int(spans), unanswered


def main(argv=None, *, backend=None, sessions=None, split=None, log_path=None, openings_path=None, gate_fn=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run")
    for name in ("--gold", "--items", "--symbol-master", "--template"):
        run.add_argument(name, required=True)
    run.add_argument("--dry-run", action="store_true", help="the deterministic fake backend")
    sub.add_parser("pick")
    args = ap.parse_args(argv)
    log = Path(log_path or default_log_path())          # log and split are arguments of main() for tests only: the 5-version count cannot be reset
    try:
        entries = read_log(log)
        if args.command == "pick":
            best = pick(entries)
            print(f"version {best['version']} (template {best['template_sha256']}): {best['correct_types']}/20 types, {best['exact_spans']} exact spans")
            return EXIT_OK
        if openings_path is None:
            ev.refuse_old_openings()
        if log_path is None and not args.dry_run:                        # the real ledger: main checkout only
            testlock.refuse_linked_worktree()
        opened = Path(openings_path or ev.test_openings_path())
        if opened.exists() and opened.read_text(encoding="utf-8").strip():
            raise ev.EvalRefused("the locked test was already opened: the prompt is fixed")
        builtin = args.template in ("A", "C")
        text = prompt_mod.TEMPLATES[args.template] if builtin else Path(args.template).read_text(encoding="utf-8")
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        versions = {e["template_sha256"]: e["version"] for e in entries}
        if not args.dry_run and digest not in versions and len(versions) >= MAX_VERSIONS:
            raise ev.EvalRefused(f"{MAX_VERSIONS} template versions have been used; Amendment 1 allows no more")
        version = versions.get(digest, len(versions) + 1)
        gold, rows = load_dev(args.gold, args.items, split or ev.load_split())
        refuse_item_text(text, args.items)
        master_frame = pd.read_csv(args.symbol_master, dtype=str)
        master = SymbolMaster(master_frame)
        real = backend is None and not args.dry_run
        if not args.dry_run:                                       # before the model loads; real_training carries the GPU window
            (gate_fn or gates.check_gates)(real_backend=real, real_training=real)
        if backend is None:
            backend = backend_mod.FakeBackend() if args.dry_run else backend_mod.TransformersBackend(
                config.LLM_MODEL_NAME, config.LLM_MODEL_REVISION, config.LLM_WEIGHTS_DIR)
        if sessions is None:
            from data.trading_calendar import trading_sessions
            sessions = trading_sessions()
        template_id = args.template if builtin else f"v{version}"
        if not builtin:
            prompt_mod.TEMPLATES[template_id] = text
        try:
            correct, exact, unanswered = score(Extractor(backend, master, sessions, template_id=template_id), gold, rows,
                                   dict(zip(master.frame["symbol"], master.frame["isin"])))
        finally:
            if not builtin:
                del prompt_mod.TEMPLATES[template_id]
    except (ev.EvalRefused, OSError, ValueError, KeyError, RuntimeError) as exc:                  # GateRefused is a RuntimeError
        print(f"refused: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    entry = {"version": version, "template_sha256": digest, "template": args.template if builtin else Path(args.template).name, "n": len(gold),
             "correct_types": correct, "exact_spans": exact, "unanswered": unanswered, "model_id": backend.model_id, "model_revision": backend.model_revision,
             "at": datetime.now(timezone.utc).isoformat()}
    counts = ", ".join(f"{k} {v}" for k, v in unanswered.items())
    if args.dry_run:
        print(f"unanswered: {counts}")
        print(f"dry run (fake model), nothing written: {correct}/{len(gold)} types, {exact} exact spans")
        return EXIT_OK
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, sort_keys=True) + "\n")
    print(f"version {version}: {correct}/{len(gold)} types, {exact} exact spans; unanswered: {counts}")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
