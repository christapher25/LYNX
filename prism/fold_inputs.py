"""R27-INPUTS: the frozen inputs of the P3 folds (tasks/R27-FOLD.md items 15, 16, a to d).

`prepare` writes ONE folder for all folds, once: rows (candidates and the 37 inputs, ATR%_20), the session calendar, the adjusted price bars and
one label file per horizon and DECISION YEAR, with a manifest (sha256 per file, history fingerprints, the edge files it checked, the code that
ran). The manifest is written last; a folder without one is unfinished and refused, never repaired. `load` is what every later stage reads.

Owner's ruling of 2026-12-23: no label of decision year 2025 or later is simulated or written, whatever is asked. A TRIAL folder (`fold` and
`horizons` given) holds rows and bars up to that fold's train-val end and labels only for those horizons; it serves coverage alone, which opens
no label file and needs none. Later the same day the owner allowed the full prepare ("labels up to 2024 only, 2025 stays closed"): a FULL folder
(`fold=None`, the command's --all-folds) holds rows and bars before 2026, labels of decision years up to 2024, and serves the stages of folds
2016 to 2025.

What the labels can and cannot promise: calendar years 2016-2024 are NOT unseen before the decision, since each is the validation year of the next
fold. Only 2025 stays unopened until the evaluation. What is never seen before the decision is a fold's score against its own test year."""
from __future__ import annotations

import contextlib
import io
import json
import logging
import os
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from loguru import logger

from kg import edges as kg_edges
from prism import corpus, head_features, lineage
from prism import fold as F

PREPARE_END = F.data_end(F.DECIDE_YEARS[-1] + 1)        # no decision on or after this enters the folder
LAST_HISTORY_YEAR = 2027                                # the test stage of the 2026 fold reads up to 1 January 2027
HORIZONS = (5, 20, 60)
SEALED = F.data_end(F.DECIDE_YEARS[-1])                 # owner 2026-12-23: no label of a decision on or after 1 January 2025 is made
MANIFEST = "manifest.json"
INPUT_FILES = ("rows.parquet", "sessions.parquet", "bars.parquet")
KEYS = ["decision_date", "symbol"]


def label_file(horizon: int, year: int) -> str:
    """The one place a label path is made."""
    return f"labels/h{horizon}/{year}.parquet"


def history_of(adjusted_dir, actions_dir, raw=None, actions=None) -> dict:
    """{"Y-01-01": fingerprint of the raw price rows and actions before it}, for every end a stage can ask for."""
    raw = kg_edges.read_raw(adjusted_dir) if raw is None else raw
    actions = kg_edges.read_actions(actions_dir) if actions is None else actions
    first = min(pd.to_datetime(f["DATE"]).min() for f in raw.values()).year
    return {f"{y}-01-01": kg_edges.history_fingerprint(raw, actions, pd.Timestamp(year=y, month=1, day=1))
            for y in range(first + 1, LAST_HISTORY_YEAR + 1)}


@contextlib.contextmanager
def _silent():
    """Nothing that runs inside is heard: B1's labeller and its impact step log figures of labels."""
    sink, level = io.StringIO(), logging.root.manager.disable
    logger.disable("")
    logging.disable(logging.CRITICAL)
    try:
        with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink), warnings.catch_warnings():
            warnings.simplefilter("ignore")
            yield
    finally:
        logging.disable(level)
        logger.enable("")


def _write_bars(adjusted_dir, path: Path, end) -> int:
    """The adjusted bars before `end`, one symbol at a time."""
    writer, n = None, 0
    cols = list(corpus.NSE_COLUMNS)
    for f in sorted(Path(adjusted_dir).glob("*.parquet")):
        df = pd.read_parquet(f, columns=cols)
        df = df.assign(**{c: df[c].astype("float64") for c in cols[1:]}, DATE=pd.to_datetime(df["DATE"]).astype("datetime64[ns]"))
        df = df[df["DATE"] < end].assign(symbol=f.stem)[["symbol", *cols]]
        if not len(df):
            continue
        table = pa.Table.from_pandas(df, preserve_index=False)
        writer = writer or pq.ParquetWriter(path, table.schema)
        writer.write_table(table)
        n += len(df)
    if writer is None:
        raise F.FoldRefusal("no price bar at all")
    writer.close()
    return n


def _check_edges(kg_dir, kg_version: str, relations, last_day, raw, actions) -> dict:
    """{file name: sha256} of the edge files, checked once against the live history (change c): the stages accept only these."""
    out = {}
    for rel in sorted(relations):
        try:
            _, path, side = kg_edges.read_edges_checked(kg_dir, rel, kg_version, last_day)
        except ValueError as e:
            raise F.FoldRefusal(str(e)) from e
        if rel == "corr_knn":
            through = pd.Timestamp(side["data_through"]) + pd.Timedelta(days=1)
            if side["history_fingerprint"] != kg_edges.history_fingerprint(raw, actions, through):
                raise F.FoldRefusal(f"{path.name} was built from another price or corporate-action history: build the edges again")
        out[path.name] = side["sha256"]
    return out


def check_scope(fold, horizons) -> None:
    """A trial's fold and horizons. A fold after the last decide year would need 2025 labels."""
    if fold is not None and fold > F.DECIDE_YEARS[-1]:
        raise F.FoldRefusal(f"fold {fold} would need labels of 2025 or later: they stay unopened (owner, 2026-12-23)")
    if not horizons or set(horizons) - set(HORIZONS):
        raise F.FoldRefusal(f"horizons must be among {HORIZONS}")


def prepare(root, version: str, *, b1, adjusted_dir, actions_dir, kg_dir, kg_version: str, relations, code_commit: str, tree, fold: int | None,
            horizons) -> Path:
    """Write the frozen folder <root>/<version> and return it. Never overwrites. Nothing about a label is logged, returned or recorded.
    `fold` given: a trial folder, cut at that fold's train-val end. `fold=None`: all folds."""
    check_scope(fold, horizons)
    end = PREPARE_END if fold is None else F.data_end(fold)
    final = Path(root) / version
    work = final.with_name(final.name + ".partial")
    if final.exists() or work.exists():
        raise F.FoldRefusal(f"{final} or its .partial exists: inputs are never rebuilt under the same version")
    code = F.code_state(tree())
    work.mkdir(parents=True)

    # the panel first, then the price history (item 16)
    sessions = b1._sessions()
    with b1.routed(False):
        everything = b1._candidates(sessions)
        panel, cols = b1._features(everything, sessions)
        cands = everything[everything["decision_date"] < end].reset_index(drop=True)
        to_label = cands[cands["decision_date"] < SEALED]          # cut BEFORE the labeller
        if not len(to_label):
            raise F.FoldRefusal(f"no candidate before {end.date()} to label")
        rows = cands[KEYS].merge(panel[KEYS + [c for c in cols if c in panel]], on=KEYS, how="left", validate="one_to_one")
        del panel

        def bars(symbol):
            path = Path(adjusted_dir) / f"{symbol}.parquet"
            return pd.read_parquet(path, columns=["DATE", "ADJ_HIGH", "ADJ_LOW", "ADJ_CLOSE"]) if path.exists() else None

        rows["atr_pct_20"] = head_features.atr_pct_20(rows, bars)
        rows.to_parquet(work / "rows.parquet", index=False)
        pd.DataFrame({"session": pd.to_datetime(sessions)}).to_parquet(work / "sessions.parquet", index=False)
        counts = {"rows.parquet": len(rows), "sessions.parquet": len(sessions)}
        del rows

        raw, actions = kg_edges.read_raw(adjusted_dir), kg_edges.read_actions(actions_dir)
        history = history_of(adjusted_dir, actions_dir, raw, actions)
        last_day = max(s for s in pd.to_datetime(sessions) if s < end)
        edge_files = _check_edges(kg_dir, kg_version, relations, last_day, raw, actions)
        del raw
        counts["bars.parquet"] = _write_bars(adjusted_dir, work / "bars.parquet", end)

        years = range(int(to_label["decision_date"].dt.year.min()), min(end, SEALED).year)
        for h in sorted(horizons):
            try:
                with _silent():      # A1.1 step 3, "exactly M4's labels": B1's labeller, then its impact floor, as scripts/prism_fold.b1_rows
                    base = b1.run_m3._apply_impact(b1._labels(to_label, h, sessions), "floor")
                    out = base[KEYS + ["label_end_date", "y_net"]]
                (work / f"labels/h{h}").mkdir(parents=True)
                for y in years:
                    out[out["decision_date"].dt.year == y].to_parquet(work / label_file(h, y), index=False)
                del base, out
            except Exception as e:      # the message may hold label figures: only its type is passed on
                raise F.FoldRefusal(f"prepare: the labels for h={h} failed ({type(e).__name__}); run B1's labeller by hand to see why") from None

    files = {p.relative_to(work).as_posix(): lineage.sha256_file(p) for p in sorted(work.rglob("*")) if p.is_file()}
    scope = {"fold": fold, "end": str(end.date()), "horizons": sorted(horizons), "trial": fold is not None}
    doc = {"format": 2, "scope": scope, "files": files, "row_counts": counts, "history": history, "kg_version": kg_version, "relations": sorted(relations),
           "edge_files": edge_files, "code_commit": code_commit, "code": code}      # the code is recorded, never compared (change b)
    F._atomic(work / MANIFEST, json.dumps(doc, sort_keys=True, indent=2))
    os.replace(work, final)
    return final


# ---- reading --------------------------------------------------------------------------------------------------------
def _read_bytes(path: Path) -> bytes:
    """Every read of a frozen folder goes through here."""
    return path.read_bytes()


def _manifest(folder: Path, labels: bool = True) -> tuple[dict, str]:
    import hashlib
    try:
        data = _read_bytes(folder / MANIFEST)
        doc = json.loads(data)
        files = doc["files"]
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise F.FoldRefusal(f"{folder}: no readable manifest, the folder is unfinished or not one of prepare's ({type(e).__name__})") from e
    there = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()} - {MANIFEST}
    absent = set(files) - there
    if not labels:          # a stage that reads no label does not need the label files (owner, 2026-12-23)
        absent = {f for f in absent if not f.startswith("labels/")}
    if absent or there - set(files):
        raise F.FoldRefusal(f"{folder}: missing {sorted(absent)[:3]}, extra {sorted(there - set(files))[:3]} against the manifest")
    return doc, hashlib.sha256(data).hexdigest()


def manifest_sha(folder) -> str:
    return _manifest(Path(folder))[1]


def _frame(folder: Path, doc: dict, rel: str) -> pd.DataFrame:
    """The frame of one frozen file, parsed from the very bytes that were hashed."""
    import hashlib
    if rel not in doc["files"]:
        raise F.FoldRefusal(f"{folder}: {rel} is missing from the manifest")
    data = _read_bytes(folder / rel)
    if hashlib.sha256(data).hexdigest() != doc["files"][rel]:
        raise F.FoldRefusal(f"{folder}: {rel} changed after prepare")
    return pd.read_parquet(io.BytesIO(data))


def load(folder, horizon: int, end, *, kg_dir, labels: bool, with_rows: bool = True) -> F.FoldInputs:
    """FoldInputs of one stage, from the folder alone. Rows and bars are cut before `end`; label files are opened only with `labels=True`
    (train-val), and only for decision years before `end`. The session calendar is returned whole: B1's fold function needs a session after the
    test year, and a calendar says nothing about prices."""
    folder, end = Path(folder), pd.Timestamp(end)
    doc, sha = _manifest(folder, labels)
    scope = doc.get("scope")
    if not scope:
        raise F.FoldRefusal(f"{folder}: the manifest records no scope")
    if end > pd.Timestamp(scope["end"]):
        raise F.FoldRefusal(f"{folder} ends at {scope['end']}: this stage needs data up to {end.date()}")
    if horizon not in scope["horizons"]:
        raise F.FoldRefusal(f"{folder} holds horizon(s) {scope['horizons']}, not horizon {horizon}")
    if scope["trial"] and labels:
        raise F.FoldRefusal(f"{folder} is a trial folder: it serves coverage only")
    frozen = dict(raw={}, actions=pd.DataFrame(columns=["symbol", "ex_date", "adjustment_factor"]), history=doc["history"],
                  edge_shas=doc["edge_files"], manifest_sha=sha, trial=scope["trial"])
    if not with_rows:
        return F.FoldInputs([], pd.DataFrame(), [], {}, traded={}, kg_dir=Path(kg_dir), kg_version=doc["kg_version"], **frozen)
    sessions = [d.date() for d in _frame(folder, doc, "sessions.parquet")["session"]]
    rows = _frame(folder, doc, "rows.parquet")
    rows = rows[rows["decision_date"] < end].reset_index(drop=True)
    cols = [c for c in rows.columns if c not in (*KEYS, "atr_pct_20")]
    if labels:
        first = int(rows["decision_date"].dt.year.min())
        lab = pd.concat([_frame(folder, doc, label_file(horizon, y)) for y in range(first, min(end, SEALED).year)], ignore_index=True)
        rows = rows.merge(lab, on=KEYS, how="left", validate="one_to_one")

    bars = _frame(folder, doc, "bars.parquet")
    bars = bars[bars["DATE"] < end]
    series, have = {}, []
    for symbol, f in bars.groupby("symbol", sort=True):
        series[symbol] = corpus._frame_to_series(f, corpus.NSE_COLUMNS, symbol)
        first_of_day = f.drop_duplicates("DATE")
        have.append(first_of_day.loc[first_of_day["ADJ_CLOSE"].notna(), ["DATE", "symbol"]])
    have = pd.concat(have, ignore_index=True)
    wanted = have[have["DATE"].isin(rows["decision_date"].unique())]
    traded = {d.date(): set() for d in pd.to_datetime(rows["decision_date"].unique())}
    traded.update({d.date(): set(g["symbol"]) for d, g in wanted.groupby("DATE")})
    return F.FoldInputs(sessions, rows, cols, series, traded=traded, kg_dir=Path(kg_dir), kg_version=doc["kg_version"], **frozen)
