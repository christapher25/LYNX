"""Lineage manifest and verifier (PRISM_PREREG 3, N14). Training does not exist yet; weights are any file."""
from __future__ import annotations

import hashlib
import json
import os
from bisect import bisect_left
from datetime import date
from pathlib import Path, PurePosixPath, PureWindowsPath

EMBARGO_SESSIONS = 60
MANIFEST_SUFFIX = ".manifest.json"


class LineageError(Exception):
    pass


def sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def input_files_hash(paths) -> str:
    """Hash of the input file list: names, sizes and content hashes, in sorted-name order."""
    rows = sorted((Path(p).name, os.path.getsize(p), sha256_file(p)) for p in paths)
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()


def write_manifest(*, weights_path, fold, cutoff: date, parent_manifest, input_files, eligible_count: int,
                   max_window_end: date, code_commit: str, config_hash: str, seed: int) -> Path:
    weights_path = Path(weights_path)
    out = Path(str(weights_path) + MANIFEST_SUFFIX)
    rec = {
        "fold": fold,
        "cutoff": cutoff.isoformat(),
        "weights_file": weights_path.name,
        "weights_sha256": sha256_file(weights_path),
        "parent_manifest": None if parent_manifest is None else os.path.relpath(parent_manifest, out.parent).replace("\\", "/"),
        "parent_manifest_sha256": None if parent_manifest is None else sha256_file(parent_manifest),
        "input_files_hash": input_files_hash(input_files),
        "eligible_count": int(eligible_count),
        "max_window_end": max_window_end.isoformat(),
        "code_commit": code_commit,
        "config_hash": config_hash,
        "seed": int(seed),
    }
    out.write_text(json.dumps(rec, sort_keys=True, indent=2), encoding="utf-8")
    return out


def verify_chain(manifest_path, fold_test_start: date, sessions, embargo_sessions: int = EMBARGO_SESSIONS) -> None:
    """Walk from a manifest to the root. Raises LineageError on any failure.

    Checks at every link: the weights file hash, the parent manifest hash, that the cutoff is at or before its
    descendant's and at or before the session `embargo_sessions` before the fold's test start, and that the latest window
    end fed is strictly before the cutoff. `sessions` is the NSE session calendar (sorted dates).
    """
    sessions = list(sessions)
    i = bisect_left(sessions, fold_test_start)
    if i < embargo_sessions:
        raise LineageError("calendar too short to place the embargo")
    limit = sessions[i - embargo_sessions]
    path = Path(manifest_path)
    descendant_cutoff = None
    seen = set()
    while True:
        key = path.resolve()
        if key in seen:
            raise LineageError(f"lineage loop at {path}")
        seen.add(key)
        try:
            rec = json.loads(path.read_text(encoding="utf-8"))
            cutoff = date.fromisoformat(rec["cutoff"])
            max_end = date.fromisoformat(rec["max_window_end"])
            weights_file = rec["weights_file"]
            weights_sha = rec["weights_sha256"]
            parent_rel = rec["parent_manifest"]
            parent_sha = rec["parent_manifest_sha256"]
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            raise LineageError(f"manifest {path} unreadable or incomplete: {e!r}") from e
        if not isinstance(weights_file, str) or Path(weights_file).name != weights_file or not weights_file:
            raise LineageError(f"weights_file {weights_file!r} must be a bare file name in the manifest's folder")
        if parent_rel is not None and (not isinstance(parent_rel, str) or Path(parent_rel).is_absolute()
                                       or PureWindowsPath(parent_rel).is_absolute() or PurePosixPath(parent_rel).is_absolute()):
            raise LineageError(f"parent_manifest {parent_rel!r} must be a relative path")
        wpath = path.parent / weights_file
        try:
            if sha256_file(wpath) != weights_sha:
                raise LineageError(f"weights hash differs for {wpath}")
        except OSError as e:
            raise LineageError(f"weights file {wpath} unreadable: {e}") from e
        if descendant_cutoff is not None and cutoff > descendant_cutoff:
            raise LineageError(f"ancestor cutoff {cutoff} is later than its descendant's {descendant_cutoff}")
        if cutoff > limit:
            raise LineageError(f"cutoff {cutoff} is after the embargo limit {limit} for test start {fold_test_start}")
        if not max_end < cutoff:
            raise LineageError(f"max window end {max_end} is not before the cutoff {cutoff}")
        if parent_rel is None:
            if parent_sha is not None:
                raise LineageError("root manifest names a parent hash")
            return
        parent = path.parent / parent_rel
        try:
            if sha256_file(parent) != parent_sha:
                raise LineageError(f"parent manifest hash differs for {parent}")
        except OSError as e:
            raise LineageError(f"parent manifest {parent} unreadable: {e}") from e
        descendant_cutoff = cutoff
        path = parent
