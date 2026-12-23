"""R21-3: owner-approved re-parse of stored corporate-action rows (row 21 apply step). No network.

    python -m scripts.apply_corp_action_reparse build-approved --proposal PATH --sha256 HEX --expect-count N --out PATH
    python -m scripts.apply_corp_action_reparse apply --approved PATH [--dry-run] [--summary PATH]

build-approved (read-only on data/): takes the entries of the official proposal (scripts/propose_corp_action_reparse.py) with
check_combined == "consistent", finds each one's stored row by (ex_date, raw_subject), and records the stored (old) and re-parsed
(new) values of adjustment_factor and every PARSED_FIELDS column. The other entries are listed as `held` and are never applied.
Same inputs give a byte-identical file. Exit 0 written; 2 refused (nothing written).

apply: per symbol, sets exactly those fields of exactly those rows from `old` to `new`. A row already at `new` counts as
already_applied (idempotent rerun). Anything else fails the whole symbol and leaves its file untouched. The written file keeps
the stored Arrow schema and is re-read and compared with the original (row count, order, every other row and column) before it
replaces the original. --dry-run writes its check file to a system temp directory and never next to the data file.
Exit 0 all symbols applied or already applied; 1 a symbol failed; 2 the approved file is invalid (nothing written).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Callable

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from loguru import logger

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.apply_corp_action_correction import _typed_table, _write_table_atomic
from scripts.propose_corp_action_reparse import HISTORY_CUTOFF, PARSED_FIELDS, _git_head, _null, _same, default_reparse

APPROVED_BY = "owner, 2026-11-16, decision A (297 price-consistent changes only)"
FIELDS = ["adjustment_factor"] + PARSED_FIELDS
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_HELD_KEYS = ("symbol", "ex_date", "raw_subject", "new_factor", "check_combined", "no_price_reason")


class Refused(Exception):
    """build-approved refuses or the approved file is invalid: exit 2, nothing written."""


class SymbolFailed(Exception):
    """One symbol cannot be applied: its file stays untouched."""


# ---------------------------------------------------------------- helpers

def _sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _jsonval(v):
    """A stored or parsed value as JSON: missing -> null (never 0), numpy scalars -> Python."""
    if _null(v):
        return None
    if hasattr(v, "item"):
        v = v.item()
    if isinstance(v, float) and not math.isfinite(v):
        return None
    return v



def _date_str(v) -> str | None:
    return None if _null(v) else str(pd.Timestamp(v).date())


def _match(df: pd.DataFrame, ex_date: str, raw_subject: str) -> list:
    dates = pd.to_datetime(df["ex_date"]).map(_date_str)
    return list(df.index[(dates == ex_date) & (df["raw_subject"] == raw_subject)])


def _row_values(rec, fields=FIELDS) -> dict:
    return {f: _jsonval(rec.get(f)) for f in fields}


def _sort_key(e: dict):
    return (e["symbol"], e["ex_date"] or "", e["raw_subject"])


# ---------------------------------------------------------------- build-approved

def build_approved(proposal: Path, sha256: str, expect_count: int, actions_dir: Path, reparse: Callable = default_reparse,
                   head: str | None = None) -> dict:
    got = _sha256(proposal)
    if got != sha256.lower():
        raise Refused(f"proposal sha256 {got} differs from --sha256 {sha256}")
    changes = json.loads(Path(proposal).read_text(encoding="utf-8"))["changes"]
    selected = [c for c in changes if c.get("check_combined") == "consistent"]
    held_src = [c for c in changes if c.get("check_combined") != "consistent"]
    if len(selected) != expect_count:
        raise Refused(f"{len(selected)} entries have check_combined == 'consistent', --expect-count is {expect_count}")

    approved = []
    by_symbol: dict[str, list] = defaultdict(list)
    for c in selected:
        by_symbol[c["symbol"]].append(c)
    for symbol in sorted(by_symbol):
        path = actions_dir / f"{symbol}.parquet"
        if not path.exists():
            raise Refused(f"{symbol}: no stored corporate-actions file")
        df = pd.read_parquet(path)
        missing = [f for f in FIELDS + ["raw_subject", "ex_date"] if f not in df.columns]
        if missing:
            raise Refused(f"{symbol}: stored file lacks columns {missing}")
        for c in by_symbol[symbol]:
            where = f"{symbol} {c['ex_date']} {c['raw_subject']!r}"
            idx = _match(df, c["ex_date"], c["raw_subject"])
            if len(idx) != 1:
                raise Refused(f"{where}: {len(idx)} stored rows match (need exactly 1)")
            rec = df.loc[idx[0]].to_dict()
            old = _row_values(rec)
            if not _same(old["adjustment_factor"], c["old_factor"]):
                raise Refused(f"{where}: stored factor {old['adjustment_factor']} differs from the proposal's old_factor {c['old_factor']}")
            face = None if _null(rec.get("face_value")) else rec["face_value"]
            res = reparse(rec["raw_subject"], face)
            new = {"adjustment_factor": _jsonval(res.factor), **{f: _jsonval(res.fields.get(f)) for f in PARSED_FIELDS}}
            if not _same(new["adjustment_factor"], c["new_factor"]):
                raise Refused(f"{where}: re-parsed factor {new['adjustment_factor']} differs from the proposal's new_factor {c['new_factor']}")
            approved.append({"symbol": symbol, "ex_date": c["ex_date"], "raw_subject": c["raw_subject"], "kind": c["kind"],
                             "old": old, "new": new})
    held = [{k: c.get(k) for k in _HELD_KEYS} for c in held_src]
    return {"approved_by": APPROVED_BY, "proposal_sha256": got, "generated_from_commit": head or _git_head(),
            "history_cutoff": HISTORY_CUTOFF, "approved": sorted(approved, key=_sort_key), "held": sorted(held, key=_sort_key)}


# ---------------------------------------------------------------- apply
_TEXT_FIELDS = ("action_type", "parse_confidence")


def _plain_stem(symbol: str) -> bool:
    """True iff `symbol` names a file directly inside the actions dir: no separator, no drive or colon, not "." or "..". (R21-6)"""
    return (symbol not in (".", "..") and not any(c in symbol for c in "/\\:")
            and PureWindowsPath(symbol).name == symbol and PurePosixPath(symbol).name == symbol)


def load_approved(path: Path) -> dict:
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise Refused(f"cannot read approved file: {e}") from e
    if not isinstance(doc, dict) or not isinstance(doc.get("approved"), list) or not isinstance(doc.get("held"), list):
        raise Refused("approved file must be an object with 'approved' and 'held' lists")
    if not doc["approved"]:
        raise Refused("approved list is empty")
    # this command writes without a backup and knows only its own approval: a file of another kind must not get through it (CA-COMBINED round 3)
    rows = doc["approved"] + doc["held"] + (doc["added"] if isinstance(doc.get("added"), list) else [])
    if any(isinstance(e, dict) and e.get("kind") == "ca-combined" for e in rows):
        raise Refused("this is a ca-combined file: apply it with scripts.ca_correction only, approved or not")
    if doc.get("approved_by") != APPROVED_BY:
        raise Refused(f"approved_by is not this command's approval: {doc.get('approved_by')!r}")
    seen = set()
    for i, e in enumerate(doc["approved"]):
        if not isinstance(e, dict) or not isinstance(e.get("symbol"), str) or not e["symbol"].strip() \
                or not isinstance(e.get("raw_subject"), str) or not isinstance(e.get("ex_date"), str) or not _DATE_RE.match(e["ex_date"]):
            raise Refused(f"approved entry {i}: needs symbol, ex_date (YYYY-MM-DD) and raw_subject")
        if not _plain_stem(e["symbol"]):
            raise Refused(f"approved entry {i}: symbol {e['symbol']!r} is not a plain file name")
        for side in ("old", "new"):
            if not isinstance(e.get(side), dict) or set(e[side]) != set(FIELDS):
                raise Refused(f"approved entry {i}: '{side}' must have exactly the fields {FIELDS}")
        key = (e["symbol"], e["ex_date"], e["raw_subject"])
        if key in seen:
            raise Refused(f"approved entry {i}: duplicate {key}")
        seen.add(key)
    for i, h in enumerate(doc["held"]):
        if not isinstance(h, dict):
            raise Refused(f"held entry {i}: not an object")
        key = (h.get("symbol"), h.get("ex_date"), h.get("raw_subject"))
        if key in seen:
            raise Refused(f"held entry {i}: {key} is also in the approved list")
    return doc


def _build_table(stored: pa.Schema, df: pd.DataFrame) -> pa.Table:
    return _typed_table(stored, df)


def _all_same(rec: dict, values: dict) -> bool:
    return all(_same(rec.get(f), values[f]) for f in FIELDS)


def _check_written(tmp: Path, original: pa.Table, changed: dict[int, dict]) -> None:
    """The written file must equal the original except the listed fields of the changed rows, which must equal `new`."""
    got = pq.read_table(tmp)
    if got.num_rows != original.num_rows or got.schema.names != original.schema.names:
        raise SymbolFailed("written file differs in row count or columns")
    for name in original.schema.names:
        o_type, g_type = original.schema.field(name).type, got.schema.field(name).type
        if name not in FIELDS:
            if g_type != o_type or not got[name].equals(original[name]):
                raise SymbolFailed(f"written file differs in column {name}")
        elif o_type != pa.null() and g_type != o_type:
            raise SymbolFailed(f"written file changed the type of column {name}")
        elif o_type == pa.null() and g_type != pa.null():          # R21-6: a null-typed column takes the value's proper type
            ok = pa.types.is_string(g_type) or pa.types.is_large_string(g_type) if name in _TEXT_FIELDS else pa.types.is_floating(g_type)
            if not ok:
                raise SymbolFailed(f"written file gave the null-typed column {name} the type {g_type}")
    o_rows, g_rows = original.select(FIELDS).to_pylist(), got.select(FIELDS).to_pylist()
    for i, (o, g) in enumerate(zip(o_rows, g_rows)):
        want = changed.get(i, o)
        if not all(_same(g[f], want[f]) for f in FIELDS):
            raise SymbolFailed(f"written file row {i} differs from the expected values")


def _apply_symbol(path: Path, entries: list[dict], dry_run: bool) -> dict:
    symbol = path.stem
    out = {"symbol": symbol, "status": "failed", "reason": None, "applied": 0, "already_applied": 0,
           "kinds": dict(Counter(e.get("kind") for e in entries))}
    try:
        if not path.exists():
            raise SymbolFailed("no stored corporate-actions file")
        original = pq.read_table(path)
        df = original.to_pandas()
        missing = [f for f in FIELDS if f not in df.columns]
        if missing:
            raise SymbolFailed(f"stored file lacks columns {missing}")
        changed: dict[int, dict] = {}
        for e in entries:
            where = f"{e['ex_date']} {e['raw_subject']!r}"
            idx = _match(df, e["ex_date"], e["raw_subject"])
            if len(idx) != 1:
                raise SymbolFailed(f"{where}: {len(idx)} stored rows match (need exactly 1)")
            pos = df.index.get_loc(idx[0])
            if pos in changed:
                raise SymbolFailed(f"{where}: row already targeted by another entry")
            rec = df.loc[idx[0]].to_dict()
            if _all_same(rec, e["old"]):
                changed[pos] = e["new"]
                out["applied"] += 1
            elif _all_same(rec, e["new"]):
                out["already_applied"] += 1
            else:
                bad = [f for f in FIELDS if not (_same(rec.get(f), e["old"][f]) or _same(rec.get(f), e["new"][f]))]
                raise SymbolFailed(f"{where}: stored values equal neither old nor new in every field"
                                   f" (fields equal to neither: {bad or 'none; a mix of old and new'})")
        if changed:
            work = df.copy()
            for pos, new in changed.items():
                for f in FIELDS:
                    v = new[f]
                    if v is None and work[f].dtype.kind == "f":
                        v = float("nan")                              # a missing value in a float column: NaN -> Arrow null
                    work.iat[pos, work.columns.get_loc(f)] = v
            table = _build_table(original.schema, work)
            check = lambda tmp: _check_written(tmp, original, changed)       # noqa: E731
            if dry_run:
                # the check file is outside data/; a Windows lock on it (scanner/indexer) when cleaning up is not a symbol failure
                with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
                    tmp = Path(d) / path.name
                    pq.write_table(table, tmp, compression="snappy")
                    check(tmp)
            else:
                _write_table_atomic(table, path, verify=check)
        out["status"] = "applied" if out["applied"] else "already_applied"
    except Exception as exc:                                                 # noqa: BLE001
        out.update(status="failed", reason=f"{type(exc).__name__}: {exc}"[:300], applied=0)
    return out


def apply(doc: dict, approved_sha: str, actions_dir: Path, dry_run: bool) -> dict:
    by_symbol: dict[str, list] = defaultdict(list)
    for e in doc["approved"]:
        by_symbol[e["symbol"]].append(e)
    symbols = [_apply_symbol(actions_dir / f"{s}.parquet", by_symbol[s], dry_run) for s in sorted(by_symbol)]
    counts = {"symbols": len(symbols), **{st: sum(s["status"] == st for s in symbols) for st in ("applied", "already_applied", "failed")}}
    counts.update(entries=len(doc["approved"]), entries_applied=sum(s["applied"] for s in symbols),
                  entries_already_applied=sum(s["already_applied"] for s in symbols),
                  held_not_applied=len(doc["held"]))
    by_kind = Counter(e.get("kind") for e in doc["approved"])
    return {"dry_run": dry_run, "approved_sha256": approved_sha, "counts": counts, "by_kind": dict(by_kind), "symbols": symbols}


# ---------------------------------------------------------------- CLI

def main(argv=None, *, reparse: Callable = default_reparse, actions_dir: Path | None = None, head: str | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build-approved")
    b.add_argument("--proposal", type=Path, required=True)
    b.add_argument("--sha256", required=True)
    b.add_argument("--expect-count", type=int, required=True)
    b.add_argument("--out", type=Path, required=True)
    a = sub.add_parser("apply")
    a.add_argument("--approved", type=Path, required=True)
    a.add_argument("--dry-run", action="store_true")
    a.add_argument("--summary", type=Path, default=None, help="default: <config.LOG_DIR>/row21/apply_summary.json")
    args = ap.parse_args(argv)
    import config
    actions_dir = actions_dir or config.CORPORATE_ACTIONS_DIR

    if args.cmd == "build-approved":
        try:
            doc = build_approved(args.proposal, args.sha256, args.expect_count, actions_dir, reparse, head)
        except (Refused, OSError, ValueError, KeyError) as exc:
            logger.error("refused: {}", exc)
            logger.error("approved file NOT written")
            return 2
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(doc, indent=1, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
        logger.info("approved {} entries in {} symbols ({}); held {}; written: {}", len(doc["approved"]),
                    len({e["symbol"] for e in doc["approved"]}), dict(Counter(e["kind"] for e in doc["approved"])),
                    len(doc["held"]), args.out)
        return 0

    try:
        doc = load_approved(args.approved)
    except Refused as exc:
        logger.error("approved file rejected: {}", exc)
        return 2
    summary = apply(doc, _sha256(args.approved), actions_dir, args.dry_run)
    for s in summary["symbols"]:
        if s["status"] == "failed":
            logger.error("FAILED {}: {}", s["symbol"], s["reason"])
    summary_path = args.summary or (config.LOG_DIR / "row21" / "apply_summary.json")
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(json.dumps(summary, indent=1, allow_nan=False) + "\n", encoding="utf-8")
    logger.info("{}symbols {}; by kind {}; summary: {}", "DRY RUN (nothing replaced): " if args.dry_run else "",
                summary["counts"], summary["by_kind"], summary_path)
    return 1 if summary["counts"]["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
