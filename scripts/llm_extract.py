"""L1 batch extraction job: announcements in, an event table out, in a NEW versioned folder every run (never overwritten).

    python -m scripts.llm_extract --input announcements.parquet --symbol-master master.csv --dry-run --limit 100
    python -m scripts.llm_extract --resume <run folder>          # continue an interrupted run (same folder, same input)

Input columns: id, symbol, isin, published_at (timezone-aware), text; or the labelling tool's item file (item_id, ticker, published_at in IST,
text; the ISIN comes from the symbol master). --only test|tune takes the ids of the committed split. The folder holds run.json (input hash, code commit, config hash, model),
ledger.jsonl (one line per item: event, non_event, dropped or refused with its reason), events.jsonl, checkpoint.json (ids done, atomic after
every item) and, at the end, events.parquet. Gates: another running job, free RAM < 3 GB, and for the real backend free VRAM < 3.2 GB.
--dry-run uses the deterministic fake backend and skips the resource gates (no model is loaded). The real backend is LEAD's first run."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

import config
from llm import backend as backend_mod
from llm import evaluate as ev
from llm import gates, invariance, prompt as prompt_mod, testlock
from llm.extract import Extractor, Item, SymbolMaster
from scripts.llm_prompt_dev import default_log_path, pick, read_log, resolve_template

EXIT_OK, EXIT_REFUSED, EXIT_BAD_INPUT = 0, 2, 3
EXIT_PAUSED = 75                    # stopped between items, resumable (as the pretraining job's pause)
COLUMNS = ["id", "symbol", "isin", "published_at", "text"]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _atomic_write(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _read_table(path: Path) -> pd.DataFrame:
    return pd.read_parquet(path) if path.suffix == ".parquet" else pd.read_csv(path, dtype=str)


def _commit() -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, cwd=str(config.PROJECT_ROOT), timeout=20).stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def config_hash(template: str, model: dict) -> str:
    body = {"template": template, "max_tokens": prompt_mod.MAX_TOKENS, "answer_tokens": prompt_mod.ANSWER_TOKENS, "chat_tokens": prompt_mod.CHAT_TOKENS,
            "model": model,
            "gates": [gates.MIN_FREE_RAM_GB, gates.MIN_FREE_VRAM_GB]}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def load_items(path: Path, master=None) -> list[Item]:
    frame = _read_table(path)
    if {"item_id", "ticker"} <= set(frame.columns) and master is not None:          # the labelling tool's item file
        isins = dict(zip(master.frame["symbol"], master.frame["isin"]))
        frame = frame.rename(columns={"item_id": "id", "ticker": "symbol"})
        frame["isin"] = frame["symbol"].map(isins).fillna("")
        stamps = pd.to_datetime(frame["published_at"])
        if stamps.dt.tz is None:
            frame["published_at"] = stamps.dt.tz_localize("Asia/Kolkata")          # NSE publishes in IST
        frame["text"] = frame["text"].fillna("")
    if set(COLUMNS) - set(frame.columns):
        raise ValueError(f"input lacks columns {sorted(set(COLUMNS) - set(frame.columns))}")
    stamps = pd.to_datetime(frame["published_at"])
    if stamps.dt.tz is None:
        raise ValueError("published_at has no timezone; refusing to assume one")
    if frame["id"].astype(str).duplicated().any():
        raise ValueError(f"input has duplicate ids: {sorted(frame['id'].astype(str)[frame['id'].astype(str).duplicated()].unique())[:5]}")
    return [Item(str(r.id), str(r.symbol), str(r.isin), t.to_pydatetime(), str(r.text)) for r, t in zip(frame.itertuples(), stamps)]


def _done_ids(folder: Path) -> set:
    done = set()
    cp = folder / "checkpoint.json"
    if cp.exists():
        done |= set(json.loads(cp.read_text(encoding="utf-8")).get("done", []))
    ledger = folder / "ledger.jsonl"
    if ledger.exists():
        for line in ledger.read_text(encoding="utf-8").splitlines():
            try:
                done.add(json.loads(line)["id"])
            except (ValueError, KeyError):
                pass                                          # a line cut by a kill: that item is done again
    return done


def _jsonable(row: dict) -> dict:
    return {k: (None if v is None or v is pd.NaT else v.isoformat() if hasattr(v, "isoformat") else v) for k, v in row.items()}


def _append(path: Path, obj: dict) -> None:
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(obj, sort_keys=True) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def _build_parquet(folder: Path) -> int:
    rows, seen = [], set()
    for line in (folder / "events.jsonl").read_text(encoding="utf-8").splitlines() if (folder / "events.jsonl").exists() else []:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if row["event_id"] not in seen:                       # a kill between the event line and the ledger line repeats an event: keep one
            seen.add(row["event_id"])
            rows.append(row)
    frame = pd.DataFrame(rows)
    if len(frame):
        frame["published_at"] = pd.to_datetime(frame["published_at"], utc=True)
        frame["extracted_at"] = pd.to_datetime(frame["extracted_at"], utc=True)
        frame["usable_from"] = pd.to_datetime(frame["usable_from"])
    from data.ingest_common import write_parquet_atomic
    write_parquet_atomic(frame, folder / "events.parquet")
    return len(frame)


def main(argv=None, *, backend=None, sessions=None, gate_fn=None, clock=None, split=None, dev_log=None, ledger_dir=None, repo_root=None, pause_fn=None) -> int:
    ap = argparse.ArgumentParser(description="L1 announcement extraction batch job")
    ap.add_argument("--input")
    ap.add_argument("--symbol-master")
    ap.add_argument("--out-root", default=None)
    ap.add_argument("--template", default="A", help="A, C, or the template file picked in the development log")
    ap.add_argument("--only", default=None, choices=["test", "tune"])
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--resume", default=None, help="an existing run folder")
    args = ap.parse_args(argv)
    gate_fn = gate_fn or gates.check_gates
    real = backend is None and not args.dry_run
    try:
        if not args.dry_run:
            gate_fn(real_backend=real, real_training=real)          # real_training carries the 20:30-23:00 IST start refusal
    except gates.GateRefused as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return EXIT_REFUSED

    if args.resume:
        folder = Path(args.resume)
        meta = json.loads((folder / "run.json").read_text(encoding="utf-8"))
        input_path, master_path = Path(meta["input"]), Path(meta["symbol_master"])
        if sha256_file(input_path) != meta["input_sha256"]:
            print("refused: the input file changed since the run started", file=sys.stderr)
            return EXIT_BAD_INPUT
        template, limit, only = meta["template"], meta["limit"], meta.get("only")
        template_arg = meta.get("template_file") or template
        if meta.get("symbol_master_sha256") and sha256_file(master_path) != meta["symbol_master_sha256"]:
            print("refused: the symbol master changed since the run started", file=sys.stderr)
            return EXIT_BAD_INPUT
    else:
        if not args.input or not args.symbol_master:
            ap.error("--input and --symbol-master are required (or --resume)")
        input_path, master_path = Path(args.input), Path(args.symbol_master)
        template_arg, limit, only = args.template, args.limit, args.only
        folder = None
    try:
        if only and (limit or args.limit):                       # a limited run over the test items would use up the one run
            raise ValueError("--only takes every item of the split: --limit is refused with it")
        if only == "test" and ledger_dir is None:                # the real ledger: main checkout only
            testlock.refuse_linked_worktree()
        template = resolve_template(template_arg, dev_log)
        if args.resume and meta.get("template_sha256") not in (None, invariance.template_sha(template)):
            raise ValueError("the template changed since the run started")
        master = SymbolMaster(_read_table(master_path))
        items = load_items(input_path, master)
        locked = split or ev.load_split()
        if only is None and {i.id for i in items} & locked["test"]:
            raise ValueError("the input holds locked test items: they are read only with --only test")
        if only == "test":
            best = pick(read_log(Path(dev_log or default_log_path())))          # A and C too: the test runs the version development picked
            if invariance.template_sha(template) != best["template_sha256"]:
                raise ValueError(f"the template is not the version picked in the development log (version {best['version']})")
            if args.dry_run:
                raise ValueError("no dry run over the test items")
            runs = testlock.runs_path(ledger_dir)
            earlier = testlock.read_runs(runs)
            mine = args.resume and len(earlier) == 1 and earlier[0]["run"] == Path(args.resume).resolve().name
            if earlier and not (mine and not (Path(args.resume) / "events.parquet").exists()):
                raise ValueError("the test items were already run: only the same unfinished run may be resumed")
        if only:
            wanted = locked[only]
            items = [i for i in items if i.id in wanted]
            if len(items) != len(wanted):
                raise ValueError(f"the input lacks {len(wanted) - len(items)} item(s) of the split's {only} ids")
    except (ValueError, OSError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return EXIT_BAD_INPUT
    if limit:
        items = items[:limit]
    if backend is None:
        backend = backend_mod.FakeBackend() if args.dry_run else backend_mod.TransformersBackend(
            config.LLM_MODEL_NAME, config.LLM_MODEL_REVISION, config.LLM_WEIGHTS_DIR)
    if args.resume:                                                       # after the backend exists, so the real-backend path is compared too
        have = {"id": backend.model_id, "revision": backend.model_revision, "adapter_sha256": backend.adapter_sha256}
        if have != meta["model"]:
            print(f"refused: the backend {have} is not the run's model {meta['model']}", file=sys.stderr)
            return EXIT_BAD_INPUT
    if only == "test":
        values = {"template_sha256": invariance.template_sha(template), "model_id": backend.model_id, "model_revision": backend.model_revision,
                  "settings_sha256": invariance.settings_sha(backend.adapter_sha256), "symbol_master_sha256": sha256_file(master_path)}
        try:
            testlock.check_config(values, repo_root or config.PROJECT_ROOT)
        except testlock.LockRefused as exc:
            print(f"refused: {exc}", file=sys.stderr)
            return EXIT_REFUSED
    if sessions is None:
        from data.trading_calendar import trading_sessions
        sessions = trading_sessions()

    if folder is None:
        stamp = (clock() if clock else datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%S")
        input_hash = sha256_file(input_path)
        model = {"id": backend.model_id, "revision": backend.model_revision, "adapter_sha256": backend.adapter_sha256}
        chash = config_hash(template, model)
        root = Path(args.out_root) if args.out_root else config.LLM_OUTPUT_DIR
        root.mkdir(parents=True, exist_ok=True)
        folder = root / f"run_{stamp}_{input_hash[:8]}_{chash[:8]}"
        folder.mkdir()                                        # exist_ok is False: a second run never writes into the first one's folder
        _atomic_write(folder / "run.json", json.dumps({
            "input": str(input_path), "input_sha256": input_hash, "only": only,
            "template_file": None if template_arg in ("A", "C") else str(Path(template_arg).resolve()),
            "template_sha256": invariance.template_sha(template), "settings_sha256": invariance.settings_sha(backend.adapter_sha256), "symbol_master": str(master_path), "symbol_master_sha256": sha256_file(master_path), "template": template, "limit": limit,
            "code_commit": _commit(), "config_hash": chash, "model": model, "dry_run": bool(args.dry_run),
            "started_at": datetime.now(timezone.utc).isoformat()}, indent=1, sort_keys=True))
    if only == "test" and not earlier:       # recorded before the model reads the first item; a resume too, if the first start stopped before this
        testlock.record_start(testlock.runs_path(ledger_dir), folder.resolve(), {**values, "input_sha256": sha256_file(input_path), "code_commit": _commit()})
    done = _done_ids(folder)
    extractor = Extractor(backend, master, sessions, template_id=template, clock=clock)
    counts = {"event": 0, "non_event": 0, "dropped": 0, "refused": 0, "answer_cut": 0}
    pause = pause_fn or (gates.pause_reason if real else None)
    for item in items:
        if item.id in done:
            continue
        why = None if args.dry_run or pause is None else pause()
        if why:                                                 # the checkpoint is current; no events.parquet until the run is whole
            print(f"PAUSED: {why}; {len(done)} item(s) done. Exit {EXIT_PAUSED}; resume with --resume {folder}")
            return EXIT_PAUSED
        result = extractor.extract(item)
        if result.row is not None:
            _append(folder / "events.jsonl", _jsonable(result.row))
        _append(folder / "ledger.jsonl", {**result.ledger, "status": result.status, "reason": result.reason})
        done.add(item.id)
        _atomic_write(folder / "checkpoint.json", json.dumps({"done": sorted(done)}))
        counts[result.status] += 1
    n = _build_parquet(folder)
    print(f"{folder.name}: {len(items)} item(s); this pass {counts}; {n} event(s) in events.parquet")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
