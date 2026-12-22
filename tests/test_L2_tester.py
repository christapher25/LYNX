"""L2 TESTER: edge cases for the evaluator. Synthetic only, tmp_path only; never opens data/labeling. Strict xfail = open defect (DEV removes the mark)."""
from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import tests.test_llm_eval as D
from llm import evaluate as ev
from scripts import llm_evaluate as cli

DEFECT = lambda why: pytest.mark.xfail(strict=True, reason=why)   # flips to a failure when DEV fixes it: then remove the mark
g, p, tiny = D.g, D.p, D.tiny


def _files(tmp_path, gold, pred, gname="gold.csv"):
    gp, pp = tmp_path / gname, tmp_path / "pred.csv"
    D.write_csv(gp, D.GOLD_COLS, D.gold_rows(gold))
    D.write_csv(pp, ["seq_id", *ev.FIELDS, "source_span"], [{"seq_id": i, **r} for i, r in pred.items()])
    return gp, pp


# ---- scoring by hand -----------------------------------------------------------------------------------------------------------------
def test_two_small_classes_pool_into_rare_and_a_wrong_small_type_inside_the_pool_counts_as_right():
    gold = {**{f"a{k}": g("order_win") for k in range(5)}, **{f"m{k}": g("mna") for k in range(3)}, **{f"d{k}": g("litigation") for k in range(3)}}
    pred = {**{f"a{k}": p("order_win") for k in range(5)}, **{f"m{k}": p("litigation") for k in range(3)}, **{f"d{k}": p("litigation") for k in range(3)}}
    _, g_cls, p_cls, _, _ = ev._arrays(gold, pred)
    kept, excluded, _, _ = ev.pool_classes(g_cls, p_cls)
    assert kept == ["order_win", "rare"] and excluded["mna"] == 3 and excluded["litigation"] == 3
    assert ev.macro_f1(g_cls, p_cls) == pytest.approx(1.0)                      # mna read as litigation is a hit inside `rare` (by design, DEV note 1)
    assert ev.per_type(g_cls, p_cls)["mna"]["recall"] == 0.0                    # the per-type table still shows the miss


def test_all_non_events_and_no_predictions_gives_a_finite_macro_and_a_failed_bar():
    gold = {f"n{k}": g() for k in range(6)}
    rep = ev.evaluate(gold, {}, n_boot=50)
    assert rep["macro_f1"] == 1.0 and rep["macro_classes"] == ["not_event"]
    bar = ev.pass_bar(rep, [])
    assert bar["material_precision"] == "FAIL" and bar["span_verbatim"] == "FAIL" and bar["overall"] == "FAIL"


def test_too_few_items_for_any_class_gives_nan_and_the_cli_does_not_crash(tmp_path, capsys):
    gold = {"a": g("mna"), "b": g()}
    gp, pp = _files(tmp_path, gold, {"a": p("mna")})
    assert np.isnan(ev.evaluate(gold, {"a": p("mna")}, n_boot=20)["macro_f1"])
    assert cli.main(["--gold", str(gp), "--pred", str(pp), "--role", "dev", "--bootstrap", "20"], invariance_changes=[]) == 1


def test_an_empty_prediction_file_scores_everything_as_not_event(tmp_path):
    gold, _ = tiny()
    gp, pp = _files(tmp_path, gold, {})
    assert ev.load_predictions(pp, set(gold)) == {}
    pp.write_bytes(b"")                                                          # a zero-byte file too
    assert ev.load_predictions(pp, set(gold)) == {}
    rep = ev.evaluate(ev.load_gold(gp), {}, n_boot=20)
    assert rep["per_type"]["order_win"]["recall"] == 0.0 and rep["material_precision"] is None


def test_a_prediction_on_a_gold_non_event_is_a_false_positive_and_never_a_material_hit():
    gold = {"n": g(), "e": g("mna")}
    pred = {"n": p("mna"), "e": p("mna")}
    mp, n = ev.material_precision(gold, pred)
    assert (mp, n) == (0.5, 2)


def test_polarity_spellings_agree_between_gold_and_predictions(tmp_path):
    assert {ev._norm_pol(x) for x in ("1", "1.0", 1, 1.0, "+")} == {"1"}
    assert {ev._norm_pol(x) for x in ("-1", "-1.0", -1, "-")} == {"-1"}
    assert ev._norm_pol("0.0") == "0" and ev._norm_pol(None) == "" and ev._norm_pol(float("nan")) in ("", "nan")


def test_gold_file_with_bom_crlf_and_parquet_nulls_loads(tmp_path):
    gold = {"a": g("mna", pol="-1"), "b": g()}
    gp = tmp_path / "gold.csv"
    D.write_csv(gp, D.GOLD_COLS, D.gold_rows(gold))
    raw = gp.read_bytes()
    gp.write_bytes(b"\xef\xbb\xbf" + raw.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    assert set(ev.load_gold(gp)) == {"a", "b"}
    pq = tmp_path / "gold.parquet"
    pd.DataFrame([{"item_id": "a", "is_event": "yes", "event_type": "mna", "polarity": -1, "magnitude": "material", "horizon": "short", "source_span": "order worth", "text": D.TEXT},
                  {"item_id": "b", "is_event": "no", "event_type": None, "polarity": None, "magnitude": None, "horizon": None, "source_span": None, "text": D.TEXT}]).to_parquet(pq)
    assert ev.load_gold(pq)["b"]["event_type"] == "" and ev.load_gold(pq)["a"]["polarity"] == "-1"


def test_gold_without_a_text_column_fails_the_span_bar_instead_of_passing_it(tmp_path):
    gold = {"a": {k: v for k, v in g("mna").items() if k != "text"}}
    gp = tmp_path / "gold.csv"
    D.write_csv(gp, [c for c in D.GOLD_COLS if c != "text"], D.gold_rows(gold))
    loaded = ev.load_gold(gp)
    sv, bad = ev.span_verbatim({"a": p("mna")}, loaded)
    assert sv == 0.0 and bad == ["a"]


def test_bar_boundaries_and_the_float_edge_below_them():
    rep = {"macro_f1": 0.70, "material_precision": 0.80, "span_verbatim": 1.0}
    assert ev.pass_bar({**rep, "macro_f1": 0.6999999}, [])["macro_f1"] == "FAIL"
    assert ev.pass_bar({**rep, "span_verbatim": 0.9999999}, [])["span_verbatim"] == "FAIL"
    assert ev.pass_bar({**rep, "span_verbatim": 1.0}, [])["span_verbatim"] == "PASS"


def _three_class_cycle():
    """Three classes of 10 gold items each, each class F1 exactly 7/10 (tp 7, fp 3, fn 3): the true macro-F1 is exactly 0.70."""
    gold, pred, order = {}, {}, ["order_win", "mna", "litigation"]
    for c, t in enumerate(order):
        for k in range(10):
            gold[f"{t}{k}"] = g(t)
            pred[f"{t}{k}"] = p(t if k < 7 else order[(c + 1) % 3])
    return gold, pred


def test_a_true_macro_f1_of_exactly_point_seven_passes_the_bar():
    gold, pred = _three_class_cycle()
    rep = ev.evaluate(gold, pred, n_boot=20)
    assert rep["macro_f1"] == pytest.approx(0.70, abs=1e-12)
    assert ev.pass_bar({**rep, "material_precision": 1.0, "span_verbatim": 1.0}, [])["macro_f1"] == "PASS"


# ---- bootstrap ---------------------------------------------------------------------------------------------------------------------------
def test_the_interval_brackets_the_point_estimate_and_is_reproducible():
    gold, pred = {}, {}
    rng = np.random.default_rng(3)
    for k in range(200):
        t = ["order_win", "mna", "litigation"][k % 3]
        gold[f"i{k}"] = g(t)
        pred[f"i{k}"] = p(t if rng.random() < 0.8 else "mna")
    a, b = ev.evaluate(gold, pred, n_boot=2000), ev.evaluate(gold, pred, n_boot=2000)
    lo, hi = a["intervals"]["macro_f1"]
    assert lo <= a["macro_f1"] <= hi and a["intervals"] == b["intervals"]
    lo, hi = a["intervals"]["material_precision"]
    assert lo <= a["material_precision"] <= hi


def test_an_absent_type_has_a_zero_interval_and_no_material_prediction_gives_none():
    gold = {f"a{k}": g("order_win") for k in range(6)}
    r = ev.bootstrap(gold, {}, n=200)
    assert r["per_type_f1"]["mna"] == [0.0, 0.0] and r["material_precision"] == [None, None]


def test_bootstrap_with_zero_resamples_and_one_item_does_not_crash(tmp_path):
    gold, pred = tiny()
    gp, pp = _files(tmp_path, gold, pred)
    assert cli.main(["--gold", str(gp), "--pred", str(pp), "--role", "dev", "--bootstrap", "0"], invariance_changes=[]) in (0, 1)
    assert ev.bootstrap({"a": g("mna")}, {"a": p("mna")}, n=50)["resamples"] == 50


# ---- the locked test file -----------------------------------------------------------------------------------------------------------------
def test_a_copy_of_the_test_file_under_another_name_is_still_a_second_opening(tmp_path):
    gold, _ = tiny()
    gp = tmp_path / "gold_test.csv"
    D.write_csv(gp, D.GOLD_COLS, D.gold_rows(gold))
    log = tmp_path / "l.jsonl"
    ev.open_scored_file(gp, "test", log_path=log, say=lambda m: None)
    shutil.copy(gp, tmp_path / "renamed.csv")
    said = []
    assert len(ev.open_scored_file(tmp_path / "renamed.csv", "test", log_path=log, say=said.append)) == 1 and said


def test_a_corrupt_or_truncated_log_line_does_not_hide_an_earlier_opening_or_crash(tmp_path):
    gold, _ = tiny()
    gp = tmp_path / "gold_test.csv"
    D.write_csv(gp, D.GOLD_COLS, D.gold_rows(gold))
    log = tmp_path / "l.jsonl"
    ev.open_scored_file(gp, "test", log_path=log, say=lambda m: None)
    log.write_text("garbage\n" + log.read_text() + '{"path": "tru', encoding="utf-8")
    assert len(ev.open_scored_file(gp, "test", log_path=log, say=lambda m: None)) == 1


def test_a_refused_run_does_not_use_up_the_test_opening(tmp_path):
    gold, pred = tiny()
    gp, pp = _files(tmp_path, gold, pred, "gold_test.csv")
    log = tmp_path / "t.jsonl"
    assert cli.main(["--gold", str(gp), "--pred", str(tmp_path / "typo.csv"), "--role", "test", "--bootstrap", "20", "--ledger", D.synthetic_ledger(gp, pp)], invariance_changes=[], log_path=log, split=D.synthetic_split(gp)) == 3
    assert cli.main(["--gold", str(gp), "--pred", str(pp), "--role", "test", "--bootstrap", "20", "--ledger", D.synthetic_ledger(gp, pp)], invariance_changes=[], log_path=log, split=D.synthetic_split(gp)) != 4


def test_the_cli_alone_can_never_pass_because_invariance_is_not_run_info(tmp_path):
    gold, pred = tiny()
    gp, pp = _files(tmp_path, gold, pred)
    assert cli.main(["--gold", str(gp), "--pred", str(pp), "--role", "dev", "--bootstrap", "20"]) == 1          # invariance None: FAIL by design (DEV note 6)


def test_the_same_test_file_scored_as_dev_leaves_no_log_info(tmp_path):
    gold, pred = tiny()
    gp, pp = _files(tmp_path, gold, pred, "gold_test.csv")
    log = tmp_path / "t.jsonl"
    cli.main(["--gold", str(gp), "--pred", str(pp), "--role", "dev", "--bootstrap", "20"], invariance_changes=[], log_path=log)
    cli.main(["--gold", str(gp), "--pred", str(pp), "--role", "dev", "--bootstrap", "20"], invariance_changes=[], log_path=log)
    assert not log.exists()                                                    # nothing stops the real test file being scored as dev; the role is the operator's word


# ---- human ceiling -----------------------------------------------------------------------------------------------------------------------
def test_a_disagreement_is_reported_and_never_blocks(tmp_path):
    ab, cd = D.humans(tmp_path)                                                # d2, d5, d7 disagree
    res = ev.human_agreement(ab, cd, {})
    assert res["items"] == 7 and res["below_0.6"]


def test_the_gold_label_is_the_first_file_where_the_second_differs(tmp_path):
    ab, cd = D.humans(tmp_path)                                                # d2: order_win in the first file, mna in the second
    preds = {"d2": p("order_win")}
    first, second = ev.human_agreement(ab, cd, preds), ev.human_agreement(cd, ab, preds)
    assert first["fields"]["event_type"]["model_n"] == 1 and second["fields"]["event_type"]["model_n"] == 1
    assert ev._labels(ab)["d2"]["event_type"] == "order_win" and ev.load_gold(ab)["d2"]["event_type"] == "order_win"


def test_kappa_is_over_the_items_both_original_files_hold(tmp_path):
    ab, cd = D.humans(tmp_path)
    rows = [r for r in (tmp_path / "CD.csv").read_text().splitlines() if not r.startswith("d6,")]
    (tmp_path / "CD.csv").write_text("\n".join(rows) + "\n")
    assert ev.human_agreement(ab, cd, {})["items"] == 6


# ---- invariance --------------------------------------------------------------------------------------------------------------------------
def _world():
    from llm import backend as bk
    from llm.extract import Extractor, Item, Result, SymbolMaster
    master = SymbolMaster(pd.read_csv(Path(D.__file__).parent / "fixtures" / "llm" / "symbol_master.csv", dtype=str))
    sessions = [d.date() for d in pd.bdate_range("2026-01-01", "2026-12-31")]
    good = Extractor(bk.FakeBackend(), master, sessions)
    when = pd.Timestamp("2026-03-02 10:00+05:30").to_pydatetime()
    subs = [("BETAPH", "INE000B01011", "Beta Pharma Limited"), ("GAMMAMOT", "INE000C01012", "Gamma Motors Limited"), ("DELTAFD", "INE000D01013", "Delta Foods Limited")]
    return good, Result, when, subs


def _item(text, when):
    return {"id": "X1", "symbol": "ALPHA", "isin": "INE000A01010", "name": "Alpha Industries Limited", "published_at": when, "text": text}


def test_invariance_catches_an_extractor_that_keys_on_the_name_written_in_capitals():
    good, Result, when, subs = _world()

    def leaky(item):
        return good.extract(item) if "alpha" in item.text.lower() else Result("non_event")
    items = [_item("ALPHA INDUSTRIES LIMITED has received an order worth Rs 50 crore.", when)]
    assert len(ev.check_invariance(leaky, items, subs)) == 3


def test_invariance_catches_an_extractor_that_keys_on_the_isin_in_the_text():
    good, Result, when, subs = _world()

    def leaky(item):
        return good.extract(item) if "INE000A01010" in item.text else Result("non_event")
    items = [_item("Alpha Industries Limited (ISIN INE000A01010) has received an order worth Rs 50 crore.", when)]
    assert len(ev.check_invariance(leaky, items, subs)) == 3


def test_invariance_flags_a_refusal_that_appears_only_for_a_substitute():
    good, Result, when, subs = _world()

    def refuses_gamma(item):
        return Result("refused", "x") if "Gamma" in item.text else good.extract(item)
    ch = ev.check_invariance(refuses_gamma, [_item("Alpha Industries Limited has received an order worth Rs 50 crore.", when)], subs)
    assert [c["substitute"] for c in ch] == ["Gamma Motors Limited"]


def test_invariance_of_no_items_is_an_empty_list_and_does_not_hide_a_planted_leak_in_a_later_item():
    good, Result, when, subs = _world()
    assert ev.check_invariance(good.extract, [], subs) == []
    leaky = lambda item: good.extract(item) if "Alpha" in item.text else Result("non_event")           # noqa: E731
    items = [_item("Alpha Industries Limited has received an order worth Rs 50 crore.", when), dict(_item("Alpha Industries Limited has received an order worth Rs 9 crore.", when), id="X2")]
    assert {c["id"] for c in ev.check_invariance(leaky, items, subs)} == {"X1", "X2"}


# ---- added after the mutant run ----------------------------------------------------------------------------------------------------------
def test_an_empty_predicted_span_fails_the_verbatim_check():
    sv, bad = ev.span_verbatim({"a": p("mna", span="")}, {"a": g("mna")})
    assert sv == 0.0 and bad == ["a"]


def test_invariance_flags_a_refusal_that_replaces_a_non_event():
    good, Result, when, subs = _world()
    text = "The board meeting is scheduled for next week to consider routine matters."
    refuses_gamma = lambda item: Result("refused", "x") if "Gamma" in item.text else good.extract(item)      # noqa: E731
    ch = ev.check_invariance(refuses_gamma, [_item(text.replace("The board", "The Alpha Industries Limited board"), when)], subs)
    assert [c["substitute"] for c in ch] == ["Gamma Motors Limited"]


def test_the_bootstrap_interval_equals_an_independent_resampling_with_the_same_generator():
    gold, pred = {}, {}
    rng = np.random.default_rng(1)
    for k in range(120):
        t = ["order_win", "mna"][k % 2]
        gold[f"i{k:03d}"] = g(t)
        pred[f"i{k:03d}"] = p(t if rng.random() < 0.75 else ["order_win", "mna"][(k + 1) % 2])
    got = ev.bootstrap(gold, pred, n=300, seed=0)["macro_f1"]
    ids = sorted(gold)
    r = np.random.default_rng(0)
    w = r.multinomial(len(ids), np.full(len(ids), 1 / len(ids)), size=300)
    vals = []
    for row in w:
        pick = np.repeat(np.arange(len(ids)), row)
        gc = [gold[ids[i]]["event_type"] for i in pick]
        pc = [pred[ids[i]]["event_type"] for i in pick]
        vals.append(ev.macro_f1(gc, pc))
    assert got == pytest.approx([np.percentile(vals, 2.5), np.percentile(vals, 97.5)], abs=1e-9)


# ---- round 1 -----------------------------------------------------------------------------------------------------------------------------
def test_the_swap_is_whole_word_and_case_insensitive_and_counts_its_replacements():
    out, n = ev._swap("ALPHA INDUSTRIES\nLIMITED (INE000A01010) said alpha is fine; alphabet stays", ("Alpha Industries Limited", "ALPHA", "INE000A01010"), ("Beta Pharma Limited", "BETAPH", "INE000B01011"))
    assert n == 3 and "alphabet" in out and "INE000B01011" in out and "Beta Pharma Limited" in out and "BETAPH is fine" in out


def test_a_replacement_containing_backslashes_or_group_syntax_is_inserted_literally():
    out, n = ev._swap("Alpha Industries Limited", ("Alpha Industries Limited", "", ""), (r"B\1 & \g<0> Ltd", "", ""))
    assert out == r"B\1 & \g<0> Ltd" and n == 1


def test_an_item_whose_text_has_nothing_to_substitute_is_reported_not_passed():
    good, Result, when, subs = _world()
    ch = ev.check_invariance(good.extract, [_item("The board met on Monday to consider routine business.", when)], subs)
    assert len(ch) == 3 and "found in the text" in ch[0]["got"]


def test_the_bar_rounds_to_nine_places_only_so_a_real_shortfall_still_fails():
    rep = {"material_precision": 1.0, "span_verbatim": 1.0}
    assert ev.pass_bar({**rep, "macro_f1": 0.69999}, [])["macro_f1"] == "FAIL"
    assert ev.pass_bar({**rep, "macro_f1": 0.6999999999999998}, [])["macro_f1"] == "PASS"
    assert ev.pass_bar({**rep, "macro_f1": 0.9, "span_verbatim": 0.99999}, [])["span_verbatim"] == "FAIL"


def test_an_agreeing_item_and_a_differing_item_are_both_counted(tmp_path):
    ab, cd = D.humans(tmp_path)
    res = ev.human_agreement(ab, cd, {})
    assert res["fields"]["is_event"]["n"] == 7


def test_a_refused_pred_file_leaves_no_log_but_a_scored_run_still_logs_exactly_once(tmp_path):
    gold, pred = D.tiny()
    gp, pp = _files(tmp_path, gold, pred, "gold_test.csv")
    log = tmp_path / "t.jsonl"
    cli.main(["--gold", str(gp), "--pred", str(tmp_path / "typo.csv"), "--role", "test", "--bootstrap", "20", "--ledger", D.synthetic_ledger(gp, pp)], invariance_changes=[], log_path=log, split=D.synthetic_split(gp))
    assert not log.exists()
    cli.main(["--gold", str(gp), "--pred", str(pp), "--role", "test", "--bootstrap", "20", "--ledger", D.synthetic_ledger(gp, pp)], invariance_changes=[], log_path=log, split=D.synthetic_split(gp))
    assert len(log.read_text().splitlines()) == 1


@DEFECT("TESTER F5: the swap needs the exact full name, so an announcement that writes the company as 'Alpha Industries Ltd' or 'Alpha Industries' (very common) "
        "only has the ticker-like word swapped and keeps 'Industries' (and 'Ltd'), so an extractor keyed on the rest of the name is reported invariant. Fix: also "
        "swap the name with its suffix removed and the common suffix spellings (Ltd, Ltd., Limited), and every leading run of the name's words")
def test_invariance_catches_a_leak_through_an_abbreviated_company_name():
    good, Result, when, subs = _world()
    leaky = lambda item: good.extract(item) if "Industries" in item.text else Result("non_event")       # noqa: E731
    items = [_item("Alpha Industries Ltd has received an order worth Rs 50 crore.", when)]
    assert len(ev.check_invariance(leaky, items, subs)) == 3


@DEFECT("TESTER F6: a negative --bootstrap passes argparse, the gold and prediction files load, the test opening is LOGGED, and then the resampling raises: a traceback "
        "after the one allowed opening was used up. Fix: validate --bootstrap >= 1 (argparse type) before anything is read")
def test_a_bad_bootstrap_count_cannot_use_up_the_test_opening(tmp_path):
    gold, pred = D.tiny()
    gp, pp = _files(tmp_path, gold, pred, "gold_test.csv")
    log = tmp_path / "t.jsonl"
    try:
        cli.main(["--gold", str(gp), "--pred", str(pp), "--role", "test", "--bootstrap", "-5", "--ledger", D.synthetic_ledger(gp, pp)], invariance_changes=[], log_path=log, split=D.synthetic_split(gp))
    except BaseException:
        pass
    assert not log.exists()
