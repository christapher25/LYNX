"""L2: the evaluator, on hand-computed synthetic cases. No model, nothing under data/."""
from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from llm import evaluate as ev
from scripts import llm_evaluate as cli
from tools.labeling import agreement

TEXT = "Alpha order worth Rs 50 crore received"


def g(et=None, mag="material", pol="1", hor="short", span="order worth", text=TEXT):
    if et is None:
        return {"is_event": "no", "event_type": "", "polarity": "", "magnitude": "", "horizon": "", "source_span": "", "text": text}
    return {"is_event": "yes", "event_type": et, "polarity": pol, "magnitude": mag, "horizon": hor, "source_span": span, "text": text}


def p(et, mag="material", pol="1", hor="short", span="order worth"):
    return {"event_type": et, "polarity": pol, "magnitude": mag, "horizon": hor, "source_span": span}


def tiny():
    """6 order_win, 5 not_event, 4 mna gold. order_win: 5 right, 1 missed. not_event: 4 right, 1 called order_win. mna all right."""
    gold, pred = {}, {}
    for k in range(6):
        gold[f"o{k}"] = g("order_win")
        if k < 5:
            pred[f"o{k}"] = p("order_win")
    for k in range(5):
        gold[f"n{k}"] = g()
    pred["n0"] = p("order_win")
    for k in range(4):
        gold[f"m{k}"] = g("mna")
        pred[f"m{k}"] = p("mna")
    return gold, pred


def test_per_type_and_macro_f1_by_hand_with_the_five_item_rule():
    gold, pred = tiny()
    _, g_cls, p_cls, _, _ = ev._arrays(gold, pred)
    pt = ev.per_type(g_cls, p_cls)
    assert pt["order_win"]["precision"] == pytest.approx(5 / 6) and pt["order_win"]["recall"] == pytest.approx(5 / 6)
    assert pt["not_event"]["f1"] == pytest.approx(0.8) and pt["mna"]["f1"] == 1.0
    assert ev.macro_f1(g_cls, p_cls) == pytest.approx((5 / 6 + 0.8) / 2)                         # mna has 4 gold items: not in the macro
    kept, excluded, _, _ = ev.pool_classes(g_cls, p_cls)
    assert kept == ["order_win", "not_event"] and excluded["mna"] == 4 and excluded["results_beat"] == 0
    assert ev.evaluate(gold, pred, n_boot=50)["excluded_classes"]["mna"] == 4


def test_a_class_with_exactly_five_gold_items_enters_and_the_pooled_rare_class_enters_only_at_five():
    gold = {f"a{k}": g("mna") for k in range(5)}
    pred = {f"a{k}": p("mna") for k in range(5)}
    _, g_cls, p_cls, _, _ = ev._arrays(gold, pred)
    assert ev.pool_classes(g_cls, p_cls)[0] == ["mna"]
    gold = {**{f"a{k}": g("mna") for k in range(3)}, **{f"b{k}": g("litigation") for k in range(3)}}
    pred = {k: p(v["event_type"]) for k, v in gold.items()}
    _, g_cls, p_cls, _, _ = ev._arrays(gold, pred)
    assert ev.pool_classes(g_cls, p_cls)[0] == ["rare"] and ev.macro_f1(g_cls, p_cls) == 1.0


def test_bootstrap_is_deterministic_with_seed_zero_and_changes_with_another_seed():
    gold, pred = tiny()
    a, b = ev.bootstrap(gold, pred, n=400), ev.bootstrap(gold, pred, n=400)
    assert a == b and a["seed"] == 0 and a["resamples"] == 400
    assert ev.bootstrap(gold, pred, n=400, seed=1) != a
    lo, hi = a["macro_f1"]
    assert lo <= ev.evaluate(gold, pred, n_boot=10)["macro_f1"] <= hi
    assert set(a["per_type_f1"]) == set(ev.CLASSES) and a["material_precision"][0] is not None


def test_bootstrap_default_is_ten_thousand_resamples_seed_zero():
    assert (ev.BOOTSTRAP_N, ev.BOOTSTRAP_SEED) == (10_000, 0)
    gold, pred = tiny()
    assert ev.evaluate(gold, pred)["intervals"]["resamples"] == 10_000


def test_material_precision_edge_cases():
    gold = {"a": g("order_win", "material"), "b": g("order_win", "minor"), "c": g("mna", "material"), "d": g(), "e": g("order_win", "transformative")}
    pred = {"a": p("order_win", "material"),            # right type, right magnitude: counts
            "b": p("order_win", "material"),            # type right, gold magnitude minor: does not count
            "c": p("order_win", "material"),            # magnitude right, wrong type: does not count
            "d": p("order_win", "transformative"),      # gold not an event
            "e": p("order_win", "transformative")}      # right
    assert ev.material_precision(gold, pred) == (2 / 5, 5)
    assert ev.material_precision(gold, {"a": p("order_win", "minor")}) == (None, 0)             # nothing predicted material: no figure, never 1.0
    assert ev.material_precision(gold, {}) == (None, 0)


def test_span_check_ninety_nine_of_a_hundred_fails_the_bar():
    gold = {f"i{k}": g("order_win") for k in range(100)}
    pred = {f"i{k}": p("order_win") for k in range(100)}
    pred["i7"]["source_span"] = "order worth Rs 51 crore"
    rep = ev.evaluate(gold, pred, n_boot=20)
    assert rep["span_verbatim"] == 0.99 and rep["span_failures"] == ["i7"]
    assert ev.pass_bar(rep, [])["span_verbatim"] == "FAIL"
    pred["i7"]["source_span"] = "order worth"
    assert ev.evaluate(gold, pred, n_boot=20)["span_verbatim"] == 1.0


def test_the_pass_bar_is_per_criterion_and_a_missing_figure_fails():
    rep = {"macro_f1": 0.70, "material_precision": 0.80, "span_verbatim": 1.0}
    assert ev.pass_bar(rep, []) == {"macro_f1": "PASS", "material_precision": "PASS", "span_verbatim": "PASS", "invariance": "PASS", "overall": "PASS"}
    assert ev.pass_bar({**rep, "macro_f1": 0.699}, [])["overall"] == "FAIL"
    assert ev.pass_bar({**rep, "material_precision": 0.799}, [])["material_precision"] == "FAIL"
    assert ev.pass_bar(rep, [{"id": "x"}])["invariance"] == "FAIL"
    assert ev.pass_bar(rep, None)["invariance"] == "FAIL"                                          # not run is not passed
    assert ev.pass_bar({**rep, "material_precision": None}, [])["material_precision"] == "FAIL"
    assert ev.pass_bar({**rep, "macro_f1": float("nan")}, [])["macro_f1"] == "FAIL"


# --------------------------------------------------------------------------------------------------------------- files
GOLD_COLS = ["item_id", "is_event", "event_type", "polarity", "magnitude", "horizon", "source_span", "text"]


def synthetic_items(gold_path):
    """The item file of a made-up gold file: its ids and texts."""
    rows = [{"item_id": r["item_id"], "text": r.get("text", "")} for r in csv.DictReader(open(gold_path, newline="", encoding="utf-8-sig"))]
    path = Path(gold_path).with_name("synthetic_items.csv")
    write_csv(path, ["item_id", "text"], rows)
    return path


def synthetic_split(gold_path):
    """A locked split whose test ids are this gold file's, for scoring made-up items as role `test`."""
    import hashlib
    ids = {r["item_id"] for r in csv.DictReader(open(gold_path, newline="", encoding="utf-8-sig"))}
    sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()      # noqa: E731
    return {"test": ids, "tune": set(), "hashes": {"gold_test": sha(gold_path), "items": sha(synthetic_items(gold_path))}, "sha256": "synthetic"}


def synthetic_ledger(gold_path, pred_path=None, status=None, input_sha="synthetic"):
    """The extraction run's ledger for these gold ids: `event` for a predicted id, else `non_event`, unless `status` says otherwise."""
    import json
    ids = [r["item_id"] for r in csv.DictReader(open(gold_path, newline="", encoding="utf-8-sig"))]
    pred = set()
    if pred_path is not None and Path(pred_path).exists():
        pred = {r["seq_id"] for r in csv.DictReader(open(pred_path, newline="", encoding="utf-8-sig"))}
    path = Path(gold_path).with_name("ledger.jsonl")
    run = {"input_sha256": input_sha, "template_sha256": "t", "settings_sha256": "s", "model": {"id": "m", "revision": "r"}}
    path.with_name("run.json").write_text(json.dumps(run), encoding="utf-8")
    path.with_name("test_runs.jsonl").write_text(json.dumps({"run": path.parent.name, "input_sha256": input_sha, "template_sha256": "t",
                                                             "settings_sha256": "s", "model_id": "m", "model_revision": "r"}) + "\n", encoding="utf-8")
    path.with_name("invariance.json").write_text(json.dumps({"model_id": "m", "model_revision": "r", "template_sha256": "t", "settings_sha256": "s",
                                                             "fixtures": 7, "statuses": {"non_event": 28}, "changes": []}), encoding="utf-8")
    path.write_text("".join(json.dumps({"id": i, "status": (status or {}).get(i, "event" if i in pred else "non_event")}) + "\n" for i in ids), encoding="utf-8")
    return str(path)


def synthetic_run(gold_path, pred_path=None, out=True, **kw):
    """What a role-test run needs besides the labels: the ledger (with its run records beside it), the invariance file and a new report path."""
    import hashlib
    items = synthetic_items(gold_path)
    ledger = synthetic_ledger(gold_path, pred_path, input_sha=hashlib.sha256(items.read_bytes()).hexdigest(), **kw)
    if pred_path is not None and Path(pred_path).exists():                  # the run's own table: a test run scores only its bytes
        Path(ledger).with_name("events.parquet").write_bytes(Path(pred_path).read_bytes())
    args = ["--items", str(items), "--ledger", ledger, "--invariance", str(Path(ledger).with_name("invariance.json"))]
    if out:
        k = 0
        while Path(gold_path).with_name(f"report{k}.json").exists():
            k += 1
        args += ["--out", str(Path(gold_path).with_name(f"report{k}.json"))]
    return args


def write_csv(path, cols, rows):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def gold_rows(gold):
    return [{"item_id": i, **r} for i, r in gold.items()]


def test_input_refusals(tmp_path):
    gold, pred = tiny()
    gp = tmp_path / "gold.csv"
    write_csv(gp, GOLD_COLS, gold_rows(gold))
    loaded = ev.load_gold(gp)
    assert len(loaded) == 15
    pp = tmp_path / "pred.csv"
    write_csv(pp, ["seq_id", *ev.FIELDS, "source_span"], [{"seq_id": i, **r} for i, r in pred.items()])
    assert set(ev.load_predictions(pp, set(loaded))) == set(pred)
    write_csv(pp, ["seq_id", *ev.FIELDS, "source_span"], [{"seq_id": "ghost", **p("mna")}])
    with pytest.raises(ev.EvalRefused, match="not in the gold"):
        ev.load_predictions(pp, set(loaded))
    write_csv(pp, ["seq_id", *ev.FIELDS, "source_span"], [{"seq_id": "o0", **p("mna")}, {"seq_id": "o0", **p("mna")}])
    with pytest.raises(ev.EvalRefused, match="duplicate"):
        ev.load_predictions(pp, set(loaded))
    write_csv(pp, ["seq_id", *ev.FIELDS, "source_span"], [{"seq_id": "o0", **p("order_award")}])
    with pytest.raises(ev.EvalRefused, match="outside the schema"):
        ev.load_predictions(pp, set(loaded))
    rows = gold_rows(gold)
    write_csv(gp, GOLD_COLS, rows + [rows[0]])
    with pytest.raises(ev.EvalRefused, match="duplicate"):
        ev.load_gold(gp)
    bad = [dict(rows[0], magnitude="huge")]
    write_csv(gp, GOLD_COLS, bad)
    with pytest.raises(ev.EvalRefused, match="outside the schema"):
        ev.load_gold(gp)
    write_csv(gp, GOLD_COLS, [dict(rows[-1], is_event="no")])                                      # a non-event with fields
    with pytest.raises(ev.EvalRefused, match="non-event"):
        ev.load_gold(gp)


def test_l1_parquet_output_is_read_with_integer_polarity(tmp_path):
    gold = {"s1": g("order_win", pol="-1")}
    pq = tmp_path / "events.parquet"
    pd.DataFrame([{"seq_id": "s1", "event_type": "order_win", "polarity": -1, "magnitude": "material", "horizon": "short", "source_span": "order worth"}]).to_parquet(pq)
    assert ev.load_predictions(pq, set(gold))["s1"]["polarity"] == "-1"


# --------------------------------------------------------------------------------------------------------------- humans
LAB_COLS = ["item_id", "labeller", "is_event", "event_type", "polarity", "magnitude", "horizon", "source_span", "flag", "note", "labelled_at"]


def lab(i, who, et="order_win", mag="material", pol="1", hor="short", span="order worth", ev_="yes"):
    base = {"item_id": i, "labeller": who, "flag": "", "note": "", "labelled_at": "2026-12-16"}
    if ev_ == "no":
        return {**base, "is_event": "no", "event_type": "", "polarity": "", "magnitude": "", "horizon": "", "source_span": ""}
    return {**base, "is_event": "yes", "event_type": et, "polarity": pol, "magnitude": mag, "horizon": hor, "source_span": span}


def humans(tmp_path):
    a = [lab("d1", "AB"), lab("d2", "AB"), lab("d3", "AB", ev_="no"), lab("d4", "AB", et="mna"), lab("d5", "AB", mag="minor"), lab("d6", "AB"), lab("d7", "AB", ev_="no")]
    b = [lab("d1", "CD"), lab("d2", "CD", et="mna"), lab("d3", "CD", ev_="no"), lab("d4", "CD", et="mna"), lab("d5", "CD", mag="material"), lab("d6", "CD"), lab("d7", "CD")]
    write_csv(tmp_path / "AB.csv", LAB_COLS, a)
    write_csv(tmp_path / "CD.csv", LAB_COLS, b)
    return tmp_path / "AB.csv", tmp_path / "CD.csv"


PREDS = {"d1": p("order_win"), "d2": p("order_win"), "d4": p("mna"), "d5": p("order_win"), "d6": p("order_win")}


def test_human_kappa_equals_agreement_py_on_the_original_files_and_the_model_is_scored_against_the_first(tmp_path):
    ab, cd = humans(tmp_path)
    res = ev.human_agreement(ab, cd, PREDS)
    ref = agreement.report(ab, cd)
    for f in ("is_event", *ev.FIELDS):
        assert res["fields"][f]["human_kappa"] == ref[f]["kappa"] and res["fields"][f]["n"] == ref[f]["n"]
    assert res["items"] == 7
    swapped = ev.human_agreement(cd, ab, PREDS)                                                    # the first file is the gold
    assert res["fields"]["event_type"]["model_kappa"] != swapped["fields"]["event_type"]["model_kappa"]


def test_a_model_kappa_above_the_human_kappa_is_marked_within_noise(tmp_path):
    ab, cd = humans(tmp_path)
    res = ev.human_agreement(ab, cd, PREDS)
    assert res["fields"]["is_event"]["model_kappa"] > res["fields"]["is_event"]["human_kappa"]
    assert res["fields"]["is_event"]["note"] == "within noise"


def test_an_adjudication_file_is_refused_with_a_clear_message(tmp_path, capsys):
    gold, pred = tiny()
    gp, pp = tmp_path / "gold.csv", tmp_path / "pred.csv"
    write_csv(gp, GOLD_COLS, gold_rows(gold))
    write_csv(pp, ["seq_id", *ev.FIELDS, "source_span"], [{"seq_id": i, **r} for i, r in pred.items()])
    assert cli.main(["--gold", str(gp), "--pred", str(pp), "--role", "dev", "--adjudicated", str(gp)]) == 3
    assert "no adjudication" in capsys.readouterr().err


# --------------------------------------------------------------------------------------------------------------- invariance
def test_invariance_reports_a_planted_name_sensitive_extractor_and_passes_the_real_one():
    from llm import backend as bk
    from llm.extract import Extractor, SymbolMaster
    master = SymbolMaster(pd.read_csv(Path(__file__).parent / "fixtures" / "llm" / "symbol_master.csv", dtype=str))
    sessions = [d.date() for d in pd.bdate_range("2026-01-01", "2026-12-31")]
    items = [{"id": "X1", "symbol": "ALPHA", "isin": "INE000A01010", "name": "Alpha Industries Limited", "published_at": pd.Timestamp("2026-03-02 10:00+05:30").to_pydatetime(),
              "text": "Alpha Industries Limited has received an order worth Rs 50 crore."}]
    subs = [("BETAPH", "INE000B01011", "Beta Pharma Limited"), ("GAMMAMOT", "INE000C01012", "Gamma Motors Limited"), ("DELTAFD", "INE000D01013", "Delta Foods Limited")]
    good = Extractor(bk.FakeBackend(), master, sessions)
    assert ev.check_invariance(good.extract, items, subs) == []

    def leaky(item):                                           # an extractor that cheats: treats Alpha as material and anyone else as not an event
        res = good.extract(item)
        if "Alpha" not in item.text:
            from llm.extract import Result
            return Result("non_event")
        return res
    changes = ev.check_invariance(leaky, items, subs)
    assert len(changes) == 3 and {c["substitute"] for c in changes} == {s[2] for s in subs}


# --------------------------------------------------------------------------------------------------------------- locked test
def test_second_opening_of_a_test_file_is_flagged_and_logged(tmp_path):
    gold, pred = tiny()
    gp = tmp_path / "gold_test.csv"
    write_csv(gp, GOLD_COLS, gold_rows(gold))
    log = tmp_path / "log" / "test_openings.jsonl"
    said = []
    clock = lambda: datetime(2026, 12, 16, 3, 0, tzinfo=timezone.utc)      # noqa: E731
    assert ev.open_scored_file(gp, "test", log_path=log, commit="abc", model_id="m", clock=clock, say=said.append) == [] and said == []
    assert ev.open_scored_file(gp, "dev", log_path=log, say=said.append) == [] and said == []          # other roles are not logged
    again = ev.open_scored_file(gp, "test", log_path=log, commit="abc", model_id="m", clock=clock, say=said.append)
    assert len(again) == 1 and said and said[0].startswith("SECOND OPENING: verdict void")
    recs = [json.loads(l) for l in log.read_text().splitlines()]
    assert len(recs) == 2 and recs[0]["code_commit"] == "abc" and recs[0]["model_id"] == "m" and recs[0]["opened_at"]
    with pytest.raises(ev.EvalRefused):
        ev.open_scored_file(gp, "oops", log_path=log)


def test_the_cli_scores_exits_and_voids_a_second_test_opening(tmp_path, capsys):
    gold, pred = tiny()
    gp, pp, log = tmp_path / "gold.csv", tmp_path / "pred.csv", tmp_path / "t.jsonl"
    write_csv(gp, GOLD_COLS, gold_rows(gold))
    write_csv(pp, ["seq_id", *ev.FIELDS, "source_span"], [{"seq_id": i, **r} for i, r in pred.items()])
    args = ["--gold", str(gp), "--pred", str(pp), "--role", "test", "--bootstrap", "50", "--out", str(tmp_path / "r.json")]
    args += synthetic_run(gp, pp, out=False)
    assert cli.main(args, invariance_changes=[], log_path=log, split=synthetic_split(gp)) in (0, 1)
    rep = json.loads((tmp_path / "r.json").read_text())
    assert rep["macro_f1"] == pytest.approx((5 / 6 + 0.8) / 2) and rep["second_opening"] is False
    (tmp_path / "r.json").unlink()                                    # a stored test report is never overwritten (L4)
    assert cli.main(args, invariance_changes=[], log_path=log, split=synthetic_split(gp)) == 4
    assert "SECOND OPENING: verdict void" in capsys.readouterr().err
    assert cli.main(["--gold", str(gp), "--pred", str(tmp_path / "nope.csv"), "--role", "dev"]) == 3


def test_the_evaluator_never_names_the_labeling_folder():
    src = (Path(__file__).resolve().parents[1] / "llm" / "evaluate.py").read_text(encoding="utf-8")
    assert "LABELING_DIR" not in src and "data/labeling" not in src


# --------------------------------------------------------------------------------------------------------------- TESTER round 1 (L2-test.md)
def test_a_true_macro_f1_of_exactly_point_seven_passes_the_bar():
    # three classes, 10 gold each, 7 right and 3 sent to the next class in a cycle: every F1 is 7/10, the float mean is 0.6999999999999998
    classes = ["order_win", "mna", "litigation"]
    gold, pred, k = {}, {}, 0
    for ci, c in enumerate(classes):
        for j in range(10):
            gold[f"i{k}"] = g(c)
            pred[f"i{k}"] = p(c if j < 7 else classes[(ci + 1) % 3])
            k += 1
    rep = ev.evaluate(gold, pred, n_boot=20)
    assert rep["macro_f1"] < 0.70 and rep["macro_f1"] == pytest.approx(0.70)
    assert ev.pass_bar({**rep, "material_precision": 0.9, "span_verbatim": 1.0}, [])["macro_f1"] == "PASS"
    assert ev.pass_bar({**rep, "macro_f1": 0.6999}, [])["macro_f1"] == "FAIL"


def test_a_refused_run_does_not_use_up_the_test_opening(tmp_path):
    gold, pred = tiny()
    gp, pp, log = tmp_path / "gold.csv", tmp_path / "pred.csv", tmp_path / "t.jsonl"
    write_csv(gp, GOLD_COLS, gold_rows(gold))
    args = ["--gold", str(gp), "--pred", str(pp), "--role", "test", "--bootstrap", "20"]
    assert cli.main(args, log_path=log, split=synthetic_split(gp)) == 3 and not log.exists()                                 # no prediction file yet
    write_csv(pp, ["seq_id", *ev.FIELDS, "source_span"], [{"seq_id": i, **r} for i, r in pred.items()])
    args += synthetic_run(gp, pp)
    assert cli.main(args, invariance_changes=[], log_path=log, split=synthetic_split(gp)) in (0, 1)                          # the corrected run is the FIRST opening
    assert len(log.read_text().splitlines()) == 1


def test_a_disagreement_does_not_block(tmp_path):
    ab, cd = humans(tmp_path)                                                                       # d2, d5, d7 differ
    res = ev.human_agreement(ab, cd, {})
    assert res["items"] == 7 and res["fields"]["is_event"]["human_kappa"] is not None


def _world():
    from llm import backend as bk
    from llm.extract import Extractor, Result, SymbolMaster
    master = SymbolMaster(pd.read_csv(Path(__file__).parent / "fixtures" / "llm" / "symbol_master.csv", dtype=str))
    sessions = [d.date() for d in pd.bdate_range("2026-01-01", "2026-12-31")]
    when = pd.Timestamp("2026-03-02 10:00+05:30").to_pydatetime()
    subs = [("BETAPH", "INE000B01011", "Beta Pharma Limited"), ("GAMMAMOT", "INE000C01012", "Gamma Motors Limited"), ("DELTAFD", "INE000D01013", "Delta Foods Limited")]
    return Extractor(bk.FakeBackend(), master, sessions), Result, when, subs


def _it(text, when):
    return {"id": "X1", "symbol": "ALPHA", "isin": "INE000A01010", "name": "Alpha Industries Limited", "published_at": when, "text": text}


def test_invariance_substitutes_in_any_case_and_any_whitespace_and_the_isin_and_ticker():
    good, Result, when, subs = _world()
    leaky_name = lambda it: good.extract(it) if "alpha" in it.text.lower() else Result("non_event")                    # noqa: E731
    assert len(ev.check_invariance(leaky_name, [_it("ALPHA INDUSTRIES LIMITED has received an order worth Rs 50 crore.", when)], subs)) == 3
    assert len(ev.check_invariance(leaky_name, [_it("Alpha\nIndustries  Limited has received an order worth Rs 50 crore.", when)], subs)) == 3
    leaky_isin = lambda it: good.extract(it) if "INE000A01010" in it.text else Result("non_event")                    # noqa: E731
    assert len(ev.check_invariance(leaky_isin, [_it("Alpha Industries Limited (ISIN INE000A01010) has received an order worth Rs 50 crore.", when)], subs)) == 3
    leaky_symbol = lambda it: good.extract(it) if "ALPHA" in it.text else Result("non_event")                          # noqa: E731
    assert len(ev.check_invariance(leaky_symbol, [_it("Scrip ALPHA: Alpha Industries Limited has received an order worth Rs 50 crore.", when)], subs)) == 3
    assert ev.check_invariance(good.extract, [_it("Alpha Industries Limited (ISIN INE000A01010) has received an order worth Rs 50 crore.", when)], subs) == []


def test_invariance_reports_an_item_where_nothing_could_be_substituted():
    good, Result, when, subs = _world()
    ch = ev.check_invariance(good.extract, [_it("The company has received an order worth Rs 50 crore.", when)], subs)
    assert len(ch) == 3 and "found in the text" in ch[0]["got"]


def test_invariance_catches_a_leak_on_the_second_word_of_a_name_written_in_capitals():
    good, Result, when, subs = _world()
    leaky = lambda it: good.extract(it) if "industries" in it.text.lower() else Result("non_event")                    # noqa: E731
    assert len(ev.check_invariance(leaky, [_it("ALPHA INDUSTRIES LIMITED has received an order worth Rs 50 crore.", when)], subs)) == 3
