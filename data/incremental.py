"""R26c: the shared contract of the daily incremental rebuild.

Each downstream step may, on the daily path only, compute just the new day D for every symbol and append it to the existing per-symbol file, and recompute the
FULL history only for the symbols whose corporate actions changed (and for any symbol whose preconditions it cannot prove). The weekly refresh keeps the full
rebuild: it is the safety net, and it is what the incremental result must equal.

Three pieces live here so every block uses the same rules:
 - the WATERMARK: <output dir>/_built_through.json holds the last day a step's output is complete through. A full rebuild writes it; an incremental run
   proves it equals the previous session (or D itself, on a rerun) before it appends anything. A missing or older watermark means a gap or an unknown
   state, so the step runs FULL (never a silent skip).
 - the CHANGED-SYMBOLS file written by the daily job from D's corporate-action step.
 - `Fallback`: a reason string; every full-path decision is logged with it.
Writes are atomic through data.ingest_common.write_parquet_atomic; nothing is deleted.
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from datetime import date
from pathlib import Path

import pandas as pd
from loguru import logger

WATERMARK = "_built_through.json"
INPUTS = "_inputs.json"
ROWS = "_symbol_rows.json"       # per symbol [row count, last date] of its file when the watermark was written


def read_watermark(out_dir: Path) -> date | None:
    try:
        raw = json.loads((Path(out_dir) / WATERMARK).read_text(encoding="utf-8"))
        return date.fromisoformat(raw["built_through"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def write_watermark(out_dir: Path, day) -> None:
    """Atomic: a temp file in the same folder, then os.replace."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=WATERMARK + ".", suffix=".tmp", dir=out_dir)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"built_through": pd.Timestamp(day).date().isoformat()}, fh)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, out_dir / WATERMARK)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_rows(out_dir: Path) -> dict:
    """{symbol: [rows, last date or None]}; empty when there is no readable record."""
    try:
        raw = json.loads((Path(out_dir) / ROWS).read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        return {}


def write_rows(out_dir: Path, record: dict) -> None:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp = out_dir / (ROWS + ".tmp")
    tmp.write_text(json.dumps(record, sort_keys=True), encoding="utf-8")
    os.replace(tmp, out_dir / ROWS)


def input_hashes(directory: Path, upto) -> dict[str, str]:
    """{date stem: sha256} of every dated input file up to and including `upto`. For blocks whose older rows depend on older input files."""
    last = pd.Timestamp(upto).date().isoformat()
    return {p.stem: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(Path(directory).glob("*.parquet")) if len(p.stem) == 10 and p.stem <= last}


def read_inputs(out_dir: Path) -> dict | None:
    try:
        raw = json.loads((Path(out_dir) / INPUTS).read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else None
    except (OSError, ValueError):
        return None


def write_inputs(out_dir: Path, record: dict) -> None:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp = out_dir / (INPUTS + ".tmp")
    tmp.write_text(json.dumps(record, sort_keys=True), encoding="utf-8")
    os.replace(tmp, out_dir / INPUTS)


def write_changed_file(path: Path, day, symbols) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps({"day": pd.Timestamp(day).date().isoformat(), "changed": sorted(set(symbols))}), encoding="utf-8")
    os.replace(tmp, path)


def read_changed_file(path: Path, day) -> frozenset[str]:
    """The symbols whose corporate actions changed for `day`. A file for another day, or an unreadable one, is an error: the caller must not guess."""
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        if raw["day"] != pd.Timestamp(day).date().isoformat():
            raise ValueError(f"the changed-symbols file is for {raw['day']}, not {day}")
        return frozenset(str(s) for s in raw["changed"])
    except (OSError, KeyError, TypeError) as exc:
        raise ValueError(f"cannot read the changed-symbols file: {type(exc).__name__}") from None


def previous_session(bhav_dir: Path, day) -> date | None:
    """The newest bhavcopy date strictly before `day` (files are named YYYY-MM-DD.parquet), or None."""
    d = pd.Timestamp(day).date().isoformat()
    names = sorted(p.stem for p in Path(bhav_dir).glob("*.parquet") if len(p.stem) == 10 and p.stem < d)
    return date.fromisoformat(names[-1]) if names else None


def check_watermark(out_dir: Path, day, prev) -> tuple[bool, str]:
    """(ok, reason). ok when the output is complete through the previous session, or through `day` already (a rerun)."""
    wm = read_watermark(out_dir)
    day = pd.Timestamp(day).date()
    if wm is None:
        return False, "no watermark: the output's completeness is unknown"
    if wm == day:
        return True, "rerun: already built through the day"
    if prev is not None and wm == prev:
        return True, "built through the previous session"
    return False, f"watermark {wm} is neither the previous session {prev} nor {day}: a gap"


def log_fallback(step: str, symbol: str | None, reason: str) -> None:
    logger.warning("incremental {}: FULL path{}: {}", step, f" for {symbol}" if symbol else "", reason)
