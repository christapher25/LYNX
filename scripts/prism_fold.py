"""R27-FOLD: the command that runs one stage of a P3 fold (prism/fold.py). A real run is LEAD's: it needs the owner's D-10 and D-11 and a job entry.

    python -m scripts.prism_fold prepare   --version N --kg-version V --fold 2016 --horizons 20 --i-am-lead
                                           writes PRISM_DIR/inputs/N, a TRIAL folder for coverage only; never a 2025 label
    python -m scripts.prism_fold prepare   --version N --kg-version V --all-folds --horizons 20 60 --i-am-lead
                                           the FULL folder, for every fold's stages (owner, 2026-12-23): labels up to 2024 only, never 2025
    python -m scripts.prism_fold coverage  --inputs F --fold Y --horizon h --run r --encoder-manifest P --edge-types same_sector corr_knn
                                           --corr-direction target_to_source --i-am-lead
    python -m scripts.prism_fold train-val ... the same, with --atr-definition wilder20 --empty-inputs missing
    python -m scripts.prism_fold decide    --inputs F --i-am-lead
    python -m scripts.prism_fold test      ... as train-val

Every stage after prepare reads the frozen folder, the edge files and the encoder, nothing else.

coverage needs neither --atr-definition nor --empty-inputs; train-val and test need both.

Candidates, labels and the 37 inputs come from B1's own functions (scripts/run_m4.py), so they are B1's. prepare writes the labels in one file per
decision year; only train-val opens them, and only for years before its test year. A late validation label reads test-year prices; it is purged
before use. 2016-2024 labels are opened before the decision, each year being the next fold's validation year; only 2025 stays unopened."""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

import pandas as pd
from loguru import logger

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config  # noqa: E402
from prism import fold as F  # noqa: E402
from prism import fold_inputs, gates, head_features, head_train  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
EDGE_TYPES = ("same_sector", "same_promoter_group", "corr_knn")
OWNER_EDGE_TYPES = ("corr_knn", "same_sector")          # A1.9 C9 (D-12): exactly these two for the first run
OWNER_CORR_DIRECTION = "target_to_source"              # A1.9 C5 (D-10): from the picked neighbour (dst) to the stock that picked it (src)


def read_bars(symbol: str) -> pd.DataFrame | None:
    path = Path(config.ADJUSTED_PRICES_DIR) / f"{symbol}.parquet"
    return pd.read_parquet(path, columns=["DATE", "ADJ_HIGH", "ADJ_LOW", "ADJ_CLOSE"]) if path.exists() else None


def b1_rows(horizon: int, end, b1=None, *, labels: bool = True, bars=read_bars) -> tuple[list, pd.DataFrame, list]:
    """(sessions, rows, input columns) from B1's own helpers, rows with a decision date before `end` only. With `labels=False` (coverage
    and test) B1's labeller does not run at all: the inputs need the candidates only."""
    if b1 is None:
        from scripts import run_m4 as b1
    sessions = b1._sessions()
    with b1.routed(False):
        everything = b1._candidates(sessions)
        cands = everything[everything["decision_date"] < pd.Timestamp(end)]
        # A1.1 step 3, "exactly M4's labels": B1 subtracts the impact floor after its labeller (scripts/run_m4.py), so the same call is made here
        base = b1.run_m3._apply_impact(b1._labels(cands, horizon, sessions), "floor") if labels else cands
        # the input panel is built (or read) for ALL candidates, as B1 does (run_m4.py, tune): build_m4_inputs refuses a column that is empty
        # over the whole panel, and delivery, price bands and pledging are empty in the early years. No label is involved; rows are cut after.
        panel, cols = b1._features(everything, sessions)
    keys = ["decision_date", "symbol"]
    inputs = panel[keys + [c for c in cols if c in panel]]
    rows = base[keys + (["label_end_date", "y_net"] if labels else [])].merge(inputs, on=keys, how="left", validate="one_to_one")
    if labels:
        rows["atr_pct_20"] = head_features.atr_pct_20(rows, bars)
    return [s.date() for s in sessions], rows, list(cols)


def make_loader(inputs, kg_dir, *, with_rows: bool = True, labels: bool = True):
    """load(horizon, end) -> FoldInputs, from the frozen folder `prepare` wrote and nothing else."""
    def load(horizon: int, end) -> F.FoldInputs:
        return fold_inputs.load(inputs, horizon, end, kg_dir=kg_dir, labels=labels, with_rows=with_rows)

    return load


def load_encoder(manifest, device: str):
    import json

    import torch

    from prism.model import PrismEncoder
    manifest = Path(manifest)
    weights = manifest.parent / json.loads(manifest.read_text(encoding="utf-8"))["weights_file"]
    model = PrismEncoder()
    model.load_state_dict(torch.load(weights, map_location="cpu", weights_only=True))
    return model.to(device).eval()


def commit_of_clean_tree(run=subprocess.run) -> str:
    """The commit the run is made from. A tree with changes is refused: the manifest would name code that did not run."""
    git = lambda *a: run(["git", *a], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    if git("status", "--porcelain"):
        raise F.FoldRefusal("the working tree has changes: commit first, a fold runs from a commit")
    return git("rev-parse", "HEAD")


def head_tree(run=subprocess.run) -> dict:
    """{path: blob id} of every file HEAD holds. The tree is clean when this is used, so these are the files that run."""
    out = run(["git", "ls-tree", "-r", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return {path: info.split()[2] for info, path in (line.split("\t", 1) for line in out.splitlines() if "\t" in line)}


def _check_edge_types(types) -> None:
    if tuple(sorted(types)) != OWNER_EDGE_TYPES:
        raise F.FoldRefusal(f"the owner decided D-12: --edge-types {' '.join(OWNER_EDGE_TYPES)}")


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stage", choices=["prepare", "coverage", "train-val", "decide", "test"])
    ap.add_argument("--fold", type=int)
    ap.add_argument("--all-folds", action="store_true", help="prepare only, instead of --fold: the full folder; still no 2025 label")
    ap.add_argument("--horizon", type=int, choices=[5, 20, 60])
    ap.add_argument("--run", type=int, choices=range(head_train.RUNS))
    ap.add_argument("--encoder-manifest", type=Path)
    ap.add_argument("--kg-version", help="prepare only: the version of the built edge files")
    ap.add_argument("--horizons", type=int, nargs="+", choices=[5, 20, 60], help="prepare only: the label horizons to write; no default")
    ap.add_argument("--version", help="prepare only: the name of the new frozen folder; an existing one is refused")
    ap.add_argument("--inputs", type=Path, help="the frozen folder prepare wrote; every stage after it needs it")
    ap.add_argument("--kg-dir", type=Path, default=None, help="default: config.KG_DIR")
    ap.add_argument("--corr-direction", choices=head_train.CORR_DIRECTIONS, default=None, help="owner item D-10: no default")
    ap.add_argument("--atr-definition", choices=[head_features.ATR_DEFINITION], default=None,
                    help="owner item D-13: no default; train-val refuses without the owner's answer")
    ap.add_argument("--empty-inputs", choices=[head_features.EMPTY_AS_MISSING], default=None,
                    help="owner item D-14: no default; an input with no value in the training fold")
    ap.add_argument("--edge-types", nargs="+", choices=EDGE_TYPES, default=list(OWNER_EDGE_TYPES))
    ap.add_argument("--out-root", type=Path, default=None, help="default: config.PRISM_DIR / head")
    ap.add_argument("--device", default=None, help="default: cuda when there is one")
    ap.add_argument("--i-am-lead", action="store_true", help="required: a real fold is LEAD's")
    return ap


def main(argv=None, *, check_gates=gates.check_gates, commit=commit_of_clean_tree, tree=head_tree, loader=make_loader,
         encoder=load_encoder) -> int:
    args = parser().parse_args(argv)
    if not args.i_am_lead:
        print("refusing: a real fold is LEAD's (--i-am-lead)", file=sys.stderr)
        return 2
    os.environ.setdefault(head_train.CUBLAS_VAR, head_train.CUBLAS_VALUE)          # before CUDA starts
    out_root = args.out_root or config.PRISM_DIR / "head"
    kg_dir = args.kg_dir or config.KG_DIR
    try:
        if args.stage == "prepare":
            head = commit()                  # change d: prepare refuses a tree with changes
            if args.all_folds and args.fold is not None:
                raise F.FoldRefusal("prepare takes --fold (a trial folder) or --all-folds, not both")
            missing = [n for n in ("version", "kg_version", "fold", "horizons") if getattr(args, n) is None and not (n == "fold" and args.all_folds)]
            if missing:
                named = ", ".join("--" + n.replace("_", "-") + (" (or --all-folds)" if n == "fold" else "") for n in missing)
                raise F.FoldRefusal(f"prepare needs: {named}")
            _check_edge_types(args.edge_types)
            fold_inputs.check_scope(args.fold, args.horizons)
            check_gates(need_gpu=False, real_fold=True)
            from scripts import run_m4 as b1
            folder = fold_inputs.prepare(config.PRISM_DIR / "inputs", args.version, b1=b1, adjusted_dir=config.ADJUSTED_PRICES_DIR,
                                         actions_dir=config.CORPORATE_ACTIONS_DIR, kg_dir=kg_dir, kg_version=args.kg_version,
                                         relations=args.edge_types, code_commit=head, tree=tree, fold=args.fold, horizons=args.horizons)
            logger.info("inputs frozen in {}", folder)
            return 0
        if args.stage == "decide":
            head = commit()                  # first: a tree with changes is refused before anything is read
            if args.inputs is None:
                raise F.FoldRefusal("decide needs: --inputs")
            doc = F.decide(loader(args.inputs, kg_dir, with_rows=False, labels=False), out_root, tree=tree, code_commit=head)
            logger.info("decision: {} (mean validation rank IC {})", doc["decision"], doc["mean_validation_rank_ic"])
            return 0
        missing = [n for n in ("fold", "horizon", "run", "encoder_manifest", "inputs") if getattr(args, n) is None]
        if missing:
            raise F.FoldRefusal(f"{args.stage} needs: {', '.join('--' + n.replace('_', '-') for n in missing)}")
        if args.stage == "train-val" and args.fold > F.DECIDE_YEARS[-1]:          # its validation year would be 2025, which has no label
            raise F.FoldRefusal(f"train-val of fold {args.fold} would need labels of 2025 or later: they stay unopened (owner, 2026-12-23)")
        _check_edge_types(args.edge_types)
        if args.corr_direction not in (None, OWNER_CORR_DIRECTION):
            raise F.FoldRefusal(f"the owner decided D-10: --corr-direction {OWNER_CORR_DIRECTION}")
        import torch
        device = args.device or ("cuda" if torch.cuda.is_available() else "cpu")
        check_gates(need_gpu=device.startswith("cuda"), real_fold=True)
        spec = F.Spec(args.fold, args.horizon, args.run, tuple(args.edge_types), args.corr_direction, args.encoder_manifest,
                      code_commit=commit(), tree=tree,
                      atr_definition=args.atr_definition, empty_inputs=args.empty_inputs)
        F._check_spec(spec)
        if args.stage != "coverage":          # coverage trains and scores nothing: neither D-13 nor D-14 bears on it
            F._check_atr(spec)
            F._check_empty(spec)
        end = F.data_end(args.fold) if args.stage != "test" else F.data_end(args.fold + 1)
        inp = loader(args.inputs, kg_dir, labels=args.stage == "train-val")(args.horizon, end)
        model = encoder(args.encoder_manifest, device)
        stage = {"coverage": F.run_coverage, "train-val": F.train_val, "test": F.test_year}[args.stage]
        result = stage(inp, spec, model, out_root, device)
        logger.info("{} done: {}", args.stage, result if args.stage != "coverage" else f"{len(result)} dates")
        return 0
    except (F.FoldRefusal, gates.GateRefusal) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
