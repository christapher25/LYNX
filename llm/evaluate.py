"""L2: evaluation of the extractor against gold labels (LLM_PREREG sections 3, 4 and Amendment 1). Synthetic or labelled files in, numbers out. No model
runs here. One annotator's labels are the gold; a second file only measures agreement.

Class of an item = its event_type, or "not_event". A prediction file holds only the events the extractor wrote (L1 writes no row for a non-event),
so an id missing from it is predicted not_event; an id that is not in the gold file is refused."""
from __future__ import annotations

import csv
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from llm.schema import EVENT_TYPES, HORIZONS, MAGNITUDES, POLARITY_INT

NOT_EVENT, RARE = "not_event", "rare"
CLASSES = (*EVENT_TYPES, NOT_EVENT)
MIN_GOLD = 5                          # O-5: a class needs at least this many gold items to enter the macro-F1
BOOTSTRAP_N, BOOTSTRAP_SEED = 10_000, 0
BAR = {"macro_f1": 0.70, "material_precision": 0.80, "span_verbatim": 1.0}
MATERIAL = ("material", "transformative")
FIELDS = ("event_type", "polarity", "magnitude", "horizon")


class EvalRefused(ValueError):
    pass


# ----------------------------------------------------------------------------------------------------------------- inputs
def _rows(path) -> list[dict]:
    path = Path(path)
    if path.suffix == ".parquet":
        import pandas as pd
        return pd.read_parquet(path).to_dict("records")
    csv.field_size_limit(10_000_000)
    with open(path, newline="", encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def _norm_pol(v):
    if v is None or v == "":
        return ""
    s = str(v).strip()
    try:
        return str(int(float(s)))
    except ValueError:
        return {"+": "1", "-": "-1"}.get(s, s)


def _clean(v):
    return "" if v is None or (isinstance(v, float) and v != v) else str(v)


def load_gold(path, items_path=None) -> dict:
    """id -> {is_event, event_type, polarity, magnitude, horizon, source_span, text}. Refuses duplicates and anything outside the schema.
    A label file carries no announcement text: `items_path` (item_id, text) supplies it."""
    texts = None if items_path is None else {_clean(r.get("item_id")): _clean(r.get("text")) for r in _rows(items_path)}
    out = {}
    for r in _rows(path):
        i = _clean(r.get("item_id"))
        if not i:
            raise EvalRefused("gold row without item_id")
        if i in out:
            raise EvalRefused(f"duplicate gold id {i}")
        row = {k: _clean(r.get(k)) for k in ("is_event", *FIELDS, "source_span", "text")}
        row["polarity"] = _norm_pol(row["polarity"])
        if texts is not None:
            if i not in texts:
                raise EvalRefused(f"gold {i}: no item text")
            row["text"] = texts[i]
        validate_gold_row(i, row)
        out[i] = row
    if not out:
        raise EvalRefused("gold file is empty")
    return out


def validate_gold_row(i, row) -> None:
    if row["is_event"] == "no":
        if any(row[f] for f in (*FIELDS, "source_span")):
            raise EvalRefused(f"gold {i}: a non-event carries other fields")
        return
    if row["is_event"] != "yes":
        raise EvalRefused(f"gold {i}: is_event must be yes or no")
    allowed = {"event_type": EVENT_TYPES, "polarity": ("-1", "0", "1"), "magnitude": ("minor", "material", "transformative"),
               "horizon": ("immediate", "short", "medium", "long")}
    for f, ok in allowed.items():
        if row[f] not in ok:
            raise EvalRefused(f"gold {i}: {f} {row[f]!r} is outside the schema")
    if not row["source_span"].strip():
        raise EvalRefused(f"gold {i}: empty source_span")


def load_predictions(path, gold_ids) -> dict:
    """id -> event row (L1 output: seq_id, event_type, polarity, magnitude, horizon, source_span). Refuses duplicates and unknown ids."""
    out = {}
    for r in _rows(path):
        i = _clean(r.get("seq_id") or r.get("item_id"))
        if i in out:
            raise EvalRefused(f"duplicate prediction id {i}")
        if i not in gold_ids:
            raise EvalRefused(f"prediction id {i} is not in the gold file")
        row = {k: _clean(r.get(k)) for k in (*FIELDS, "source_span")}
        row["polarity"] = _norm_pol(row["polarity"])
        if row["event_type"] not in EVENT_TYPES:
            raise EvalRefused(f"prediction {i}: event_type {row['event_type']!r} is outside the schema")
        out[i] = row
    return out


# ----------------------------------------------------------------------------------------------------------------- arrays
def _arrays(gold: dict, pred: dict):
    ids = sorted(gold)
    g_cls = [gold[i]["event_type"] if gold[i]["is_event"] == "yes" else NOT_EVENT for i in ids]
    p_cls = [pred[i]["event_type"] if i in pred else NOT_EVENT for i in ids]
    g_mat = [gold[i]["is_event"] == "yes" and gold[i]["magnitude"] in MATERIAL for i in ids]
    p_mat = [i in pred and pred[i]["magnitude"] in MATERIAL for i in ids]
    return ids, g_cls, p_cls, np.array(g_mat), np.array(p_mat)


def pool_classes(g_cls, p_cls, min_gold: int = MIN_GOLD):
    """(kept classes in macro order, excluded {class: gold count}, pooled gold labels, pooled predicted labels). A class with fewer than
    min_gold gold items is excluded from the macro and pooled into one `rare` class (which itself enters the macro only if it reaches min_gold)."""
    counts = {c: g_cls.count(c) for c in CLASSES}
    small = {c: n for c, n in counts.items() if n < min_gold}
    mp = lambda c: RARE if c in small else c      # noqa: E731
    pg, pp = [mp(c) for c in g_cls], [mp(c) for c in p_cls]
    kept = [c for c in CLASSES if c not in small]
    if sum(counts[c] for c in small) >= min_gold:
        kept.append(RARE)
    return kept, {c: n for c, n in small.items()}, pg, pp


def _prf(tp, fp, fn):
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    return p, r, (2 * p * r / (p + r) if p + r else 0.0)


def per_type(g_cls, p_cls) -> dict:
    out = {}
    for c in CLASSES:
        tp = sum(g == c and p == c for g, p in zip(g_cls, p_cls))
        fp = sum(g != c and p == c for g, p in zip(g_cls, p_cls))
        fn = sum(g == c and p != c for g, p in zip(g_cls, p_cls))
        pr, rc, f1 = _prf(tp, fp, fn)
        out[c] = {"gold": tp + fn, "predicted": tp + fp, "precision": pr, "recall": rc, "f1": f1}
    return out


def macro_f1(g_cls, p_cls, min_gold: int = MIN_GOLD) -> float:
    kept, _, pg, pp = pool_classes(g_cls, p_cls, min_gold)
    if not kept:
        return float("nan")
    f = []
    for c in kept:
        tp = sum(g == c and p == c for g, p in zip(pg, pp))
        fp = sum(g != c and p == c for g, p in zip(pg, pp))
        fn = sum(g == c and p != c for g, p in zip(pg, pp))
        f.append(_prf(tp, fp, fn)[2])
    return float(np.mean(f))


def material_precision(gold: dict, pred: dict) -> tuple[float | None, int]:
    """Among predicted events with magnitude material/transformative, the share whose gold is an event of the same type with magnitude
    material/transformative. (None, 0) when nothing is predicted material."""
    chosen = [i for i, p in pred.items() if p["magnitude"] in MATERIAL]
    if not chosen:
        return None, 0
    ok = sum(gold[i]["is_event"] == "yes" and gold[i]["event_type"] == pred[i]["event_type"] and gold[i]["magnitude"] in MATERIAL for i in chosen)
    return ok / len(chosen), len(chosen)


def span_verbatim(pred: dict, gold: dict) -> tuple[float | None, list]:
    """Share of stored spans that are an exact substring of the source text, and the ids that are not. A missing source text counts as a failure."""
    if not pred:
        return None, []
    bad = [i for i, p in pred.items() if not p["source_span"] or not gold[i]["text"] or p["source_span"] not in gold[i]["text"]]
    return 1 - len(bad) / len(pred), sorted(bad)


def _event_right(g_cls, p_cls) -> list[bool]:
    """Per item: does the model's event / not-an-event decision equal the gold one? The type does not count. An unanswered item has no predicted
    row, so it is read as not an event, as for macro-F1."""
    return [(g == NOT_EVENT) == (p == NOT_EVENT) for g, p in zip(g_cls, p_cls)]


# ----------------------------------------------------------------------------------------------------------------- bootstrap
def bootstrap(gold: dict, pred: dict, *, n: int = BOOTSTRAP_N, seed: int = BOOTSTRAP_SEED) -> dict:
    """95% percentile intervals over `n` resamples of items with a generator seeded by `seed`: macro-F1, material precision, per-type F1,
    event-or-not accuracy.
    The class set is fixed from the full sample (a class is not re-qualified inside a resample)."""
    ids, g_cls, p_cls, g_mat, p_mat = _arrays(gold, pred)
    kept, _, pg, pp = pool_classes(g_cls, p_cls)
    rng = np.random.default_rng(seed)
    w = rng.multinomial(len(ids), np.full(len(ids), 1 / len(ids)), size=n).astype(float)          # how often each item is drawn, per resample

    def f1_of(gl, pl, classes):
        out = []
        for c in classes:
            g = np.array([x == c for x in gl], float)
            p = np.array([x == c for x in pl], float)
            tp, gs, ps = w @ (g * p), w @ g, w @ p
            with np.errstate(divide="ignore", invalid="ignore"):
                f = np.where(gs + ps > 0, 2 * tp / (gs + ps), 0.0)
            out.append(f)
        return np.array(out)

    macro = f1_of(pg, pp, kept).mean(axis=0) if kept else np.full(n, np.nan)
    per = f1_of(g_cls, p_cls, CLASSES)
    ok = np.array([i in pred and gold[i]["is_event"] == "yes" and gold[i]["event_type"] == pred[i]["event_type"] and gold[i]["magnitude"] in MATERIAL
                   for i in ids], float)
    num, den = w @ (ok * p_mat), w @ p_mat.astype(float)
    with np.errstate(divide="ignore", invalid="ignore"):
        mp = np.where(den > 0, num / den, np.nan)
    ci = lambda a: [float(np.nanpercentile(a, 2.5)), float(np.nanpercentile(a, 97.5))] if np.isfinite(a).any() else [None, None]   # noqa: E731
    return {"macro_f1": ci(macro), "material_precision": ci(mp), "per_type_f1": {c: ci(per[k]) for k, c in enumerate(CLASSES)},
            "event_accuracy": ci(w @ np.array(_event_right(g_cls, p_cls), float) / len(ids)), "resamples": n, "seed": seed}


# ----------------------------------------------------------------------------------------------------------------- report and bar
def evaluate(gold: dict, pred: dict, *, n_boot: int = BOOTSTRAP_N) -> dict:
    ids, g_cls, p_cls, _, _ = _arrays(gold, pred)
    kept, excluded, _, _ = pool_classes(g_cls, p_cls)
    mp, n_mat = material_precision(gold, pred)
    sv, bad = span_verbatim(pred, gold)
    types, intervals = per_type(g_cls, p_cls), bootstrap(gold, pred, n=n_boot)
    small = [c for c in CLASSES if types[c]["gold"] < MIN_GOLD]
    for c in small:                                                   # too few items to say anything: counts only
        types[c] = {"gold": types[c]["gold"], "predicted": types[c]["predicted"], "status": "not evaluated"}
        intervals["per_type_f1"][c] = None
    return {"items": len(ids), "macro_f1": macro_f1(g_cls, p_cls), "macro_classes": kept, "excluded_classes": excluded, "not_evaluated": small,
            "per_type": types, "material_precision": mp, "material_predicted": n_mat, "span_verbatim": sv, "span_failures": bad,
            "intervals": intervals, "event_accuracy": float(np.mean(_event_right(g_cls, p_cls)))}       # reported only; pass_bar never reads it


RUN_KEYS = ("input_sha256", "template_sha256", "settings_sha256", "model")


def load_run(ledger_path) -> dict:
    """What identifies the extraction run whose ledger this is: the run.json beside it."""
    try:
        meta = json.loads(Path(ledger_path).with_name("run.json").read_text(encoding="utf-8"))
        return {"input_sha256": meta["input_sha256"], "template_sha256": meta["template_sha256"], "settings_sha256": meta["settings_sha256"],
                "model": {"id": meta["model"]["id"], "revision": meta["model"]["revision"]}}
    except (OSError, ValueError, KeyError, TypeError):
        raise EvalRefused("no readable run.json of the extraction run beside the ledger") from None


def load_invariance(path, run: dict | None) -> dict:
    """The invariance result file: every fixture ran with every substitute, and (when the run is known) with the run's model, revision, template and
    settings. A run without an answer is a change, so a file that reports one and lists no change is not what the runner writes: refused."""
    from llm import invariance                      # imports this module
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        out = {k: d[k] for k in ("model_id", "model_revision", "template_sha256", "settings_sha256", "fixtures", "statuses", "changes")}
        runs = sum(out["statuses"].values())
        unanswered = sum(v for k, v in out["statuses"].items() if k not in ("event", "non_event"))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        raise EvalRefused("the invariance file is missing or unreadable") from None
    full = len(invariance.FIXTURES)
    if out["fixtures"] != full or runs != full * (1 + len(invariance.SUBSTITUTES)) or not isinstance(out["changes"], list):
        raise EvalRefused(f"the invariance file does not hold all {full} fixtures with every substitute")
    if unanswered and not out["changes"]:
        raise EvalRefused("the invariance file has runs without an answer and lists no change")
    if run is not None:
        want = {"model_id": run["model"]["id"], "model_revision": run["model"]["revision"], "template_sha256": run["template_sha256"],
                "settings_sha256": run["settings_sha256"]}
        other = [k for k, v in want.items() if out[k] != v]
        if other:
            raise EvalRefused(f"the invariance file is from another run ({', '.join(other)} differ)")
    return out


UNANSWERED = ("dropped", "refused", "answer_cut")          # no answer from the model: the scoring reads them as not_event
NO_ANSWER = "no_answer"                                    # no class at all, so it earns nothing anywhere


def load_run_statuses(path, gold_ids, predicted_ids) -> dict:
    """{id: status} from an extraction run's ledger.jsonl. It must cover exactly these ids, once each, and its events must be the predictions."""
    out = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
            item_id, status = str(rec["id"]), rec["status"]
        except (ValueError, KeyError, TypeError):
            raise EvalRefused("the ledger has an unreadable line") from None
        if status not in ("event", "non_event", *UNANSWERED):
            raise EvalRefused(f"ledger {item_id}: unknown status {status!r}")
        if item_id in out:
            raise EvalRefused(f"ledger {item_id}: listed twice")
        out[item_id] = status
    ids = set(gold_ids)
    if set(out) != ids:
        raise EvalRefused(f"the ledger is not the run over these items ({len(set(out) - ids)} extra, {len(ids - set(out))} missing)")
    if {i for i, v in out.items() if v == "event"} != set(predicted_ids):
        raise EvalRefused("the ledger's events are not the predictions: they are not from the same run")
    return out


def unanswered_report(gold: dict, pred: dict, statuses: dict) -> dict:
    """For information, never judged: the counts, and macro-F1 with every dropped, refused or cut item counted as wrong. Only a gold non-event
    changes: an unanswered gold event is wrong already."""
    failed = [i for i, v in statuses.items() if v in UNANSWERED]
    free = {i for i in failed if gold[i]["is_event"] != "yes"}
    ids, g_cls, p_cls, _, _ = _arrays(gold, pred)
    p_cls = [NO_ANSWER if i in free else c for i, c in zip(ids, p_cls)]
    return {"counts": {s: sum(v == s for v in statuses.values()) for s in UNANSWERED}, "gold_non_event": len(free),
            "macro_f1_counted_wrong": macro_f1(g_cls, p_cls), "note": "for information, not judged"}


def pass_bar(report: dict, invariance_changes: list | None) -> dict:
    """PASS/FAIL per criterion and overall. A criterion that cannot be computed (nothing predicted, invariance not run) is FAIL, never skipped."""
    ok = lambda v, bar: v is not None and v == v and round(v, 9) >= bar      # noqa: E731  a mean of floats exactly at the bar (0.6999999999999998) must pass
    crit = {
        "macro_f1": ok(report["macro_f1"], BAR["macro_f1"]),
        "material_precision": ok(report["material_precision"], BAR["material_precision"]),
        "span_verbatim": ok(report["span_verbatim"], BAR["span_verbatim"]),
        "invariance": invariance_changes is not None and len(invariance_changes) == 0,
    }
    res = {k: "PASS" if v else "FAIL" for k, v in crit.items()}
    res["overall"] = "PASS" if all(crit.values()) else "FAIL"
    return res


# ----------------------------------------------------------------------------------------------------------------- humans
SINGLE_ANNOTATOR = "single annotator, agreement not measured"
KAPPA_NOTED_BELOW = 0.6                # reported, never a block


def _check_labels(name, item_id, row) -> None:
    """The second file's values must be in the schema (an empty field is left unscored); a typo would otherwise read as a disagreement."""
    value = {k: _clean(row.get(k)) for k in ("is_event", *FIELDS)}
    allowed = {"is_event": ("yes", "no"), "event_type": EVENT_TYPES, "polarity": tuple(POLARITY_INT), "magnitude": MAGNITUDES, "horizon": HORIZONS}
    value["polarity"] = _norm_pol(value["polarity"])
    allowed["polarity"] = tuple(_norm_pol(v) for v in allowed["polarity"])
    for field, v in value.items():
        if (v or field == "is_event") and v not in allowed[field]:
            raise EvalRefused(f"{name} {item_id}: {field} {row.get(field)!r} is outside the schema")


def _labels(path) -> dict:
    out = {}
    for r in _rows(path):
        i = _clean(r.get("item_id"))
        if i in out:
            raise EvalRefused(f"{Path(path).name}: duplicate item_id {i}")
        missing = [c for c in ("is_event", *FIELDS, "source_span") if c not in r]
        if not i or missing:
            raise EvalRefused(f"{Path(path).name}: not a label file (missing {missing or 'item_id'})")
        out[i] = r
    return out


def human_agreement(first_path, second_path, predictions: dict) -> dict:
    """Cohen's kappa per field between the two ORIGINAL label files (tools/labeling/agreement.py, not forked) over the items both labelled, with n, and
    the model's kappa against the FIRST file (the gold) on the same items. No adjudication: the gold is always the first file."""
    from tools.labeling import agreement
    first, second = _labels(first_path), _labels(second_path)
    for i, r in second.items():
        _check_labels(Path(second_path).name, i, r)
    both = sorted(first.keys() & second.keys())
    human = agreement.report(Path(first_path), Path(second_path))
    model = {i: ({"is_event": "yes", **predictions[i]} if i in predictions else {"is_event": "no"}) for i in both}
    events = [i for i in both if first[i]["is_event"] == "yes" and model[i]["is_event"] == "yes"]
    scores = {"is_event": agreement._score([(first[i]["is_event"], model[i]["is_event"]) for i in both])}
    for f in FIELDS:
        norm = _norm_pol if f == "polarity" else str
        scores[f] = agreement._score([(norm(first[i][f]), norm(model[i][f])) for i in events])
    fields = {}
    for f, m in scores.items():
        h = human[f]["kappa"]
        fields[f] = {"human_kappa": h, "n": human[f]["n"], "model_kappa": m["kappa"], "model_n": m["n"],
                     "note": "within noise" if h is not None and m["kappa"] is not None and m["kappa"] > h else ""}
    return {"items": len(both), "fields": fields,
            "below_0.6": [f for f, v in fields.items() if v["human_kappa"] is not None and v["human_kappa"] < KAPPA_NOTED_BELOW]}


# ----------------------------------------------------------------------------------------------------------------- invariance
def _swap(text: str, old: tuple, new: tuple):
    """`text` with the old (name, symbol, isin) replaced by the new ones: the name across any whitespace and in any case, the ISIN and the ticker as
    whole words. Returns (text, number of replacements)."""
    import re
    loose = lambda n: r"[\s\u00a0]+".join(re.escape(w) for w in n.split())      # noqa: E731  a name matches across any whitespace
    count = 0
    for o, n in zip(old, new):
        if not o or not o.strip():
            continue
        text, k = re.subn(r"(?<![\w])" + loose(o) + r"(?![\w])", lambda m, n=n: n, text, flags=re.IGNORECASE)
        count += k
    return text, count


def check_invariance(extract, items, substitutes) -> list:
    """`extract(Item) -> Result` is the L1 interface. Each item is run with its real company and with each substitute (symbol, isin, name) swapped in
    for the real name, ticker and ISIN everywhere in the text (any case, any whitespace). Returns the changes: items whose type, polarity, magnitude,
    horizon, status or span (read with the company's own name replaced by <N>) differ, and items where nothing could be replaced (the check would
    be blind there). Empty means invariant. `items` are dicts: id, symbol, isin, name, published_at, text."""
    from llm.extract import Item
    changes = []

    def key(name, res):
        if res.row is None:
            return (res.status,)
        r = res.row
        span = _swap(r["source_span"], (name, "", ""), ("<N>", "", ""))[0]
        return (res.status, r["event_type"], r["polarity"], r["magnitude"], r["horizon"], span)

    for it in items:
        base = key(it["name"], extract(Item(it["id"], it["symbol"], it["isin"], it["published_at"], it["text"])))
        answered = ("event", "non_event")
        for sym, isin, name in substitutes:
            text, n = _swap(it["text"], (it["name"], it["symbol"], it["isin"]), (name, sym, isin))
            if n == 0:
                changes.append({"id": it["id"], "substitute": name, "base": base, "got": "no company name, ticker or ISIN found in the text to substitute"})
                continue
            got = key(name, extract(Item(it["id"], sym, isin, it["published_at"], text)))
            if base[0] not in answered or got[0] not in answered:                 # the same refusal twice says nothing about invariance
                changes.append({"id": it["id"], "substitute": name, "base": base, "got": got, "why": "no answer"})
            elif got != base:
                changes.append({"id": it["id"], "substitute": name, "base": base, "got": got})
    return changes


# ----------------------------------------------------------------------------------------------------------------- locked test
# the manifest's keys, each found by a part that names no label file (the LLM code never does); "gold_dev" is only needed by the development runner
_SPLIT_NAMES = {"split": "label_split_v1.csv", "gold_test": "(its 100 rows)", "gold_dev": "(its 20 rows)", "items": "items.csv"}


def load_split(csv_path=None, json_path=None) -> dict:
    """{"tune": ids, "test": ids, "hashes": {"gold_test", "gold_dev", "items"}} from the committed split (label_split_v1). A split file that is not the
    recorded one is refused."""
    docs = Path(__file__).resolve().parents[1] / "docs" / "llm"
    csv_path, json_path = Path(csv_path or docs / "label_split_v1.csv"), Path(json_path or docs / "label_split_v1.json")
    recorded = json.loads(json_path.read_text(encoding="utf-8"))["sha256"]
    hashes = {name: next((v for k, v in recorded.items() if prefix in k), None) for name, prefix in _SPLIT_NAMES.items()}
    missing = sorted(k for k, v in hashes.items() if v is None and k != "gold_dev")
    if missing:
        raise EvalRefused(f"the split manifest records no hash for {missing}")
    hashes = {k: v for k, v in hashes.items() if v is not None}
    body = csv_path.read_bytes().replace(b"\r\n", b"\n")                  # a Windows checkout may change line ends only
    digest = hashlib.sha256(body).hexdigest()
    if digest != hashes.pop("split").lower():
        raise EvalRefused("the split file is not the recorded one")
    out = {"tune": set(), "test": set(), "hashes": hashes, "sha256": digest}
    for r in _rows(csv_path):
        out[r["split"]].add(r["item_id"])
    return out


def check_against_split(gold_ids, role: str, split: dict, gold_path, items_path) -> None:
    """Role `test`: exactly the locked ids, and the label and item files with the recorded hashes. Every other role: no locked id at all."""
    if role != "test":
        locked = sorted(set(gold_ids) & split["test"])
        if locked:
            raise EvalRefused(f"{len(locked)} item(s) of the locked test in a {role} run (first: {locked[0]}); they are scored only as role test")
        return
    if set(gold_ids) != split["test"]:
        raise EvalRefused(f"the gold ids are not the locked test ids ({len(set(gold_ids) - split['test'])} extra, {len(split['test'] - set(gold_ids))} missing)")
    files = {"gold_test": gold_path, "items": items_path}
    for name in [n for n in files if n in split["hashes"]]:            # the committed split (load_split) records both
        path = files[name]
        if path is None:
            raise EvalRefused("a test run needs --items (the item file)")
        if hashlib.sha256(Path(path).read_bytes()).hexdigest() != split["hashes"][name].lower():
            raise EvalRefused(f"{Path(path).name} is not the file recorded in the split (SHA-256 differs)")


def test_openings_path() -> Path:
    import config
    return Path(config.LLM_LEDGER_DIR) / "test_openings.jsonl"


def refuse_old_openings() -> None:
    """Openings were once kept under LLM_OUTPUT_DIR: a record there still counts, so nothing real runs while one exists."""
    import config
    old = Path(config.LLM_OUTPUT_DIR) / "test_openings.jsonl"
    if old != test_openings_path() and old.exists() and old.read_text(encoding="utf-8").strip():
        raise EvalRefused(f"a test opening is recorded under the old place ({old})")


def earlier_openings(path, *, log_path=None) -> list:
    """The openings already logged for this file (by path or content). Reads only."""
    if log_path is None:
        refuse_old_openings()
    log = Path(log_path) if log_path else test_openings_path()
    resolved = str(Path(path).resolve())
    digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    found = []
    if log.exists():
        for line in log.read_text(encoding="utf-8").splitlines():
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if rec.get("path") == resolved or rec.get("sha256") == digest:
                found.append(rec)
    return found


def open_scored_file(path, role: str, *, log_path=None, commit: str | None = None, model_id: str | None = None, clock=None, say=print) -> list:
    """Read a gold file. A file whose role is `test` is recorded in an append-only log first; opening one a second time prints a loud line and
    returns the earlier openings (the caller marks the verdict void). Other roles are not logged."""
    if role not in {"train", "dev", "test"}:
        raise EvalRefused(f"unknown role {role!r}")
    if role != "test":
        return []
    log = Path(log_path) if log_path else test_openings_path()
    resolved = str(Path(path).resolve())
    digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    earlier = earlier_openings(path, log_path=log)
    log.parent.mkdir(parents=True, exist_ok=True)
    rec = {"path": resolved, "sha256": digest, "opened_at": (clock() if clock else datetime.now(timezone.utc)).isoformat(),
           "code_commit": commit, "model_id": model_id}
    with open(log, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, sort_keys=True) + "\n")
        fh.flush()
    if earlier:
        say(f"SECOND OPENING: verdict void ({len(earlier)} earlier opening(s) of this test file; first at {earlier[0]['opened_at']})")
    return earlier
