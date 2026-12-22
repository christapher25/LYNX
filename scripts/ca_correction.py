"""CA-COMBINED item 5: the correction file for D-3, D-11 and VERTOZ, and its apply step. PREPARED, NOT RUN: applying needs the owner's answer.

    python -m scripts.ca_correction build --held <HELD-ACTIONS-evidence.csv> --combined <CA-COMBINED-evidence.csv> --out-dir <outside data/>
    python -m scripts.ca_correction approve --file <ca_correction.json> --record "OWNER APPROVED <date> <words>"
    python -m scripts.ca_correction apply --approved <ca_correction.json> --backup-dir <outside data/> [--dry-run]

`build` is read-only on data/. It writes ca_correction.json in the format of the row 21 apply (old and new values of the stored rows, so
scripts.history_guard --expected-reparse reads it as it is) and ca_additions_expected.json (--expected-changes) for rows that do not exist.
`apply` changes a row only if it holds its old values, keeps a copy of every file it touches, writes atomically and is a no-op when rerun.
It runs only after `approve` has recorded "OWNER APPROVED <date> <words>" and the
hash of the rows: an empty mark, another wording or a file changed afterwards is refused. Rebuild and guard are separate, existing steps.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import os
import shutil
import sys
from datetime import date
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts import apply_corp_action_reparse as R  # noqa: E402
from scripts.apply_corp_action_correction import _typed_table, _write_table_atomic  # noqa: E402
from scripts.propose_corp_action_reparse import HISTORY_CUTOFF, PARSED_FIELDS, default_reparse  # noqa: E402

NOT_APPROVED = "NOT APPROVED YET: owner decisions D-3, D-11 and VERTOZ"
TOLERANCE = 0.005
Refused = R.Refused
_APPROVAL = re.compile(r"OWNER APPROVED (\d{4}-\d{2}-\d{2}) \S.*")

# (symbol, ex_date) -> values for a row no parser can read; none is needed since consolidations are read
MANUAL: dict = {}
# no record row exists: taken from the announcement quoted in HELD-ACTIONS line 24 (NSE's own previous close confirms 10)
ADDITIONS = [{"symbol": "CCAVENUE", "ex_date": "2026-10-19", "action_type": "split", "adjustment_factor": 10.0, "face_value_from": 1.0,
              "face_value_to": 10.0, "isin": "INE483S01020", "line": "D-3 CCAVENUE",
              "raw_subject": "Consolidation of equity shares from Re. 1/- each to Rs.10/- each"}]      # the announcement's words only: approval lives in approved_by


def _new_values(symbol: str, day: str, rec: dict, manual: dict) -> dict:
    if (symbol, day) in manual:
        out = {f: None for f in PARSED_FIELDS}
        out.update(manual[(symbol, day)])
        return out
    res = default_reparse(rec["raw_subject"], None if pd.isna(rec.get("face_value")) else rec["face_value"])
    return {"adjustment_factor": R._jsonval(res.factor), **{f: R._jsonval(res.fields.get(f)) for f in PARSED_FIELDS}}


def rows_sha256(doc: dict) -> str:
    """The hash of what would be changed: taken when the owner's answer is recorded, checked by apply."""
    rows = {"approved": doc.get("approved"), "added": doc.get("added"), "history_cutoff": doc.get("history_cutoff")}
    return hashlib.sha256(json.dumps(rows, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def _is_approval(record) -> bool:
    """Only "OWNER APPROVED <YYYY-MM-DD> <the owner's words>" counts; anything else, including nothing, does not."""
    m = _APPROVAL.fullmatch(record.strip()) if isinstance(record, str) else None
    if not m:
        return False
    try:
        date.fromisoformat(m[1])
    except ValueError:
        return False
    return True


def approve(doc: dict, record: str) -> dict:
    """Record the owner's answer with the hash of the rows it approves."""
    if not _is_approval(record):
        raise Refused(f"no approval record: write 'OWNER APPROVED <YYYY-MM-DD> <words>', got {record!r}")
    doc["approved_by"], doc["approved_rows_sha256"] = record.strip(), rows_sha256(doc)
    return doc


def select(held: pd.DataFrame, combined: pd.DataFrame, skip: list, additions: list) -> tuple[list, list, list]:
    """(lines, additions, left out). A --skip that matches no line is refused: a mistyped refusal must not stay in the file."""
    everything = lines_from(held, combined)
    known = {f"{x[1]}:{x[2]}" for x in everything} | {f"{a['symbol']}:{a['ex_date']}" for a in additions}
    unknown = sorted(set(skip) - known)
    if unknown:
        raise Refused(f"--skip matches no line (SYMBOL:YYYY-MM-DD, exact case): {unknown}")
    lines = [x for x in everything if f"{x[1]}:{x[2]}" not in skip and x[1] != "CCAVENUE"]
    kept = [a for a in additions if f"{a['symbol']}:{a['ex_date']}" not in skip]
    return lines, kept, sorted(set(skip))


def build(lines: list, actions_dir: Path, rows_before, manual: dict = MANUAL, additions: list = ADDITIONS) -> dict:
    """lines: (line label, symbol, ex_date, total factor the ex date must end up with). rows_before(symbol, day) -> price rows under that
    symbol before the day. Any line the stored rows cannot reach refuses the whole build."""
    approved, problems = [], []
    for label, symbol, day, total in lines:
        path = Path(actions_dir) / f"{symbol}.parquet"
        frame = pd.read_parquet(path) if path.exists() else pd.DataFrame(columns=["ex_date", "raw_subject"])
        rows = frame[pd.to_datetime(frame["ex_date"]).dt.strftime("%Y-%m-%d") == day]
        if not len(rows):
            problems.append(f"{label} {symbol} {day}: no stored row")
            continue
        product, mine = 1.0, []
        for rec in rows.to_dict("records"):
            old = R._row_values(rec)
            new = _new_values(symbol, day, rec, manual)
            # only a row whose factor changes is touched; a row the parser cannot read keeps its factor unless the line removes it
            if new["adjustment_factor"] is None and abs(total - 1) > TOLERANCE:
                new = old
            if new["adjustment_factor"] != old["adjustment_factor"]:
                mine.append({"symbol": symbol, "ex_date": day, "raw_subject": rec["raw_subject"], "kind": "ca-combined", "line": label,
                             "old": old, "new": new})
            product *= new["adjustment_factor"] if new["adjustment_factor"] is not None else 1.0
        if abs(product / total - 1) > TOLERANCE:
            problems.append(f"{label} {symbol} {day}: the rows would give {product:.6g}, the line says {total:.6g}")
        elif not mine:
            problems.append(f"{label} {symbol} {day}: nothing to change")
        else:
            effect = "applies" if rows_before(symbol, day) else f"no effect: no price rows under {symbol} before {day}"
            approved += [dict(e, effect=effect) for e in mine]
    if problems:
        raise Refused("; ".join(problems))
    added = [dict(a, effect="applies" if rows_before(a["symbol"], a["ex_date"]) else
                  f"no effect: no price rows under {a['symbol']} before {a['ex_date']}") for a in additions]
    return {"approved_by": NOT_APPROVED, "history_cutoff": HISTORY_CUTOFF, "approved": sorted(approved, key=R._sort_key), "held": [], "added": added}


def additions_expected(doc: dict) -> dict:
    """The added rows as history_guard --expected-changes reads them. `kind` makes the older apply command refuse the file."""
    return {"kind": "ca-combined", "history_cutoff": doc["history_cutoff"],
            "actions": [{k: x[k] for k in ("symbol", "ex_date", "action_type", "adjustment_factor")} for x in doc["added"]]}


def _add_row(path: Path, entry: dict, dry_run: bool) -> str:
    table = pq.read_table(path)
    df = table.to_pandas()
    same = df[(pd.to_datetime(df["ex_date"]) == pd.Timestamp(entry["ex_date"])) & (df["raw_subject"] == entry["raw_subject"])]
    if len(same):
        if len(same) == 1 and same["adjustment_factor"].iloc[0] == entry["adjustment_factor"]:
            return "present"
        raise R.SymbolFailed("a row with this date and subject holds another factor")
    if (df.loc[pd.to_datetime(df["ex_date"]) == pd.Timestamp(entry["ex_date"]), "adjustment_factor"].notna()).any():
        raise R.SymbolFailed("the ex date already carries a factor: adding would apply it twice")
    row = {c: entry.get(c) for c in df.columns}
    row.update(symbol=entry["symbol"], ex_date=pd.Timestamp(entry["ex_date"]), parse_confidence="high")
    merged = pd.concat([df, pd.DataFrame([row])[list(df.columns)].astype(df.dtypes.to_dict(), errors="ignore")], ignore_index=True)
    if not dry_run:
        _write_table_atomic(_typed_table(table.schema, merged.sort_values("ex_date", kind="stable").reset_index(drop=True)), path)
    return "added"


def _backup(source: Path, backup_dir: Path) -> None:
    """A checked copy of the original, listed with its SHA-256 and never replaced. Raises SymbolFailed if a good copy cannot be had."""
    target, listing = backup_dir / source.name, backup_dir / "originals.sha256"
    backup_dir.mkdir(parents=True, exist_ok=True)
    listed = dict(reversed(line.split("  ", 1)) for line in listing.read_text(encoding="utf-8").splitlines()) if listing.exists() else {}
    if target.exists():
        try:
            pq.read_table(target)
        except Exception as exc:
            raise R.SymbolFailed(f"the backup {target.name} cannot be read; it is not replaced") from exc
        if listed.get(target.name, R._sha256(target)) != R._sha256(target):
            raise R.SymbolFailed(f"the backup {target.name} differs from its listed hash; it is not replaced")
    else:
        tmp = backup_dir / (source.name + ".tmp")
        shutil.copy2(source, tmp)
        if R._sha256(tmp) != R._sha256(source):
            tmp.unlink()
            raise R.SymbolFailed(f"the backup copy of {source.name} differs from the original")
        os.replace(tmp, target)
    if target.name not in listed:
        listed[target.name] = R._sha256(target)
        part = backup_dir / "originals.sha256.tmp"
        part.write_text("".join(f"{h}  {n}\n" for n, h in sorted(listed.items())), encoding="utf-8")
        os.replace(part, listing)


def apply(doc: dict, actions_dir: Path, backup_dir: Path, dry_run: bool) -> dict:
    if not dry_run:
        if not _is_approval(doc.get("approved_by")):
            raise Refused("no owner approval in the file: record the owner's answer with the approve command first")
        if doc.get("approved_rows_sha256") != rows_sha256(doc):
            raise Refused("the rows were changed after the approval (or no hash was recorded): approve the file again")
    actions_dir, backup_dir = Path(actions_dir), Path(backup_dir)
    symbols = sorted({e["symbol"] for e in doc["approved"]} | {a["symbol"] for a in doc.get("added", [])})
    out = {"dry_run": dry_run, "changed": 0, "already": 0, "added": 0, "failed": 0, "failures": []}
    for symbol in symbols:
        path = actions_dir / f"{symbol}.parquet"
        if not R._plain_stem(symbol) or not path.exists():
            out["failed"] += 1
            out["failures"].append(f"{symbol}: no stored corporate-actions file")
            continue
        if not dry_run:
            try:
                _backup(path, backup_dir)
            except Exception as exc:                                                 # noqa: BLE001
                out["failed"] += 1
                out["failures"].append(f"{symbol}: {type(exc).__name__}: {exc}"[:300])
                continue
        entries = [e for e in doc["approved"] if e["symbol"] == symbol]
        if entries:
            res = R._apply_symbol(path, entries, dry_run)
            if res["status"] == "failed":
                out["failed"] += 1
                out["failures"].append(f"{symbol}: {res['reason']}")
                continue
            out["changed"] += res["applied"]
            out["already"] += res["already_applied"]
        for a in (a for a in doc.get("added", []) if a["symbol"] == symbol):
            try:
                status = _add_row(path, a, dry_run)
                out["added" if status == "added" else "already"] += 1
            except Exception as exc:                                                 # noqa: BLE001
                out["failed"] += 1
                out["failures"].append(f"{symbol}: {type(exc).__name__}: {exc}"[:300])
    return out


def lines_from(held: pd.DataFrame, combined: pd.DataFrame) -> list:
    """D-3 = HELD-ACTIONS section A plus VERTOZ 2025; D-11 = CA-COMBINED groups A and R plus RADIOCITY and TVSHLTD (factor 1)."""
    d3 = held[(held["section"] == "A") | ((held["symbol"] == "VERTOZ") & (held["stated_factor"] == 10))]
    out = [("D-3", r.symbol, str(r.ex_date) if isinstance(r.ex_date, str) else str(r.measured_on), float(r.stated_factor)) for r in d3.itertuples()]
    extra = combined["symbol"].isin(["RADIOCITY", "TVSHLTD"]) & (combined["group"] == "C")
    out += [("D-11", r.symbol, str(r.ex_date), float(r.stated_factor)) for r in combined[combined["group"].isin(["A", "R"]) | extra].itertuples()]
    return out


def main(argv=None) -> int:
    import config
    from scripts.held_actions_evidence import check_out_dir
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--held", type=Path, required=True)
    b.add_argument("--combined", type=Path, required=True)
    b.add_argument("--out-dir", type=Path, required=True)
    b.add_argument("--skip", action="append", default=[], help="SYMBOL:YYYY-MM-DD of a line the owner refused (repeatable)")
    p = sub.add_parser("approve", help="record the owner's answer in the file")
    p.add_argument("--file", type=Path, required=True)
    p.add_argument("--record", required=True, help="OWNER APPROVED <YYYY-MM-DD> <words>")
    a = sub.add_parser("apply")
    a.add_argument("--approved", type=Path, required=True)
    a.add_argument("--backup-dir", type=Path, required=True)
    a.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    if args.cmd == "approve":
        try:
            doc = approve(json.loads(args.file.read_text(encoding="utf-8")), args.record)
        except (Refused, OSError, ValueError) as exc:
            print(f"refused: {exc}")
            return 2
        args.file.write_text(json.dumps(doc, indent=1, allow_nan=False) + "\n", encoding="utf-8")
        print(f"recorded; rows sha256 {doc['approved_rows_sha256']}")
        return 0

    if args.cmd == "apply":
        try:
            result = apply(json.loads(args.approved.read_text(encoding="utf-8")), config.CORPORATE_ACTIONS_DIR,
                           check_out_dir(args.backup_dir), args.dry_run)
        except (Refused, OSError, ValueError, KeyError) as exc:
            print(f"refused: {exc}")
            return 2
        print(json.dumps(result, indent=1))
        if result["failed"]:
            print("The failed symbols were left untouched; every other symbol in the file was applied.")
        return 1 if result["failed"] else 0

    def rows_before(symbol: str, day: str) -> int:
        f = Path(config.ADJUSTED_PRICES_DIR) / f"{symbol}.parquet"
        return int((pd.read_parquet(f, columns=["DATE"])["DATE"] < pd.Timestamp(day)).sum()) if f.exists() else 0

    out = check_out_dir(args.out_dir)
    try:
        lines, additions, left_out = select(pd.read_csv(args.held), pd.read_csv(args.combined), args.skip, ADDITIONS)
        print(f"left out on request: {left_out or 'nothing'}")
        doc = build(lines, config.CORPORATE_ACTIONS_DIR, rows_before, additions=additions)
    except Refused as exc:
        print(f"refused: {exc}")
        return 2
    out.mkdir(parents=True, exist_ok=True)
    (out / "ca_correction.json").write_text(json.dumps(doc, indent=1, allow_nan=False) + "\n", encoding="utf-8")
    (out / "ca_additions_expected.json").write_text(json.dumps(additions_expected(doc), indent=1) + "\n", encoding="utf-8")
    silent = sorted({f"{e['symbol']} {e['ex_date']}" for e in doc["approved"] + doc["added"] if e["effect"] != "applies"})
    print(f"lines {len(lines) + len(additions)}, rows changed {len(doc['approved'])}, rows added {len(doc['added'])}, no effect: {silent}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
