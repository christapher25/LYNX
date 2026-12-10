"""
Command-line labeller for announcements (R27-L0). Read docs/llm/LABELING_GUIDE.md before using it.

    python tools/labeling/label.py --labeller AB              # items.csv -> labels_AB.csv in config.LABELING_DIR
    python tools/labeling/label.py --labeller CD --double-only

Shows one item at a time, checks every value against the fixed vocabularies, requires source_span to be an exact substring of the text, saves after
each item (temporary file, then rename) and resumes where it stopped. Standard library only; no network, no model.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import config

# v6 section 7.2: "event_type: one of about 18"
EVENT_TYPES = ("results_beat", "results_miss", "guidance_up", "guidance_down", "order_win", "capex_announcement", "rating_upgrade",
               "rating_downgrade", "regulatory_action", "promoter_buy", "promoter_sell", "pledge_increase", "pledge_release", "mna",
               "litigation", "management_change", "qip_fundraise", "other")
POLARITIES = {"-": "-1", "0": "0", "+": "1"}      # key typed -> stored value
MAGNITUDES = ("minor", "material", "transformative")
HORIZONS = ("immediate", "short", "medium", "long")
EVENT_FIELDS = ("event_type", "polarity", "magnitude", "horizon", "source_span")
SAVE_TRIES, RETRY_SECONDS = 3, 0.5      # a spreadsheet or a virus scanner may hold the file for a moment
OUT_COLUMNS = ("item_id", "labeller", "is_event", *EVENT_FIELDS, "flag", "note", "labelled_at")


class Quit(Exception):
    pass


class Skip(Exception):
    pass


def validate(row: dict, text: str) -> list[str]:
    """Every problem with one label against its announcement text; [] means valid."""
    if row.get("is_event") == "no":
        return [f"{f} must be empty when there is no event" for f in EVENT_FIELDS if row.get(f)]
    if row.get("is_event") != "yes":
        return ["is_event must be yes or no"]
    errors = [f"{field} must be one of {', '.join(allowed)}" for field, allowed in
              (("event_type", EVENT_TYPES), ("polarity", tuple(POLARITIES.values())), ("magnitude", MAGNITUDES), ("horizon", HORIZONS))
              if row.get(field) not in allowed]
    span = row.get("source_span") or ""
    if not span.strip() or span not in text:
        errors.append("source_span must be copied exactly from the text")
    return errors


def read_csv(path: Path) -> tuple[list[str], list[dict]]:
    csv.field_size_limit(10_000_000)
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        return list(reader.fieldnames or []), list(reader)


def load_items(path: Path) -> list[dict]:
    columns, rows = read_csv(path)
    if not {"item_id", "text"} <= set(columns):
        raise ValueError(f"{path}: needs the columns item_id and text")
    if len({r["item_id"] for r in rows}) != len(rows):
        raise ValueError(f"{path}: item_id values are not unique")
    return rows


def load_done(path: Path, items: list[dict], labeller: str) -> list[dict]:
    """The labels already in `path`. Anything that does not match this input and labeller is refused, never rewritten."""
    if not path.exists():
        return []
    columns, rows = read_csv(path)
    if columns != list(OUT_COLUMNS):
        raise ValueError(f"{path}: unexpected columns {columns}")
    texts = {r["item_id"]: r["text"] for r in items}
    seen: set[str] = set()
    for r in rows:
        if r["item_id"] not in texts or r["item_id"] in seen:
            raise ValueError(f"{path}: item {r['item_id']} is unknown or repeated")
        if r["labeller"] != labeller:
            raise ValueError(f"{path}: holds labels by {r['labeller']}, not {labeller}; use another --out")
        problems = validate(r, texts[r["item_id"]])
        if problems:
            raise ValueError(f"{path}: item {r['item_id']}: {'; '.join(problems)}")
        seen.add(r["item_id"])
    return rows


def _spellings(path: Path) -> list[Path]:
    """A path as written (absolute, ".." removed) and with every link followed; case ignored where the file system ignores it."""
    return [Path(os.path.normcase(p)) for p in (os.path.abspath(path), os.path.realpath(path))]


def _protected() -> list[Path]:
    """data/raw and the corpus folders in it. In a linked worktree each corpus is a junction into the main checkout, so the folder
    it points to (and that checkout's data/raw) is protected too."""
    raw = Path(config.RAW_DATA_DIR)
    folders = [raw, Path(config.ANNOUNCEMENTS_DIR)]
    if raw.is_dir():
        folders += [child for child in raw.iterdir() if child.is_dir()]
    roots = [root for folder in folders for root in _spellings(folder)]
    return roots + [r.parent for r in roots if r.parent.name == os.path.normcase(raw.name)]


def check_out_path(out: Path, source: Path) -> None:
    """Refuses an output that is the input, or lies inside the source folder or data/raw, however the path is spelled."""
    spellings = _spellings(out)
    if spellings[1] == _spellings(source)[1]:
        raise ValueError("the output file must not be the input file")
    forbidden = _protected() + (_spellings(source) if Path(source).is_dir() else [])
    for root in forbidden:
        if any(s.is_relative_to(root) for s in spellings):
            raise ValueError(f"nothing is written under {root}")
    resolved = spellings[1]
    if not any(resolved.is_relative_to(r) for r in _spellings(Path(config.LABELING_DIR))):
        repo = next((p for p in resolved.parents if (p / ".git").exists()), None)
        if repo:
            raise ValueError(f"{out} is inside the repository {repo}; use {config.LABELING_DIR} or a folder outside it")


def _write(path: Path, rows: list[dict]) -> None:
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=OUT_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
        f.flush()
        os.fsync(f.fileno())


def save(path: Path, rows: list[dict]) -> None:
    """Atomic: the old file stays whole until the new one has replaced it."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    _write(tmp, rows)
    os.replace(tmp, path)


def unsaved_path(path: Path) -> Path:
    return path.with_name(path.stem + ".unsaved.csv")


def persist(path: Path, rows: list[dict], ask, say) -> None:
    """save() that never loses work: retries, then asks. On quitting, the labels go to a second file that the next run takes up."""
    while True:
        for attempt in range(SAVE_TRIES):
            try:
                save(path, rows)
                return
            except OSError as error:
                problem = error
                if attempt + 1 < SAVE_TRIES:
                    time.sleep(RETRY_SECONDS)
        say(f"\nCannot save {path}: {problem}\nClose it if another program has it open. Your labels are still here.")
        try:
            reply = ask("Press Enter to try again, or :q to quit: ").strip().lower()
        except (KeyboardInterrupt, EOFError):
            reply = ":q"
        if reply == ":q":
            try:
                _write(unsaved_path(path), rows)
            except OSError as error:
                say(f"Cannot write {unsaved_path(path)} either: {error}")
                continue
            say(f"Labels kept in {unsaved_path(path)}; the next run takes them up.")
            raise Quit


def _prompt(ask, say, question: str, parse):
    """Asks until `parse` returns a value (not None). :q stops the session, :s leaves the item for later."""
    while True:
        reply = ask(question)
        command = reply.strip().lower()
        if command == ":q":
            raise Quit
        if command == ":s":
            raise Skip
        value = parse(reply)
        if value is not None:
            return value
        say("  not accepted, try again")


def _choice(options):
    def parse(reply: str):
        reply = reply.strip().lower()
        if reply.isdigit() and 1 <= int(reply) <= len(options):
            return options[int(reply) - 1]
        return reply if reply in options else None
    return parse


def _menu(options) -> str:
    return "  ".join(f"{i} {name}" for i, name in enumerate(options, 1))


def ask_label(item: dict, ask, say) -> dict:
    text = item["text"]
    yes_no = lambda reply: {"y": "yes", "n": "no"}.get(reply.strip().lower())
    row = dict.fromkeys(EVENT_FIELDS, "")
    row["is_event"] = _prompt(ask, say, "Is this an event? y/n: ", yes_no)
    if row["is_event"] == "yes":
        say(_menu(EVENT_TYPES))
        row["event_type"] = _prompt(ask, say, "Event type (number or name): ", _choice(EVENT_TYPES))
        row["polarity"] = _prompt(ask, say, "Polarity  + / 0 / - : ", lambda reply: POLARITIES.get(reply.strip()))
        row["magnitude"] = _prompt(ask, say, f"Magnitude  {_menu(MAGNITUDES)}: ", _choice(MAGNITUDES))
        row["horizon"] = _prompt(ask, say, f"Horizon  {_menu(HORIZONS)}: ", _choice(HORIZONS))

        def span(reply: str):
            quote = text if reply.strip() == "=" else reply.strip()
            return quote if quote and quote in text else None
        row["source_span"] = _prompt(ask, say, "source_span (paste the exact words, or = for the whole text): ", span)
    row["flag"] = _prompt(ask, say, "Flag a doubt? y/n: ", yes_no)
    row["note"] = _prompt(ask, say, "Note (Enter for none): ", str.strip)
    return row


def run(items_path: Path, out_path: Path, labeller: str, ask=input, say=print, double_only: bool = False) -> int:
    """Labels the pending items in input order. Returns how many rows the output holds."""
    items_path, out_path, labeller = Path(items_path), Path(out_path), labeller.strip()
    if not labeller:
        raise ValueError("--labeller must not be empty")
    check_out_path(out_path, items_path)
    items = load_items(items_path)
    done = load_done(out_path, items, labeller)
    rescue = unsaved_path(out_path)
    if rescue.exists():
        kept = load_done(rescue, items, labeller)
        if not {r["item_id"] for r in done} <= {r["item_id"] for r in kept}:
            raise ValueError(f"{rescue} and {out_path} hold different items; keep one and remove the other")
        done = kept
        try:
            persist(out_path, done, ask, say)
        except Quit:
            return len(done)
        rescue.unlink()
    labelled = {r["item_id"] for r in done}
    wanted = [i for i in items if not double_only or i.get("double") == "yes"]
    pending = [i for i in wanted if i["item_id"] not in labelled]
    say(f"{len(wanted) - len(pending)} of {len(wanted)} done, {len(pending)} to go.  :s skip  :q quit")
    try:
        for number, item in enumerate(pending, len(wanted) - len(pending) + 1):
            say(f"\n--- {number} of {len(wanted)} ---")
            say("  ".join(str(item.get(k, "")) for k in ("ticker", "published_at", "category")).strip())
            say(item["text"])
            try:
                row = ask_label(item, ask, say)
            except Skip:
                continue
            row.update(item_id=item["item_id"], labeller=labeller, labelled_at=dt.datetime.now().isoformat(timespec="seconds"))
            done.append(row)
            persist(out_path, done, ask, say)
    except (Quit, KeyboardInterrupt, EOFError):
        say("\nStopped. Finished items are saved.")
    return len(done)


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("--labeller", required=True, help="your initials")
    parser.add_argument("--items", type=Path, default=Path(config.LABELING_DIR) / "items.csv")
    parser.add_argument("--out", type=Path, help="default: labels_<labeller>.csv beside the items file")
    parser.add_argument("--double-only", action="store_true", help="only the subset that a second person also labels")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")      # a console without the rupee sign must not crash the session
    out = args.out or args.items.with_name(f"labels_{args.labeller.strip()}.csv")
    run(args.items, out, args.labeller, double_only=args.double_only)


if __name__ == "__main__":
    main()
