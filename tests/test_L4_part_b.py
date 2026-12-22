"""L4 Part B: 1,024 / 256, the chat wrapper in the budget, a cut answer has its own status, and the development runner on the 20 tune items only.
Synthetic files only; no model."""
import hashlib
import inspect
import json
import re
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

import tests.test_llm_eval as D
from llm import backend as bk
from llm import prompt as pm
from llm.extract import Extractor, Item, SymbolMaster
from scripts import llm_prompt_dev as dev

MASTER = SymbolMaster(pd.read_csv(Path(__file__).parent / "fixtures" / "llm" / "symbol_master.csv", dtype=str))
SESSIONS = [d.date() for d in pd.bdate_range("2026-01-01", "2026-12-31")]
ORDER = "Alpha Industries Limited has received an order worth Rs 50 crore."
ITEM = Item("X1", "ALPHA", "INE000A01010", pd.Timestamp("2026-03-02 10:00+05:30").to_pydatetime(), ORDER)


def test_the_budget_is_1024_in_all_with_256_for_the_answer_and_12_for_the_chat_wrapper():
    assert (pm.MAX_TOKENS, pm.ANSWER_TOKENS, pm.CHAT_TOKENS) == (1024, 256, 12)
    words = lambda t: len(t.split())                                                      # one word one token
    p = pm.build_prompt("A", " ".join(["word"] * 2000), words)
    assert words(p.text) + pm.ANSWER_TOKENS + pm.CHAT_TOKENS == pm.MAX_TOKENS and p.truncated


def test_the_backend_answer_limit_is_the_prompt_constant_with_no_second_literal():
    assert inspect.signature(bk.TransformersBackend.__init__).parameters["max_new_tokens"].default is None
    src = inspect.getsource(bk.TransformersBackend)
    assert "max_new_tokens or ANSWER_TOKENS" in src and not re.search(r"max_new_tokens[^=\n]*=\s*\d", src)


def test_training_keeps_its_own_budget():
    from llm import train_qlora as tq
    assert tq.CONFIG.max_seq == 512 and pm.TRAIN_ANSWER_TOKENS == 64
    src = inspect.getsource(tq.build_examples)
    assert "max_tokens=cfg.max_seq, answer_tokens=prompt_mod.TRAIN_ANSWER_TOKENS, chat_tokens=0" in src


class Cut(bk.ScriptedBackend):
    last_cut = True


@pytest.mark.parametrize("answer", ['{"is_event": true, "event_type": "ord', '{"is_event": false}'])
def test_an_answer_that_stops_at_the_limit_is_answer_cut_not_a_schema_refusal(answer):
    r = Extractor(Cut(answer), MASTER, SESSIONS).extract(ITEM)
    assert r.status == "answer_cut" and r.row is None and r.reason
    assert Extractor(bk.ScriptedBackend('{"is_event": true, "event_type": "ord'), MASTER, SESSIONS).extract(ITEM).status == "refused"


def test_the_batch_job_counts_a_cut_answer(tmp_path, capsys):
    from scripts import llm_extract as job
    pd.DataFrame([{"id": "X1", "symbol": "ALPHA", "isin": "INE000A01010", "published_at": "2026-03-02 10:00+05:30", "text": ORDER}]).to_csv(tmp_path / "in.csv", index=False)
    rc = job.main(["--input", str(tmp_path / "in.csv"), "--symbol-master", str(Path(__file__).parent / "fixtures" / "llm" / "symbol_master.csv"),
                   "--out-root", str(tmp_path / "out"), "--dry-run"], backend=Cut("{"), sessions=SESSIONS)
    assert rc == 0
    line = next((tmp_path / "out").glob("run_*/ledger.jsonl")).read_text()
    assert json.loads(line)["status"] == "answer_cut"


# ------------------------------------------------------------------------------------------------ the development runner
TUNE = [f"u{k:02d}" for k in range(20)]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class World:
    def __init__(self, tmp_path):
        self.dir = tmp_path
        self.gold, self.items, self.log, self.opened = tmp_path / "dev.csv", tmp_path / "items.csv", tmp_path / "log.jsonl", tmp_path / "openings.jsonl"
        order = D.g("order_win", span="received an order")
        labels = [{"item_id": i, "labeller": "CT", **{k: v for k, v in (order if k_ < 8 else D.g()).items() if k != "text"}} for k_, i in enumerate(TUNE)]
        D.write_csv(self.gold, ["item_id", "labeller", "is_event", *("event_type", "polarity", "magnitude", "horizon"), "source_span"], labels)
        rows = [{"item_id": i, "published_at": "2026-03-02 10:00:00", "ticker": "ALPHA", "text": ORDER if k < 8 else "Trading window closure."}
                for k, i in enumerate(TUNE)] + [{"item_id": "t1", "published_at": "2026-03-02 10:00:00", "ticker": "ALPHA", "text": "LOCKED"}]
        D.write_csv(self.items, ["item_id", "published_at", "ticker", "text"], rows)
        self.split = {"tune": set(TUNE), "test": {"t1"}, "hashes": {"gold_dev": sha(self.gold), "items": sha(self.items)}, "sha256": "synthetic"}

    def run(self, template="A", backend=None, extra=(), gate_fn=lambda **kw: None):
        args = ["run", "--gold", str(self.gold), "--items", str(self.items), "--symbol-master", str(Path(__file__).parent / "fixtures" / "llm" / "symbol_master.csv"),
                "--template", template, *extra]
        return dev.main(args, backend=None if backend == "real" else backend or bk.FakeBackend(), sessions=SESSIONS, split=self.split, log_path=self.log, openings_path=self.opened, gate_fn=gate_fn)

    def entries(self):
        return [json.loads(x) for x in self.log.read_text().splitlines()]

    def version(self, n):
        path = self.dir / f"v{n}.txt"
        path.write_text(pm.TEMPLATE_A + f"Rule {n}.\n", encoding="utf-8")
        return str(path)


@pytest.fixture
def w(tmp_path):
    return World(tmp_path)


def test_a_run_scores_the_20_items_and_logs_the_hash(w):
    assert w.run("A") == 0
    (e,) = w.entries()
    assert e["template_sha256"] == hashlib.sha256(pm.TEMPLATE_A.encode()).hexdigest() and e["version"] == 1
    assert (e["n"], e["correct_types"], e["exact_spans"]) == (20, 20, 8)


def test_only_five_versions_ever(w, capsys):
    for n, t in enumerate(["A", "C", w.version(3), w.version(4), w.version(5)], 1):
        assert w.run(t) == 0 and w.entries()[-1]["version"] == n
    assert w.run("A") == 0 and w.entries()[-1]["version"] == 1                               # an earlier version may be scored again
    seen = []
    spy = bk.ScriptedBackend(lambda prompt: seen.append(prompt) or '{"is_event": false}')
    assert w.run(w.version(6), backend=spy) == 2 and not seen
    assert "5" in capsys.readouterr().err


@pytest.mark.parametrize("change", ["locked_id", "one_missing", "edited_labels", "edited_items"])
def test_anything_but_the_recorded_20_items_is_refused_before_the_model_sees_it(w, change):
    text = w.gold.read_text()
    if change == "locked_id":
        w.gold.write_text(text.replace("u19", "t1"))
    elif change == "one_missing":
        w.gold.write_text("\n".join(text.splitlines()[:-1]) + "\n")
    elif change == "edited_labels":
        w.gold.write_text(text.replace("order_win", "mna"))
    else:
        w.items.write_text(w.items.read_text().replace("crore", "lakh"))
    if change in ("locked_id", "one_missing"):
        w.split["hashes"]["gold_dev"] = sha(w.gold)                                       # the ids are refused on their own
    seen = []
    assert w.run(backend=bk.ScriptedBackend(lambda prompt: seen.append(prompt) or "{}")) == 2 and not seen and not w.log.exists()


def test_the_locked_text_is_never_sent_to_the_model(w):
    seen = []
    w.run(backend=bk.ScriptedBackend(lambda prompt: seen.append(prompt) or '{"is_event": false}'))
    assert len(seen) == 20 and not any("LOCKED" in s for s in seen)


def test_no_run_after_the_test_was_opened(w):
    w.opened.write_text('{"path": "x"}\n')
    assert w.run() == 2 and not w.log.exists()


def test_a_cut_or_refused_answer_is_never_a_correct_decision(w):
    w.run(backend=Cut('{"is_event": false}'))
    w.run("C", backend=bk.ScriptedBackend("nonsense"))
    assert [e["correct_types"] for e in w.entries()] == [0, 0]


def entry(version, correct, spans, model="m"):
    return {"version": version, "correct_types": correct, "exact_spans": spans, "model_id": model, "model_revision": "r", "template_sha256": str(version) * 64}


@pytest.mark.parametrize("entries, winner", [
    ([entry(1, 10, 3), entry(2, 12, 0)], 2),                                                # most correct types
    ([entry(1, 12, 3), entry(2, 12, 4)], 2),                                                # then most exact spans
    ([entry(2, 12, 4), entry(1, 12, 4)], 1),                                                # then the earlier version
    ([entry(1, 15, 3), entry(1, 9, 3), entry(2, 12, 0)], 2),                                # a version's latest score counts
    ([entry(1, 20, 9, model="other"), entry(2, 8, 0)], 2),                                  # only the model of the last run
])
def test_the_pick_follows_amendment_1(entries, winner):
    assert dev.pick(entries)["version"] == winner


def test_the_split_and_the_log_cannot_be_set_from_the_command_line(w):
    for flag in ("--split", "--log"):
        with pytest.raises(SystemExit):
            w.run(extra=(flag, "x"))


def test_a_dry_run_writes_nothing_and_uses_no_version(w, capsys):
    assert w.run("A", extra=("--dry-run",)) == 0 and not w.log.exists()
    assert "dry run" in capsys.readouterr().out
    for t in ["A", "C", w.version(3), w.version(4), w.version(5)]:
        assert w.run(t) == 0
    before = w.log.read_bytes()
    assert w.run(w.version(6), extra=("--dry-run",)) == 0 and w.log.read_bytes() == before


class Recorder:
    built = 0

    def __init__(self, *a, **kw):
        type(self).built += 1
        raise RuntimeError("the real model is not loaded in a test")


def real_run(w, monkeypatch, gate_fn):
    Recorder.built = 0
    monkeypatch.setattr(bk, "TransformersBackend", Recorder)
    return w.run(backend="real", gate_fn=gate_fn)


def test_a_refusing_gate_means_no_backend_is_built(w, monkeypatch):
    from llm import gates

    def refuse(**kw):
        raise gates.GateRefused("busy")
    assert real_run(w, monkeypatch, refuse) == 2 and Recorder.built == 0 and not w.log.exists()


def test_the_real_model_is_gated_like_the_batch_job_and_kept_out_of_the_gpu_window(w, monkeypatch):
    seen = []
    assert real_run(w, monkeypatch, lambda **kw: seen.append(kw)) == 2 and Recorder.built == 1
    assert seen == [{"real_backend": True, "real_training": True}]
    assert inspect.signature(dev.main).parameters["gate_fn"].default is None and "gates.check_gates" in inspect.getsource(dev.main)


@pytest.mark.parametrize("item_text", [ORDER, "LOCKED"])                                    # a tune item and a locked one
def test_a_template_that_holds_an_item_text_is_refused_before_the_model(w, item_text, capsys):
    path = w.dir / "leak.txt"
    path.write_text(pm.TEMPLATE_A + "Example: " + item_text.upper().replace(" ", "  \n") + "\n", encoding="utf-8")
    seen = []
    assert w.run(str(path), backend=bk.ScriptedBackend(lambda prompt: seen.append(prompt) or "{}")) == 2 and not seen and not w.log.exists()
    assert "item text" in capsys.readouterr().err
