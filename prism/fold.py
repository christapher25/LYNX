"""R27-FOLD: the stages of one P3 fold (PRISM_PREREG A1; tasks/R27-FOLD.md). coverage (no labels), train-val, decide, test.

The data come in through a loader `load(horizon, end)` that returns FoldInputs with decision dates before `end`; every stage cuts again itself,
so a loader that returns more changes nothing. Nothing here names a threshold of its own: the frozen values are head_train's and lineage's.
The test stage runs only behind the computed decision of rule A1.5.5."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from loguru import logger

from kg import edges as kg_edges
from prism import head_features, head_train, lineage, windows
from prism.rgat import HeadModel
from vanta import walkforward as wf

DECIDE_YEARS = tuple(range(2016, 2026))      # A1.5 rule 5: the 2016-2025 folds
DECIDE_HORIZONS = (20, 60)
ATR_COLUMN = "atr_pct_20"


class FoldRefusal(RuntimeError):
    pass


@dataclass
class FoldInputs:
    sessions: list               # NSE session calendar, sorted dates
    rows: pd.DataFrame           # one row per candidate and decision date: decision_date, symbol, label_end_date, y_net and the input columns
    cols: list                   # M4's input columns
    series: dict                 # {symbol: prism.corpus.Series}, what the encoder reads
    actions: pd.DataFrame        # corporate actions: symbol, ex_date, adjustment_factor
    raw: dict                    # {symbol: raw OHLCV frame}, kg.edges.read_raw: what the history fingerprint hashes
    traded: dict                 # {date: set of symbols with a price bar that day}
    kg_dir: Path                 # where the prebuilt edge files are
    kg_version: str              # their version
    history: dict | None = None  # frozen inputs (prism/fold_inputs.py): {"Y-01-01": fingerprint}; raw and actions are then empty
    edge_shas: dict | None = None          # frozen inputs: {edge file name: sha256} that prepare checked against the live history
    manifest_sha: str | None = None        # frozen inputs: sha256 of the folder's manifest; one for all runs
    trial: bool = False                    # frozen inputs: a trial folder serves coverage only


@dataclass(frozen=True)
class Spec:
    year: int                    # the fold's test year
    horizon: int
    run: int
    relations: tuple
    corr_knn_direction: str | None
    encoder_manifest: Path
    epochs: int = head_train.EPOCHS
    code_commit: str = "unknown"               # HEAD: recorded, never compared (any unrelated commit changes it)
    tree: object = dict                        # () -> {repo path: git blob id at HEAD}; what was imported is recorded and compared
    atr_definition: str | None = None          # owner item D-13: what scales the gain
    empty_inputs: str | None = None            # owner item D-14: what an input with no training value is


def _refuse_trial(inp: FoldInputs) -> None:
    if inp.trial:
        raise FoldRefusal("a trial folder serves coverage only (owner, 2026-12-23)")


def run_dir(out_root, year: int, horizon: int, run: int) -> Path:
    return Path(out_root) / f"fold{year}" / f"h{horizon}" / f"run{run}"


def _date(d):
    return pd.Timestamp(d).date()


def data_end(year: int) -> pd.Timestamp:
    """The end of the train-val data of a fold: nothing dated on or after 1 January of the test year."""
    return pd.Timestamp(year=year, month=1, day=1)


def fold_of(sessions, horizon: int, year: int):
    """B1's fold whose test year is `year` (vanta.walkforward.make_folds, rolling 4/1/1)."""
    for f in wf.make_folds(pd.DatetimeIndex(sessions), horizon, include_val_in_fit=False):
        if f.test_start.year == year:
            return f
    raise FoldRefusal(f"no complete fold with test year {year} in this calendar")


ALWAYS_RECORDED = ("kg/sector_map.csv",)
_ROOT = Path(__file__).resolve().parents[1]


def imported_paths(modules=None) -> list[str]:
    """The repository paths of the modules this process has imported."""
    out = set()
    for m in list((modules if modules is not None else sys.modules).values()):
        f = getattr(m, "__file__", None)
        if f:
            try:
                out.add(Path(f).resolve().relative_to(_ROOT).as_posix())
            except ValueError:
                pass
    return sorted(out)


def versions() -> dict:
    return {"torch": torch.__version__, "numpy": np.__version__, "pandas": pd.__version__}


def code_state(tree: dict) -> dict:
    """{files: {path: blob id}, versions}: every tracked file behind an imported module, and the sector map. Untracked files (a venv) are not code."""
    return {"files": {p: tree[p] for p in [*imported_paths(), *ALWAYS_RECORDED] if p in tree}, "versions": versions()}


def check_code(recorded: dict, tree: dict, what) -> None:
    """Refuse when a file the recorded stage used, or a library, is not what it was. A file no stage imported does not count."""
    changed = sorted(p for p, sha in recorded["files"].items() if tree.get(p) != sha)
    changed += sorted(f"{k} {v} -> {versions().get(k)}" for k, v in recorded["versions"].items() if versions().get(k) != v)
    if changed:
        raise FoldRefusal(f"{what}: the code or a library differs from what was used (code changed: {changed[:5]})")


def _sha(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def fingerprint(inp: FoldInputs, end) -> str:
    """The raw price and corporate-action history before `end` (kg.edges.history_fingerprint, the builder's function too)."""
    if inp.history is None:
        return kg_edges.history_fingerprint(inp.raw, inp.actions, end)
    key = str(_date(end))
    if key not in inp.history:
        raise FoldRefusal(f"the frozen inputs hold no history fingerprint for {key}")
    return inp.history[key]


def _window_rows(inp: FoldInputs, start, end) -> pd.DataFrame:
    d = pd.to_datetime(inp.rows["decision_date"])
    r = inp.rows[(d >= pd.Timestamp(start)) & (d < pd.Timestamp(end))]
    return r.assign(decision_date=[_date(x) for x in r["decision_date"]]).sort_values(["decision_date", "symbol"]).reset_index(drop=True)


def _traded(inp: FoldInputs) -> dict:
    return {_date(k): v for k, v in inp.traded.items()}


def coverage(inp: FoldInputs, rows: pd.DataFrame, ok: np.ndarray) -> pd.DataFrame:
    """Per decision date: candidates, with an encoder window, and also with a price bar on the day. No label is read. A date that loses all of its
    candidates, or an empty list, refuses; every loss is logged."""
    if not len(rows):
        raise FoldRefusal("no candidate at all: an empty list is refused")
    traded = _traded(inp)
    bar = np.array([s in traded.get(d, set()) for d, s in zip(rows["decision_date"], rows["symbol"])], bool)
    t = pd.DataFrame({"decision_date": rows["decision_date"], "candidates": 1, "with_z": ok.astype(int), "kept": (ok & bar).astype(int)})
    t = t.groupby("decision_date", sort=True).sum()
    for day, r in t[t["kept"] < t["candidates"]].iterrows():
        logger.info(f"coverage {day}: {int(r['candidates'])} candidates, {int(r['with_z'])} with a window, {int(r['kept'])} kept")
    lost = [str(d) for d in t.index[t["kept"] == 0]]
    if lost:
        raise FoldRefusal(f"{len(lost)} decision date(s) lose every candidate: {lost[:5]}")
    return t.assign(share_lost=1 - t["kept"] / t["candidates"]).reset_index()


def _encode(encoder, inp: FoldInputs, rows: pd.DataFrame, device: str):
    return head_features.encode_z(encoder, inp.series, list(zip(rows["symbol"], rows["decision_date"])), device)


def run_coverage(inp: FoldInputs, spec: Spec, encoder, out_root, device: str = "cpu") -> pd.DataFrame:
    fold = fold_of(inp.sessions, spec.horizon, spec.year)
    rows = _window_rows(inp, fold.train_start, fold.test_start)[["decision_date", "symbol"]]
    _, ok = _encode(encoder, inp, rows, device)
    table = coverage(inp, rows, ok)
    path = Path(out_root) / f"fold{spec.year}" / f"h{spec.horizon}" / "coverage.csv"
    _atomic(path, table.to_csv(index=False))
    return table


def _atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _check_encoder(spec: Spec, fold, sessions) -> None:
    rec = json.loads(Path(spec.encoder_manifest).read_text(encoding="utf-8"))
    if rec.get("fold") != spec.year:
        raise FoldRefusal(f"the encoder manifest is fold {rec.get('fold')!r}, the run is fold {spec.year}")
    lineage.verify_chain(spec.encoder_manifest, _date(fold.test_start), [_date(s) for s in sessions])


def _check_spec(spec: Spec) -> None:
    if "corr_knn" in spec.relations and spec.corr_knn_direction not in head_train.CORR_DIRECTIONS:
        raise FoldRefusal(f"corr_knn needs a stated direction, one of {head_train.CORR_DIRECTIONS} (owner item D-10)")


def _check_empty(spec: Spec) -> None:
    if spec.empty_inputs != head_features.EMPTY_AS_MISSING:
        raise FoldRefusal(f"what an input without any training value is has not been decided (owner item D-14): state {head_features.EMPTY_AS_MISSING!r}")


def _check_atr(spec: Spec) -> None:
    if spec.atr_definition != head_features.ATR_DEFINITION:
        raise FoldRefusal(f"the gain's volatility measure is not decided (owner item D-13): state {head_features.ATR_DEFINITION!r}")


def _x(z, ok, rows: pd.DataFrame, imputer) -> dict:
    x, keep = head_features.build_x(z, ok, rows, imputer)
    return {(d, s): v for d, s, v in zip(rows["decision_date"][keep], rows["symbol"][keep], x)}


def stage_edges(inp: FoldInputs, relations: tuple, days, traded: dict) -> tuple[dict, list, dict]:
    """({date: {type: [(src, dst)]}}, files, sidecars) for the stage's decision dates. An edge is used on T only as kg.edges.as_of has it
    (valid_from <= T < valid_to) and only between symbols that trade on T. A file that does not reach the last date is refused."""
    days = sorted(days)
    out, files, sides = {d: {} for d in days}, [], {}
    for rel in sorted(relations):
        try:
            table, path, sides[rel] = kg_edges.read_edges_checked(inp.kg_dir, rel, inp.kg_version, days[-1])
        except ValueError as e:
            raise FoldRefusal(str(e)) from e
        if not len(table):
            raise FoldRefusal(f"{path.name} holds no edge: leave the type out with --edge-types, the run record then names it absent (A1.2a)")
        if inp.edge_shas is not None:      # frozen inputs: prepare did the history check, only the files it saw are accepted (change c)
            if inp.edge_shas.get(path.name) != sides[rel]["sha256"]:
                raise FoldRefusal(f"{path.name} is not the file prepare checked")
        elif rel == "corr_knn":       # built from prices: edges from another history (before a corporate-action correction) are refused
            through = pd.Timestamp(sides[rel]["data_through"]) + pd.Timedelta(days=1)
            if sides[rel]["history_fingerprint"] != fingerprint(inp, through):
                raise FoldRefusal(f"{path.name} was built from another price or corporate-action history: build the edges again")
        files.append(path)
        for d in days:
            live = kg_edges.as_of(table, d, traded.get(d, set()))
            out[d][rel] = list(zip(live["src"], live["dst"]))
    return out, files, sides


def _key(inp: FoldInputs, spec: Spec, end) -> dict:
    return {"empty_inputs": spec.empty_inputs, "atr_definition": spec.atr_definition, "kg_version": inp.kg_version, "year": spec.year, "horizon": spec.horizon, "run": spec.run, "relations": sorted(spec.relations),
            "corr_knn_direction": spec.corr_knn_direction, "epochs": spec.epochs, "code_commit": spec.code_commit,
            "encoder_manifest_sha256": lineage.sha256_file(spec.encoder_manifest),
            "edge_files": {f"{r}__{inp.kg_version}": lineage.sha256_file(Path(inp.kg_dir) / "edges" / f"{r}__{inp.kg_version}.parquet")
                           for r in sorted(spec.relations)}, "history_fingerprint": fingerprint(inp, end),
            "inputs_manifest_sha256": inp.manifest_sha}


def _compared(key: dict) -> dict:
    return {k: v for k, v in key.items() if k != "code_commit"}


def _training_hash(lists) -> str:
    h = hashlib.sha256()
    for d in lists:
        h.update(str(d.day).encode() + d.x.cpu().numpy().tobytes() + d.gain.cpu().numpy().tobytes() + d.mask.cpu().numpy().tobytes())
        h.update(json.dumps({k: v.cpu().tolist() for k, v in sorted(d.edges.items())}).encode())
    return h.hexdigest()


def _models(lists, spec: Spec, warm, work: Path) -> list:
    """The run's models, each saved when it is complete: a stop costs one fit."""
    out = []
    for k in range(head_train.MODELS_PER_RUN):
        seed = head_train.MODELS_PER_RUN * spec.run + k
        path = work / f"model_{seed}.pt"
        if path.exists():
            model = HeadModel(lists[0].x.shape[1], tuple(spec.relations)).to(lists[0].x.device)
            model.load_state_dict(torch.load(path, map_location=lists[0].x.device, weights_only=True))
            model.eval()
        else:
            model = head_train.train_model(lists, spec.relations, seed, warm=warm, epochs=spec.epochs)
            tmp = path.with_name(path.name + ".tmp")
            torch.save(model.state_dict(), tmp)
            os.replace(tmp, path)
        out.append(model)
    return out


def _score(models, inp: FoldInputs, spec: Spec, x: dict, edges: dict) -> pd.DataFrame:
    traded = _traded(inp)
    parts = []
    for day in sorted({d for d, _ in x}):
        d, symbols = head_train.prediction_list(day, x, edges[day], spec.relations, traded=traded.get(day, set()),
                                                corr_knn_direction=spec.corr_knn_direction)
        parts.append(pd.DataFrame({"decision_date": day, "symbol": symbols, "score": head_train.predict(models, d).cpu().numpy()}))
    return pd.concat(parts, ignore_index=True)


def train_val(inp: FoldInputs, spec: Spec, encoder, out_root, device: str = "cpu") -> Path:
    """Train the run's head on the training years and score the VALIDATION year. No row of the test year is read."""
    _refuse_trial(inp)
    _check_spec(spec)
    _check_atr(spec)
    _check_empty(spec)
    final = run_dir(out_root, spec.year, spec.horizon, spec.run)
    if final.exists():
        raise FoldRefusal(f"{final} exists: a finished run is never overwritten")
    fold = fold_of(inp.sessions, spec.horizon, spec.year)
    _check_encoder(spec, fold, inp.sessions)
    tree = spec.tree()              # read ONCE, before the fits: a commit made while they run is not the code that ran
    rows = _window_rows(inp, fold.train_start, fold.test_start)
    key = _key(inp, spec, data_end(spec.year))
    z, ok = _encode(encoder, inp, rows, device)
    coverage(inp, rows, ok)
    traded = _traded(inp)
    kept = ok & np.array([s in traded.get(d, set()) for d, s in zip(rows["decision_date"], rows["symbol"])], bool)

    # the training-fold constants come from the purged rows with a known label (A1.8, LEAD Q6)
    labels = rows[["decision_date", "symbol", "label_end_date"]].assign(horizon=spec.horizon, row=np.arange(len(rows)))
    purged = head_train.training_rows(labels, spec.horizon, train_start=fold.train_start, val_start=fold.val_start, sessions=inp.sessions)
    fit = purged["row"].to_numpy()
    fit = fit[kept[fit] & np.isfinite(rows["y_net"].to_numpy(float)[fit])]
    if not len(fit):
        raise FoldRefusal("no labelled training row: an empty training list is refused")
    imputer = head_features.fit_imputer(rows.iloc[fit], inp.cols, spec.empty_inputs)
    if imputer.empty:
        logger.info(f"held missing for the whole fold (no training value): {list(imputer.empty)}")
    gain = head_features.gain(rows["y_net"], rows[ATR_COLUMN], spec.horizon)
    winsor = head_features.fit_winsor(gain[fit])
    x = _x(z, kept, rows, imputer)

    train = rows["decision_date"] < _date(fold.val_start)
    lab = rows.loc[train, ["decision_date", "symbol", "label_end_date"]].assign(horizon=spec.horizon, gain=winsor.apply(gain[train.to_numpy()]))
    edges, edge_files, sidecars = stage_edges(inp, spec.relations, set(rows["decision_date"]), traded)
    lists = head_train.training_lists(lab, horizon=spec.horizon, train_start=fold.train_start, val_start=fold.val_start, sessions=inp.sessions,
                                      x=x, edges=edges, relations=spec.relations, traded=traded, corr_knn_direction=spec.corr_knn_direction)
    if not lists:
        raise FoldRefusal("an empty training list is refused")
    used = {d.day for d in lists}
    dropped = sorted(set(lab["decision_date"]) - used)
    for day in dropped:
        logger.info(f"training: {day} dropped, {int((lab['decision_date'] == day).sum())} candidates, none labelled after the purge")
    for d in lists:
        d.x, d.gain, d.mask = d.x.to(device), d.gain.to(device), d.mask.to(device)

    key = {**key, "training_inputs_sha256": _training_hash(lists)}      # a resume on changed inputs or labels would mix two fits
    work = final.with_name(final.name + ".partial")
    work.mkdir(parents=True, exist_ok=True)
    key_file = work / "key.json"
    if key_file.exists():
        was = json.loads(key_file.read_text(encoding="utf-8"))
        check_code(was.pop("code"), tree, work)
    if key_file.exists() and _compared(was) != _compared(json.loads(json.dumps(key))):
        raise FoldRefusal(f"{work} was started with other inputs: a resume needs the same ones (remove it to start over)")
    _atomic(key_file, json.dumps({**key, "code": code_state(tree)}, sort_keys=True, indent=2))
    warm = head_train.fit_warm_start(lists, head_features.flag_mask(imputer, z_dim=z.shape[1]))
    models = _models(lists, spec, warm, work)

    val = rows["decision_date"] >= _date(fold.val_start)
    scores = _score(models, inp, spec, {k: v for k, v in x.items() if k[0] >= _date(fold.val_start)}, edges)
    # B1's own rule for validation rows (vanta/baselines.py): purged against the test start with the fold's embargo. A label purged away is blank,
    # so it counts in no IC; how many is recorded, or h = 60 would be short without a word.
    ev = rows.loc[val, ["decision_date", "symbol", "label_end_date", "y_net"]]
    clean = wf.purge_training_rows(ev, fold.test_start, fold.embargo, inp.sessions)
    known = ev[["decision_date", "symbol"]].assign(y_net=ev["y_net"].where(ev.index.isin(clean.index)).astype(float))
    blanked = int((ev["y_net"].notna() & ~ev.index.isin(clean.index)).sum())
    logger.info(f"validation: {blanked} of {len(ev)} labels blanked by the purge against the test start")
    scores.merge(known, on=["decision_date", "symbol"], how="left", validate="one_to_one").to_parquet(work / "val_scores.parquet", index=False)

    sessions = [_date(s) for s in inp.sessions]
    head_train.write_head_manifest(
        weights_path=work / "head.pt", models=models, relations=spec.relations, run=spec.run, fold=spec.year,
        cutoff=windows.cutoff_for(spec.year, sessions), parent_manifest=spec.encoder_manifest, input_files=edge_files,
        eligible_count=int(sum(int(d.mask.sum()) for d in lists)), max_window_end=max(used), code_commit=spec.code_commit,
        config_hash=_sha(key), imputer=imputer, winsor=winsor, corr_knn_direction=spec.corr_knn_direction)
    _atomic(work / "run_record.json", json.dumps({
        **key, "code": code_state(tree), "empty_columns": list(imputer.empty), "types_absent": sorted({"same_sector", "same_promoter_group", "corr_knn", "index_comembership"} - set(spec.relations)),
        "training_dates": len(lists), "validation_labels_blanked": blanked, "validation_rows": int(len(ev)), "edge_sidecars": sidecars, "dropped_dates": [str(d) for d in dropped],
        "val_scores_sha256": lineage.sha256_file(work / "val_scores.parquet")}, sort_keys=True, indent=2))
    os.replace(work, final)
    return final


def _record(folder: Path) -> dict:
    try:
        rec = json.loads((folder / "run_record.json").read_text(encoding="utf-8"))
        if lineage.sha256_file(folder / "val_scores.parquet") != rec["val_scores_sha256"]:
            raise FoldRefusal(f"{folder}: the validation scores changed after the run")
        (folder / "head.pt").stat()
    except OSError as e:
        raise FoldRefusal(f"missing input: {e}") from e
    return rec


def decide(load, out_root, *, years=DECIDE_YEARS, horizons=DECIDE_HORIZONS, tree=dict, code_commit="unknown") -> dict:
    """Rule A1.5.5, computed from the stored validation scores of every fold, horizon and run: stop when the seed-mean rank IC, averaged across
    folds, is at or below 0 at BOTH horizons. Nothing is typed in; the hashes of every input go into the decision."""
    out_root = Path(out_root)
    path = out_root / "decision.json"
    if path.exists():
        raise FoldRefusal(f"{path} exists: the decision is made once")
    inputs, ic, settings, encoders, weights, now = {}, {}, set(), {}, {}, tree()
    for h in horizons:
        per_fold = []
        for year in years:
            inp = load(h, data_end(year))
            _refuse_trial(inp)
            per_run, history = [], fingerprint(inp, data_end(year))
            for r in range(head_train.RUNS):
                folder = run_dir(out_root, year, h, r)
                rec = _record(folder)
                if (rec["year"], rec["horizon"], rec["run"]) != (year, h, r):             # a copied folder is not a second run
                    raise FoldRefusal(f"{folder} holds the run of year {rec['year']}, h={rec['horizon']}, run {rec['run']}")
                sha = lineage.sha256_file(folder / "head.pt")
                if sha in weights:
                    raise FoldRefusal(f"{folder} and {weights[sha]} hold the same weights: one run was counted twice")
                weights[sha] = folder
                check_code(rec["code"], now, folder)
                if rec.get("inputs_manifest_sha256") != inp.manifest_sha:
                    raise FoldRefusal(f"{folder}: trained on another frozen input folder")
                if rec["history_fingerprint"] != history:
                    raise FoldRefusal(f"{folder}: trained on another price or corporate-action history")
                settings.add((tuple(rec["relations"]), rec["corr_knn_direction"], rec["epochs"], rec["kg_version"], json.dumps(rec["code"]["versions"], sort_keys=True),
                              rec["atr_definition"], rec["empty_inputs"]))
                encoders.setdefault(year, set()).add(rec["encoder_manifest_sha256"])
                for name in ("run_record.json", "val_scores.parquet"):
                    inputs[(folder / name).relative_to(out_root).as_posix()] = lineage.sha256_file(folder / name)
                v = wf.rank_ic_by_date(pd.read_parquet(folder / "val_scores.parquet")).dropna()
                if not len(v):
                    raise FoldRefusal(f"{folder}: no validation date has a rank IC")
                per_run.append(float(v.mean()))
            per_fold.append(float(np.mean(per_run)))
        ic[str(h)] = float(np.mean(per_fold))
    mixed = sorted(y for y, s in encoders.items() if len(s) != 1)
    if mixed:
        raise FoldRefusal(f"the runs of fold(s) {mixed} do not share one encoder")
    if len(settings) != 1:
        raise FoldRefusal(f"the runs do not share one set of settings: {sorted(map(str, settings))}")
    doc = {"rule": "A1.5.5", "mean_validation_rank_ic": ic, "decision": "stop" if all(v <= 0 for v in ic.values()) else "continue",
           "years": list(years), "inputs": inputs, "code_commit": code_commit}
    _atomic(path, json.dumps(doc, sort_keys=True, indent=2))
    return doc


def test_year(inp: FoldInputs, spec: Spec, encoder, out_root, device: str = "cpu") -> Path:
    """Score the test year with the saved head, only behind a `continue` decision whose inputs are all unchanged."""
    _refuse_trial(inp)
    _check_spec(spec)
    out_root = Path(out_root)
    try:
        doc = json.loads((out_root / "decision.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise FoldRefusal(f"no rule A1.5.5 decision: run `decide` first ({e})") from e
    if doc["decision"] != "continue":
        raise FoldRefusal(f"the decision is {doc['decision']!r}: no test year is scored")
    for rel, sha in doc["inputs"].items():
        p = out_root / rel
        if not p.is_file() or lineage.sha256_file(p) != sha:
            raise FoldRefusal(f"an input of the decision is missing or changed: {rel}")
    folder = run_dir(out_root, spec.year, spec.horizon, spec.run)
    rec = _record(folder)
    check_code(rec["code"], spec.tree(), folder)
    fold = fold_of(inp.sessions, spec.horizon, spec.year)
    _check_encoder(spec, fold, inp.sessions)
    now = json.loads(json.dumps(_key(inp, spec, data_end(spec.year))))
    changed = sorted(k for k, v in _compared(now).items() if rec.get(k) != v)
    if changed:
        raise FoldRefusal(f"{folder}: trained with other inputs ({', '.join(changed)})")
    out = folder / "test_scores.parquet"
    if out.exists():
        raise FoldRefusal(f"{out} exists: a test year is scored once")
    manifest = Path(str(folder / "head.pt") + lineage.MANIFEST_SUFFIX)
    lineage.verify_chain(manifest, _date(fold.test_start), [_date(s) for s in inp.sessions])
    imputer, _ = head_train.load_preprocessing(manifest)

    rows = _window_rows(inp, fold.test_start, fold.test_end + pd.Timedelta(days=1))[["decision_date", "symbol", *inp.cols]]
    z, ok = _encode(encoder, inp, rows, device)
    coverage(inp, rows, ok)
    traded = _traded(inp)
    kept = ok & np.array([s in traded.get(d, set()) for d, s in zip(rows["decision_date"], rows["symbol"])], bool)
    x = _x(z, kept, rows, imputer)
    states = torch.load(folder / "head.pt", map_location=device, weights_only=True)
    models = []
    for state in states:
        m = HeadModel(len(next(iter(x.values()))), tuple(spec.relations)).to(device)
        m.load_state_dict(state)
        models.append(m.eval())
    edges, _, _ = stage_edges(inp, spec.relations, set(rows["decision_date"]), traded)
    tmp = out.with_name(out.name + ".tmp")
    _score(models, inp, spec, x, edges).to_parquet(tmp, index=False)
    os.replace(tmp, out)
    return out
