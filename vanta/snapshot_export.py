"""P-EXPORT: turn one decided week of the forward log into a signed schema_version 2 snapshot (docs/contracts/SNAPSHOT_CONTRACT.md).

READ-ONLY on the forward log: only ForwardLog.blocks() and read_decision() are called (they open files for reading; nothing appends, settles or
locks). The log's own rules guarantee that no price after the decision date was read and that stale inputs were refused; `data_through` is the
decision week's date and the writer refuses when the caller passes a different one.

Which rows: one arm and one run of the log (defaults: arm "a", run 0; the choice is the owner's, see the READY report). A candidate with a NaN
percentile that is not published is unscored: it is left out before ranking and the cap, and logged (never filled). Per horizon, every published
row plus the top `cap` rows by percentile (the unpublished ones are the watchlist). Rank 1 = highest percentile (ties by symbol).

The writer refuses, writing nothing, when: data_through != decision_date, a percentile column is not numeric or a value is infinite or outside [0, 1],
a published candidate or every candidate of a horizon is unscored, `published` is not boolean, a (symbol, horizon) repeats, a key column is missing, the week has no decision, a key is a TEST- key outside tests, or the finished file fails the API's own verification with the
matching public key. The signing key is a file (base64 of the 32-byte seed) whose path comes from config; it is never logged.
"""
from __future__ import annotations

import base64
import binascii
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from loguru import logger

from api.disclaimer import DISCLAIMER
from api import snapshot as snapshot_module
from api.snapshot import ENTRY_RULE, SnapshotRefused, canonical_bytes, exit_rule, parse_snapshot

REQUIRED_COLUMNS = ("symbol", "horizon", "run", "arm", "percentile", "published")


class ExportRefused(Exception):
    """Nothing was written."""


def load_signing_key(path) -> Ed25519PrivateKey:
    """The private key from a file holding the base64 seed. The error never carries the content."""
    if path is None:
        raise ExportRefused("SNAPSHOT_SIGNING_KEY_FILE is not set")
    try:
        seed = base64.b64decode(Path(path).read_bytes().strip(), validate=True)
        if len(seed) != 32:
            raise ValueError("wrong length")
        return Ed25519PrivateKey.from_private_bytes(seed)
    except (OSError, ValueError, binascii.Error):
        raise ExportRefused("the signing key file is missing or not a base64 32-byte seed") from None


def public_key_bytes(key: Ed25519PrivateKey) -> bytes:
    return key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def build_payload(frame: pd.DataFrame, decision_date, *, model_version: str, data_through=None, arm: str = "a", run: int = 0, q: float | None = None,
                  cap: int | None = None, source: str = "forward_log", generated_at: datetime | None = None, horizons=(20, 60)) -> dict:
    if q is None or cap is None:
        from vanta import m2
        q, cap = (m2.Q if q is None else q), (m2.CAP if cap is None else cap)
    day = pd.Timestamp(decision_date).date()
    through = day if data_through is None else pd.Timestamp(data_through).date()
    if through != day:
        raise ExportRefused(f"data_through {through} is not the decision date {day}")
    missing = [c for c in REQUIRED_COLUMNS if c not in frame.columns]
    if missing:
        raise ExportRefused(f"the decision lacks columns {missing}")
    when = generated_at or datetime.now(timezone.utc)
    if when.tzinfo is None:
        raise ExportRefused("generated_at must carry a time zone")
    rows = []
    for h in horizons:
        g = frame[(frame["arm"] == arm) & (frame["run"] == run) & (frame["horizon"] == h)]
        if g.empty:
            raise ExportRefused(f"no rows for arm {arm!r} run {run} horizon {h}")
        if g["published"].isna().any() or g["symbol"].isna().any() or (g["symbol"].astype(str).str.strip() == "").any():
            raise ExportRefused(f"a symbol or published flag is missing at horizon {h}")
        if g["symbol"].duplicated().any():
            raise ExportRefused(f"duplicate (symbol, horizon) at horizon {h}")
        if not pd.api.types.is_bool_dtype(g["published"]):
            raise ExportRefused(f"the published column is not boolean at horizon {h}")      # astype(bool) would turn the text "False" into True
        if g["percentile"].dtype.kind not in "fiu":
            raise ExportRefused(f"the percentile column is not numeric at horizon {h}")     # never coerced: bad text is not "unscored"
        g = g.assign(percentile=g["percentile"].astype(float), published=g["published"].astype(bool), symbol=g["symbol"].astype(str))
        unscored = g["percentile"].isna()
        if not g.loc[~unscored, "percentile"].between(0, 1).all():
            raise ExportRefused(f"a percentile is outside [0, 1] at horizon {h}")
        if (unscored & g["published"]).any():
            raise ExportRefused(f"a published signal has a NaN percentile at horizon {h}")
        if unscored.all():
            raise ExportRefused(f"every candidate is unscored at horizon {h}")
        if unscored.any():
            logger.warning("snapshot export: horizon {}: {} unscored candidate(s) left out: {}", h, int(unscored.sum()), ", ".join(sorted(g.loc[unscored, "symbol"])))
            g = g[~unscored]
        g = g.sort_values(["percentile", "symbol"], ascending=[False, True], kind="mergesort").reset_index(drop=True)
        keep = g[g["published"] | (g.index < cap)]
        for rank, r in enumerate(keep.itertuples(index=False), start=1):
            rows.append({"symbol": r.symbol, "horizon": int(h), "entry_rule": ENTRY_RULE, "exit_rule": exit_rule(int(h)), "percentile": float(r.percentile),
                         "published": bool(r.published), "rank": rank})
    return {"schema_version": 2, "decision_date": day.isoformat(), "data_through": through.isoformat(), "generated_at_utc": when.isoformat(),
            "model_version": model_version, "gate": {"q": float(q), "cap": int(cap), "arm": arm}, "source": source, "horizons": [int(h) for h in horizons],
            "disclaimer": DISCLAIMER, "signals": rows}


def sign(payload: dict, key: Ed25519PrivateKey, key_id: str) -> bytes:
    """The whole file's bytes: the payload signed over its canonical bytes."""
    sig = base64.b64encode(key.sign(canonical_bytes(payload))).decode("ascii")
    doc = {"payload": payload, "signature": {"alg": "Ed25519", "key_id": key_id, "sig": sig}}
    return json.dumps(doc, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False).encode("utf-8")


def write_atomic(path: Path, data: bytes) -> None:
    """A temp file in the same folder, flushed to disk, then renamed over the target: a crash leaves the old file served."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def export_snapshot(log, decision_date, out_path, key: Ed25519PrivateKey, key_id: str, *, allow_test_keys: bool | None = None, **kw) -> Path:
    """log: a vanta.forward_log.ForwardLog (read only). Returns out_path. Raises ExportRefused, writing nothing."""
    from vanta.forward_log import Refused
    if allow_test_keys is None:
        allow_test_keys = snapshot_module.ALLOW_TEST_KEYS
    if not key_id or (key_id.startswith("TEST-") and not allow_test_keys):
        raise ExportRefused("a TEST- key is not allowed outside the test suite" if key_id else "key_id is empty")
    try:
        frame = log.read_decision(decision_date)
        block = log.week_block(decision_date)
    except Refused as e:
        raise ExportRefused(str(e)) from None
    if block is None or not block.get("model_hash"):
        raise ExportRefused("the decision block has no model hash")
    payload = build_payload(frame, decision_date, model_version=kw.pop("model_version", f"forward-{block['model_hash'][:8]}"), **kw)
    data = sign(payload, key, key_id)
    try:
        parse_snapshot(data, {key_id: public_key_bytes(key)}, allow_test_keys)          # the API's own check, before anything is written
    except SnapshotRefused as e:
        raise ExportRefused(f"the finished file does not verify: {e}") from None
    write_atomic(Path(out_path), data)
    logger.info("snapshot for {} written to {} ({} signals)", payload["decision_date"], Path(out_path).name, len(payload["signals"]))
    return Path(out_path)
