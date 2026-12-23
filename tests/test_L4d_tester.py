"""L4d, TESTER: the interval against a recomputation, unanswered items by gold answer, and --bootstrap 0. Synthetic items only."""
import json

import numpy as np
import pytest

from llm import evaluate as ev
from scripts import llm_evaluate
from tests.test_L4d import SPLIT, _files, _gold, _pred, world


def test_the_interval_equals_a_recomputation_from_the_same_draws():
    gold, pred = world()
    ids = ev._arrays(gold, pred)[0]
    right = np.array([(gold[i]["is_event"] == "yes") == (i in pred) for i in ids], float)
    w = np.random.default_rng(ev.BOOTSTRAP_SEED).multinomial(len(ids), np.full(len(ids), 1 / len(ids)), size=ev.BOOTSTRAP_N)
    values = w @ right / len(ids)
    report = ev.evaluate(gold, pred)
    assert report["event_accuracy"] == right.mean()
    assert report["intervals"]["event_accuracy"] == [np.percentile(values, 2.5), np.percentile(values, 97.5)]


def test_an_unanswered_item_is_right_only_when_gold_is_not_an_event():
    gold = {"a": _gold(True), "b": _gold(False)}
    assert ev.evaluate(gold, {}, n_boot=20)["event_accuracy"] == 0.5


@pytest.mark.parametrize("ledger_given", [True, False])
def test_bootstrap_zero_prints_no_interval(tmp_path, capsys, ledger_given):
    args, ledger = _files(tmp_path, *world())
    args[args.index("--bootstrap") + 1] = "0"
    llm_evaluate.main([*args, *(["--ledger", str(ledger)] if ledger_given else [])], split=SPLIT)
    line = next(x for x in capsys.readouterr().out.splitlines() if x.startswith("event or not:"))
    assert "(no interval)" in line and "n=40 items" in line
    assert json.loads((tmp_path / "out.json").read_text(encoding="utf-8"))["event_accuracy"] == 0.8


def test_the_interval_uses_the_evaluators_own_draws():
    gold, pred = world()
    ids = ev._arrays(gold, pred)[0]
    right = np.array([(gold[i]["is_event"] == "yes") == (i in pred) for i in ids], float)
    for seed in range(30):                                    # few resamples, many seeds: other draws would differ somewhere
        w = np.random.default_rng(seed).multinomial(len(ids), np.full(len(ids), 1 / len(ids)), size=37)
        values = w @ right / len(ids)
        assert ev.bootstrap(gold, pred, n=37, seed=seed)["event_accuracy"] == [np.percentile(values, 2.5), np.percentile(values, 97.5)]
