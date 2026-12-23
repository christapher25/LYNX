"""L4d: the owner's two additions to Amendment 1 (LLM_PREREG section 9): the accuracy of the event-or-not decision with its interval, and the rule on
rare types. Synthetic items only; no label file and no locked item is read."""
import csv
import json

import pytest

from llm import evaluate as ev
from scripts import llm_evaluate

COLS = ("item_id", "is_event", "event_type", "polarity", "magnitude", "horizon", "source_span", "text")


def _gold(event, kind="other", size="minor"):
    if not event:
        return {"is_event": "no", "event_type": "", "polarity": "", "magnitude": "", "horizon": "", "source_span": "", "text": "x"}
    return {"is_event": "yes", "event_type": kind, "polarity": "0", "magnitude": size, "horizon": "short", "source_span": "x", "text": "x"}


def _pred(kind="other", size="minor"):
    return {"event_type": kind, "polarity": "0", "magnitude": size, "horizon": "short", "source_span": "x"}


def world():
    """40 items: 20 non-events (5 wrongly called events), 20 events (3 missed). Event or not is right on 15 + 17 = 32."""
    gold, pred = {}, {}
    for i in range(20):
        gold[f"n{i:02}"] = _gold(False)
    for i in range(12):
        gold[f"o{i:02}"] = _gold(True, "other", "material" if i < 6 else "minor")
    for i in range(8):
        gold[f"m{i:02}"] = _gold(True, "management_change")
    for i in range(5):
        pred[f"n{i:02}"] = _pred()
    for i in range(9):
        pred[f"o{i:02}"] = _pred("other", "material" if i < 4 else "minor")
    for i in range(8):
        pred[f"m{i:02}"] = _pred("management_change" if i < 6 else "other")
    return gold, pred


def test_event_accuracy_counts_the_event_or_not_decision_only():
    gold, pred = world()
    report = ev.evaluate(gold, pred, n_boot=500)
    assert report["event_accuracy"] == 32 / 40                      # a wrong type on a gold event still counts as right here
    low, high = report["intervals"]["event_accuracy"]
    assert 0 <= low < 0.8 < high <= 1


def test_the_interval_is_over_the_same_resamples():
    gold, pred = world()
    a, b = ev.bootstrap(gold, pred, n=500), ev.bootstrap(gold, pred, n=500)
    assert a["event_accuracy"] == b["event_accuracy"] != ev.bootstrap(gold, pred, n=500, seed=1)["event_accuracy"]
    every = {i: _pred() for i, g in gold.items() if g["is_event"] == "yes"}
    assert ev.bootstrap(gold, every, n=500)["event_accuracy"] == [1.0, 1.0]


def test_the_other_intervals_are_bit_identical_to_those_before_this_change():
    gold, pred = world()
    got = ev.bootstrap(gold, pred, n=500)
    assert got["macro_f1"] == [0.6217104341736694, 0.8793167554399438]
    assert got["material_precision"] == [1.0, 1.0]
    assert {k: got["per_type_f1"][k] for k in ("management_change", "other", "not_event")} == {
        "management_change": [0.6, 1.0], "other": [0.4079166666666667, 0.820989304812834], "not_event": [0.6451612903225806, 0.913695652173913]}


@pytest.mark.parametrize("flip", [False, True])
def test_it_changes_no_verdict_even_at_zero(flip):
    gold, pred = world()
    if flip:                                                        # every event-or-not decision wrong
        pred = {i: _pred() for i, g in gold.items() if g["is_event"] == "no"}
    report = ev.evaluate(gold, pred, n_boot=50)
    assert report["event_accuracy"] == (0.0 if flip else 0.8)
    without = {k: v for k, v in report.items() if k != "event_accuracy"}
    for value in (0.0, 1.0):
        assert ev.pass_bar(report | {"event_accuracy": value}, []) == ev.pass_bar(without, [])


def _files(tmp_path, gold, pred, dropped=()):
    g, p, ledger = tmp_path / "gold.csv", tmp_path / "pred.csv", tmp_path / "ledger.jsonl"
    with open(g, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, COLS)
        w.writeheader()
        w.writerows({"item_id": i, **row} for i, row in gold.items())
    with open(p, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, ("seq_id", "event_type", "polarity", "magnitude", "horizon", "source_span"))
        w.writeheader()
        w.writerows({"seq_id": i, **row} for i, row in pred.items())
    status = lambda i: "event" if i in pred else "dropped" if i in dropped else "non_event"      # noqa: E731
    ledger.write_text("".join(json.dumps({"id": i, "status": status(i)}) + "\n" for i in gold), encoding="utf-8")
    return ["--gold", str(g), "--pred", str(p), "--role", "dev", "--bootstrap", "200", "--out", str(tmp_path / "out.json")], ledger


SPLIT = {"test": set(), "tune": set(), "hashes": {}, "sha256": "synthetic"}


def test_the_report_shows_it_beside_the_pass_bar_with_the_counts_and_the_owners_rule(tmp_path, capsys):
    gold, pred = world()
    args, ledger = _files(tmp_path, gold, pred, dropped=("n07", "o10", "o11"))
    llm_evaluate.main([*args, "--ledger", str(ledger)], split=SPLIT)
    lines = capsys.readouterr().out.splitlines()
    bar = next(k for k, line in enumerate(lines) if "bar {" in line)
    assert lines[bar + 1].startswith("event or not: accuracy 0.800 (95% ")
    assert "n=40 items; 3 unanswered, read as not an event" in lines[bar + 1] and "not part of the pass bar" in lines[bar + 1]
    rule = next(line for line in lines if "never becomes a separate feature" in line)
    assert "fewer than 5 test items" in rule and "only enter pooled" in rule
    out = json.loads((tmp_path / "out.json").read_text(encoding="utf-8"))
    assert out["event_accuracy"] == 0.8 and len(out["intervals"]["event_accuracy"]) == 2
    assert "never becomes a separate feature" in out["event_type_rule"]


def test_without_a_ledger_the_unanswered_count_is_stated_as_unknown(tmp_path, capsys):
    args, _ = _files(tmp_path, *world())
    llm_evaluate.main(args, split=SPLIT)
    assert "unanswered count unknown (no --ledger)" in capsys.readouterr().out
