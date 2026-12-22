"""L4 Part B TESTER: the version count, dry runs, gates before the model, templates, and the ledger of a real extraction run. Synthetic files only."""
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from llm import backend as bk
from llm import evaluate as ev
from llm import gates
from llm import prompt as pm
from scripts import llm_prompt_dev as dev
from tests.test_L4_part_b import MASTER, ORDER, SESSIONS, TUNE, World

ROOT = Path(__file__).resolve().parents[1]
MASTER_CSV = Path(__file__).parent / "fixtures" / "llm" / "symbol_master.csv"


@pytest.fixture
def d(tmp_path):
    return World(tmp_path)


def args(d, template="A", *extra):
    return ["run", "--gold", str(d.gold), "--items", str(d.items), "--symbol-master", str(MASTER_CSV), "--template", template, *extra]


def test_a_dry_run_creates_no_file_and_no_folder(d):
    d.log = d.dir / "new" / "log.jsonl"
    before = sorted(p.name for p in d.dir.iterdir())
    assert dev.main(args(d, "A", "--dry-run"), sessions=SESSIONS, split=d.split, log_path=d.log, openings_path=d.opened) == 0
    assert sorted(p.name for p in d.dir.iterdir()) == before


def _real(d, monkeypatch, gate_fn, template="A"):
    loaded = []

    def model(*a, **k):
        loaded.append(1)
        return bk.FakeBackend()

    monkeypatch.setattr(bk, "TransformersBackend", model)
    rc = dev.main(args(d, template), sessions=SESSIONS, split=d.split, log_path=d.log, openings_path=d.opened, gate_fn=gate_fn)
    return rc, loaded


def test_a_refused_gate_loads_no_model_and_counts_no_version(d, monkeypatch):
    seen = {}

    def refuse(**kw):
        seen.update(kw)
        raise gates.GateRefused("busy")

    assert _real(d, monkeypatch, refuse) == (2, []) and not d.log.exists()
    assert seen == {"real_backend": True, "real_training": True}


def test_a_sixth_version_loads_no_model(d, monkeypatch):
    for n, t in enumerate(["A", "C", d.version(3), d.version(4), d.version(5)], 1):
        assert d.run(t) == 0
    assert _real(d, monkeypatch, lambda **kw: None, d.version(6)) == (2, [])


@pytest.mark.parametrize("text", ["  received an ORDER\nworth", "LOCKED"])
def test_a_template_holding_an_item_text_in_any_spacing_or_case_is_refused(d, text):
    frame = pd.read_csv(d.items, dtype=str)
    frame.loc[frame["item_id"] == "u00", "text"] = "received an order worth"
    frame.to_csv(d.items, index=False)
    d.split["hashes"]["items"] = __import__("hashlib").sha256(d.items.read_bytes()).hexdigest()
    path = d.dir / "copy.txt"
    path.write_text(pm.TEMPLATE_A + text + "\n", encoding="utf-8")
    seen = []
    assert d.run(str(path), backend=bk.ScriptedBackend(lambda p: seen.append(p) or "{}")) == 2 and not seen and not d.log.exists()


@pytest.mark.xfail(strict=True, reason="TESTER F1: LYNX_LLM_OUTPUT_DIR moves the version log and the openings log: the count of 5 starts again")
def test_an_environment_variable_cannot_move_the_version_log_or_the_openings_log(tmp_path):
    code = "from scripts import llm_prompt_dev as d; from llm import evaluate as e; print(d.default_log_path()); print(e.test_openings_path())"

    def paths(extra):
        env = {k: v for k, v in os.environ.items() if k != "LYNX_LLM_OUTPUT_DIR"} | extra
        return subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, check=True).stdout

    assert paths({"LYNX_LLM_OUTPUT_DIR": str(tmp_path)}) == paths({})


@pytest.mark.xfail(strict=True, reason="TESTER F2: the dev runner prints and logs no count of dropped, refused or cut answers")
def test_the_dev_run_shows_the_unanswered_items(d, capsys):
    assert d.run("A", backend=bk.ScriptedBackend("nonsense")) == 0
    assert "refused" in capsys.readouterr().out


def test_the_ledger_and_events_of_an_extraction_run_are_accepted_together(tmp_path):
    from scripts import llm_extract as job
    ids = [f"X{k}" for k in range(6)]
    pd.DataFrame([{"id": i, "symbol": "ALPHA", "isin": "INE000A01010", "published_at": "2026-03-02 10:00+05:30",
                   "text": ORDER if k < 3 else "Trading window closure."} for k, i in enumerate(ids)]).to_csv(tmp_path / "in.csv", index=False)
    assert job.main(["--input", str(tmp_path / "in.csv"), "--symbol-master", str(MASTER_CSV), "--out-root", str(tmp_path / "out"), "--dry-run"],
                    sessions=SESSIONS) == 0
    run = next((tmp_path / "out").glob("run_*"))
    pred = ev.load_predictions(run / "events.parquet", set(ids))
    statuses = ev.load_run_statuses(run / "ledger.jsonl", ids, pred)
    assert set(statuses) == set(ids) and {i for i, s in statuses.items() if s == "event"} == set(pred) and pred
    with pytest.raises(ev.EvalRefused):
        ev.load_run_statuses(run / "ledger.jsonl", ids, set(pred) - {next(iter(pred))})


def test_an_unanswered_gold_non_event_earns_nothing_and_changes_no_judged_figure():
    gold = {i: {"is_event": "yes", "event_type": "order_win", "magnitude": "minor"} for i in "abcdefg"}
    gold |= {i: {"is_event": "no", "event_type": "", "magnitude": ""} for i in "hijklmn"}
    pred = {i: {"event_type": "order_win", "magnitude": "minor"} for i in "abcdefg"}
    ok = ev.unanswered_report(gold, pred, {i: ("event" if i in pred else "non_event") for i in gold})
    bad = ev.unanswered_report(gold, pred, {i: ("event" if i in pred else "answer_cut") for i in gold})
    assert ok["macro_f1_counted_wrong"] == 1.0 and bad["macro_f1_counted_wrong"] < 1.0 and bad["gold_non_event"] == 7
