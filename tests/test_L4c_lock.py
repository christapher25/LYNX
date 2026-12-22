"""L4c items 6 and 7 and Part B round 2: the two logs have one tracked home, the locked items can be read by the model once, under a committed
configuration. Synthetic files and a throw-away git repository only."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import config
from llm import backend as bk
from llm import evaluate as ev
from llm import invariance as inv
from llm import testlock
from scripts import llm_extract as job
from scripts import llm_prompt_dev as dev
from tests.test_L4c import SESSIONS, World, ok_gate
from tests.test_L4_part_b import World as DevWorld

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def w(tmp_path):
    return World(tmp_path)


def git(root, *a):
    return subprocess.run(["git", "-c", "user.email=t@example.invalid", "-c", "user.name=t", "-c", "core.autocrlf=false", *a], cwd=root, check=True,
                          capture_output=True, text=True).stdout.strip()


# -------------------------------------------------------------------------------------------------------------- one home for the logs
def test_both_logs_live_in_a_tracked_folder_that_no_variable_moves(tmp_path):
    code = ("import config; from llm import evaluate as e; from scripts import llm_prompt_dev as d; from llm import testlock as t;"
            "print(config.LLM_LEDGER_DIR); print(e.test_openings_path()); print(d.default_log_path()); print(t.runs_path())")

    def paths(extra):
        env = {k: v for k, v in os.environ.items() if k != "LYNX_LLM_OUTPUT_DIR"} | extra
        return subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, check=True).stdout.split("\n")

    moved = paths({"LYNX_LLM_OUTPUT_DIR": str(tmp_path), "LYNX_LLM_LEDGER_DIR": str(tmp_path)})
    assert moved == paths({}) and Path(moved[0]) == config.PROJECT_ROOT / "docs" / "llm" / "ledger"
    assert all(Path(p).parent == Path(moved[0]) for p in moved[1:4])
    assert subprocess.run(["git", "check-ignore", "-q", "docs/llm/ledger/test_openings.jsonl"], cwd=ROOT).returncode == 1


def test_an_opening_recorded_under_the_old_place_stops_a_real_run(w, tmp_path, monkeypatch):
    old = tmp_path / "old"
    old.mkdir()
    (old / "test_openings.jsonl").write_text('{"path": "x"}\n')
    monkeypatch.setattr(config, "LLM_OUTPUT_DIR", old)
    monkeypatch.setattr(config, "LLM_LEDGER_DIR", tmp_path / "new")
    with pytest.raises(ev.EvalRefused, match="old place"):
        ev.earlier_openings(w.labels)
    assert ev.earlier_openings(w.labels, log_path=tmp_path / "given.jsonl") == []
    d = DevWorld(tmp_path / "old")
    assert dev.main(["run", "--gold", str(d.gold), "--items", str(d.items), "--symbol-master", str(w.master), "--template", "A"], backend=bk.FakeBackend(),
                    sessions=SESSIONS, split=d.split, log_path=d.log, gate_fn=ok_gate) == 2


def test_the_dev_run_prints_and_logs_the_unanswered_counts(tmp_path, capsys):
    d = DevWorld(tmp_path)
    assert d.run("A", backend=bk.ScriptedBackend("nonsense")) == 0
    assert d.entries()[0]["unanswered"] == {"dropped": 0, "refused": 20, "answer_cut": 0}
    assert "refused 20" in capsys.readouterr().out


# -------------------------------------------------------------------------------------------------------------- the one extraction over the test items
class Repo:
    """A throw-away repository holding the code paths and the committed test configuration that equals a fake-model run."""

    def __init__(self, w):
        self.w, self.root = w, w.dir / "repo"
        (self.root / "llm").mkdir(parents=True)
        (self.root / "docs" / "llm").mkdir(parents=True)
        (self.root / "llm" / "code.py").write_text("x = 1\n")
        git(self.root, "init", "-q")
        git(self.root, "add", "llm")
        git(self.root, "commit", "-q", "-m", "code")
        self.path = self.root / "docs" / "llm" / "test_config_v1.json"
        self.body = {"template_sha256": inv.template_sha("A"), "model_id": "fake-rules", "model_revision": "0", "settings_sha256": inv.settings_sha(None),
                     "symbol_master_sha256": job.sha256_file(w.master), "code_commit": git(self.root, "rev-parse", "HEAD")}

    def commit(self, **change):
        self.path.write_text(json.dumps({**self.body, **change}))
        git(self.root, "add", "docs")
        git(self.root, "commit", "-q", "--allow-empty", "-m", "config")
        return self

    def extract(self, *extra, only=("--only", "test"), backend=None):
        w = self.w
        if not w.dev_log.exists():
            w.pick_template()
        rc = job.main(["--input", str(w.items), "--symbol-master", str(w.master), "--out-root", str(w.dir / "runs"), *only, *extra],
                      backend=backend or bk.FakeBackend(), sessions=SESSIONS, gate_fn=ok_gate, split=w.split, ledger_dir=w.dir, repo_root=self.root, dev_log=w.dev_log)
        return rc

    def records(self):
        p = self.w.dir / "test_runs.jsonl"
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


@pytest.fixture
def r(w):
    return Repo(w).commit()


def nothing_happened(r):
    assert not (r.w.dir / "runs").exists() and r.records() == []


def test_a_run_over_the_test_items_is_recorded_before_the_first_item(r):
    seen = []

    class Watch(bk.FakeBackend):
        def generate(self, prompt):
            seen.append(len(r.records()))
            return super().generate(prompt)

    assert r.extract(backend=Watch()) == 0 and seen[0] == 1 and len(r.records()) == 1


@pytest.mark.parametrize("change", ["template_sha256", "model_id", "model_revision", "settings_sha256", "symbol_master_sha256", "code_commit"])
def test_a_configuration_that_differs_from_the_run_is_refused(r, change):
    r.commit(**{change: "0" * 40})
    assert r.extract() != 0
    nothing_happened(r)


@pytest.mark.parametrize("state", ["absent", "uncommitted", "edited", "staged", "code_changed"])
def test_the_configuration_must_be_committed_and_clean_and_the_code_unchanged(w, state):
    r = Repo(w)
    if state == "uncommitted":
        r.path.write_text(json.dumps(r.body))
    elif state != "absent":
        r.commit()
        if state == "code_changed":
            (r.root / "llm" / "code.py").write_text("x = 2\n")
        else:
            r.path.write_text(r.path.read_text() + " ")
            if state == "staged":
                git(r.root, "add", "docs")
    assert r.extract() != 0
    nothing_happened(r)


def test_a_dry_run_over_the_test_items_is_refused(r):
    assert r.extract("--dry-run") != 0
    nothing_happened(r)


def test_a_second_run_over_the_test_items_is_refused_also_with_another_configuration(r):
    assert r.extract() == 0
    assert r.extract() != 0
    r.commit(model_revision="1")

    class Other(bk.FakeBackend):
        model_revision = "1"
    assert r.extract(backend=Other()) != 0 and len(r.records()) == 1


class Killed(bk.FakeBackend):
    calls = 0

    def generate(self, prompt):
        self.calls += 1
        if self.calls == 3:
            raise KeyboardInterrupt
        return super().generate(prompt)


def test_only_the_same_unfinished_run_may_resume(r):
    with pytest.raises(KeyboardInterrupt):
        r.extract(backend=Killed())
    run = next((r.w.dir / "runs").iterdir())
    resume = dict(only=("--resume", str(run)))
    r.commit(settings_sha256="0")
    assert r.extract(**resume) != 0
    r.commit()
    other = run.with_name("run_copy")
    other.mkdir()
    for f in run.iterdir():
        (other / f.name).write_bytes(f.read_bytes())
    assert r.extract(only=("--resume", str(other))) != 0
    assert r.extract(**resume) == 0 and len(r.records()) == 1
    assert r.extract(**resume) != 0                                                       # finished: nothing to resume


@pytest.mark.parametrize("column", ["item_id", "id"])
def test_without_only_a_file_that_holds_a_locked_id_is_refused(r, column):
    if column == "id":
        r.w.items.write_text("id,symbol,isin,published_at,text\nt03,ALPHA,INE000A01010,2026-03-02 10:00+05:30,x\n")
    assert r.extract(only=()) != 0
    nothing_happened(r)


def test_tune_never_puts_a_locked_text_in_a_prompt(r):
    seen = []
    assert r.extract(only=("--only", "tune"), backend=bk.ScriptedBackend(lambda p: seen.append(p) or '{"is_event": false}')) == 0
    assert len(seen) == len(r.w.split["tune"]) and r.records() == []


def test_the_evaluator_accepts_only_the_recorded_run(w):
    assert w.extract() == 0 and w.invariance() == 0
    (w.dir / "test_runs.jsonl").write_text("")
    assert w.evaluate() == 3 and not w.log.exists()
