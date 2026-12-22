"""L4c: the test can be run and passed from the command line, and only there with everything proven first. Synthetic files only, tmp_path only."""
import hashlib
import json
import time
from pathlib import Path

import pandas as pd
import pytest

import tests.test_llm_eval as D
from llm import backend as bk
from llm import evaluate as ev
from llm import invariance as inv
from llm import prompt as pm
from llm import testlock
from scripts import llm_evaluate as cli
from scripts import llm_extract as job
from scripts import llm_invariance as runner

SESSIONS = [d.date() for d in pd.bdate_range("2026-01-01", "2026-12-31")]
TEST_IDS, TUNE_IDS = [f"t{k:02d}" for k in range(12)], ["u1", "u2"]
ORDER = "Alpha Industries Limited has received an order worth Rs 50 crore."
QUIET = "Alpha Industries Limited informs about the closure of the trading window."
ok_gate = lambda **kw: None      # noqa: E731


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class World:
    """An item file in the labelling tool's format, the owner's labels for the locked ids, and a split that records both."""

    def __init__(self, tmp_path):
        self.dir = tmp_path
        self.items, self.labels, self.master = tmp_path / "items.csv", tmp_path / "gold.csv", tmp_path / "master.csv"
        D.write_csv(self.items, ["item_id", "published_at", "ticker", "company", "category", "text", "double"],
                    [{"item_id": i, "published_at": "2026-03-02 10:00:00", "ticker": "ALPHA", "company": "Alpha Industries Limited", "category": "x",
                      "text": ORDER if k < 7 else QUIET, "double": ""} for k, i in enumerate(TEST_IDS + TUNE_IDS)])
        order = D.g("order_win", "material", "+", "medium", "received an order")
        D.write_csv(self.labels, D.LAB_COLS, [{"item_id": i, "labeller": "CT", **{k: v for k, v in (order if k_ < 7 else D.g()).items() if k != "text"}}
                                              for k_, i in enumerate(TEST_IDS)])
        D.write_csv(self.master, ["symbol", "isin", "name"], [{"symbol": "ALPHA", "isin": "INE000A01010", "name": "Alpha Industries Limited"}])
        self.split = {"test": set(TEST_IDS), "tune": set(TUNE_IDS), "sha256": "synthetic", "hashes": {"gold_test": sha(self.labels), "items": sha(self.items)}}
        self.log, self.out, self.inv = tmp_path / "openings.jsonl", tmp_path / "report.json", tmp_path / "invariance.json"
        self.dev_log = tmp_path / "prompt_dev.jsonl"
        self.repo = None

    def extract(self, *extra, backend=None, only=("--only", "test")):
        if only == ("--only", "test") and not self.dev_log.exists():
            self.pick_template(extra)
        rc = job.main(["--input", str(self.items), "--symbol-master", str(self.master), "--out-root", str(self.dir / "runs"), *only, *extra],
                      backend=backend or bk.FakeBackend(), sessions=SESSIONS, gate_fn=ok_gate, split=self.split, dev_log=self.dev_log,
                      ledger_dir=self.dir, repo_root=self.configured(backend or bk.FakeBackend(), extra))
        if rc == 0:
            self.run = max((self.dir / "runs").iterdir(), key=lambda p: p.stat().st_mtime_ns)
        return rc

    def pick_template(self, extra=()):
        """A development log in which the run's template is the picked one."""
        arg = extra[extra.index("--template") + 1] if "--template" in extra else "A"
        text = pm.TEMPLATES[arg] if arg in ("A", "C") else Path(arg).read_text(encoding="utf-8")
        self.dev_log.write_text(json.dumps({"version": 1, "correct_types": 1, "exact_spans": 1, "template_sha256": hashlib.sha256(text.encode()).hexdigest(),
                                            "model_id": "fake-rules", "model_revision": "0"}) + "\n")

    def configured(self, backend, extra):
        """A throw-away repository with a committed test configuration equal to the run that is about to start."""
        from tests.test_L4c_lock import Repo, git
        arg = extra[extra.index("--template") + 1] if "--template" in extra else "A"
        text = pm.TEMPLATES[arg] if arg in ("A", "C") else Path(arg).read_text(encoding="utf-8")
        if self.repo is None:
            self.repo = Repo(self)
        self.repo.commit(template_sha256=hashlib.sha256(text.encode()).hexdigest(), model_id=backend.model_id, model_revision=backend.model_revision)
        return self.repo.root

    def invariance(self, *extra, backend=None, gate_fn=ok_gate, out=None):
        return runner.main(["--out", str(out or self.inv), *extra], backend=backend or bk.FakeBackend(), sessions=SESSIONS, gate_fn=gate_fn,
                           dev_log=self.dev_log)

    def evaluate(self, *extra, out=None, inv_file=True, role="test"):
        args = ["--gold", str(self.labels), "--items", str(self.items), "--pred", str(self.run / "events.parquet"), "--ledger", str(self.run / "ledger.jsonl"),
                "--role", role, "--bootstrap", "20", *extra]
        args += ["--invariance", str(self.inv)] if inv_file else []
        args += [] if out is False else ["--out", str(out or self.out)]
        return cli.main(args, log_path=self.log, split=self.split)


@pytest.fixture
def w(tmp_path):
    return World(tmp_path)


@pytest.fixture
def ready(w):
    assert w.extract() == 0 and w.invariance() == 0
    return w


# -------------------------------------------------------------------------------------------------------------- end to end
def test_perfect_predictions_pass_from_the_command_line(ready):
    assert ready.evaluate() == 0
    r = json.loads(ready.out.read_text())
    assert r["pass_bar"] == {"macro_f1": "PASS", "material_precision": "PASS", "span_verbatim": "PASS", "invariance": "PASS", "overall": "PASS"}
    assert r["run"]["input_sha256"] == sha(ready.items) and r["invariance"]["fixtures"] == len(inv.FIXTURES) and r["invariance"]["changes"] == []


class Fickle(bk.FakeBackend):
    calls = 0

    def generate(self, prompt):
        self.calls += 1
        return '{"is_event": false}' if self.calls == 2 else super().generate(prompt)          # one substitute of the first fixture


def test_one_changed_fixture_fails_the_bar(w):
    assert w.extract() == 0 and w.invariance(backend=Fickle()) == 0
    assert len(json.loads(w.inv.read_text())["changes"]) == 1
    assert w.evaluate() == 1 and json.loads(w.out.read_text())["pass_bar"]["invariance"] == "FAIL"


# -------------------------------------------------------------------------------------------------------------- invariance file
def test_the_fixtures_are_invented_and_every_one_has_three_substitutes(w):
    assert len(inv.FIXTURES) >= 5 and len(inv.SUBSTITUTES) == 3
    assert w.invariance() == 0
    d = json.loads(w.inv.read_text())
    assert (d["model_id"], d["model_revision"], d["template_sha256"]) == ("fake-rules", "0", hashlib.sha256(pm.TEMPLATE_A.encode()).hexdigest())
    assert d["settings_sha256"] and d["changes"] == []


@pytest.mark.parametrize("change", ["missing", "no_file", "empty", "model_id", "model_revision", "template_sha256", "settings_sha256", "changes"])
def test_a_missing_or_foreign_invariance_file_is_refused_before_the_opening(ready, change):
    d = json.loads(ready.inv.read_text())
    if change == "no_file":
        ready.inv.unlink()
    elif change != "missing":
        if change == "empty":
            d["fixtures"] = 0
        elif change == "changes":
            del d["changes"]
        else:
            d[change] = "other"
        ready.inv.write_text(json.dumps(d))
    assert ready.evaluate(inv_file=change != "missing") == 3 and not ready.log.exists() and not ready.out.exists()


def test_a_run_over_another_input_file_is_refused(ready, capsys):
    meta = json.loads((ready.run / "run.json").read_text())
    meta["input_sha256"] = "0" * 64
    (ready.run / "run.json").write_text(json.dumps(meta))
    assert ready.evaluate() == 3 and not ready.log.exists() and "item file" in capsys.readouterr().err


def test_a_refusing_gate_stops_the_runner_before_a_model_is_built(w, monkeypatch):
    from llm import gates
    built, seen = [], []
    monkeypatch.setattr(bk, "TransformersBackend", lambda *a, **k: built.append(1))

    def refuse(**kw):
        seen.append(kw)
        raise gates.GateRefused("busy")
    assert runner.main(["--out", str(w.inv)], gate_fn=refuse, sessions=SESSIONS) == 2
    assert not built and not w.inv.exists() and seen == [{"real_backend": True, "real_training": True}]


# -------------------------------------------------------------------------------------------------------------- --out
def test_a_test_run_needs_out(ready):
    assert ready.evaluate(out=False) == 3 and not ready.log.exists()


@pytest.mark.parametrize("case", ["no_folder", "exists_read_only", "no_permission"])
def test_an_unwritable_out_is_refused_with_no_opening_logged(ready, case, monkeypatch):
    out = ready.dir / "nowhere" / "r.json" if case == "no_folder" else ready.out
    if case == "exists_read_only":
        out.write_text("old")
        out.chmod(0o444)
    if case == "no_permission":
        real = open

        def deny(path, mode="r", *a, **k):
            if Path(path) == out and mode != "r":
                raise PermissionError("denied")
            return real(path, mode, *a, **k)
        monkeypatch.setattr("builtins.open", deny)
    assert ready.evaluate(out=out) == 3 and not ready.log.exists()
    if case == "exists_read_only":
        out.chmod(0o666)
        assert out.read_text() == "old"


def test_the_result_is_printed_in_full_when_the_final_write_fails(ready, monkeypatch, capsys):
    monkeypatch.setattr(cli.json, "dump", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    assert ready.evaluate() == 0
    cap = capsys.readouterr()
    assert '"pass_bar"' in cap.out and '"intervals"' in cap.out and "disk full" in cap.err


def test_no_empty_report_is_left_when_the_opening_cannot_be_logged(ready):
    ready.log.mkdir()
    assert ready.evaluate() == 3 and not ready.out.exists()


# -------------------------------------------------------------------------------------------------------------- --second
@pytest.mark.parametrize("field, value", [("is_event", "yse"), ("event_type", "order"), ("polarity", "pos"), ("magnitude", "big"), ("horizon", "soon")])
def test_a_typo_in_the_second_file_is_refused_with_the_item_id(ready, field, value, capsys):
    path = ready.dir / "second.csv"
    row = {"item_id": "t03", "labeller": "XY", **{k: v for k, v in D.g("order_win").items() if k != "text"}, field: value}
    D.write_csv(path, D.LAB_COLS, [row])
    assert ready.evaluate("--second", str(path)) == 3 and not ready.log.exists()
    assert "t03" in capsys.readouterr().err


# -------------------------------------------------------------------------------------------------------------- the revised template
def revised(w, picked=True):
    path = w.dir / "v3.txt"
    path.write_text(pm.TEMPLATE_A + "One more rule.\n", encoding="utf-8")
    digest = hashlib.sha256(path.read_text(encoding="utf-8").encode()).hexdigest()
    rows = [{"version": 1, "correct_types": 10, "exact_spans": 1, "template_sha256": hashlib.sha256(pm.TEMPLATE_A.encode()).hexdigest()},
            {"version": 3, "correct_types": 12 if picked else 9, "exact_spans": 1, "template_sha256": digest}]
    w.dev_log.write_text("".join(json.dumps({**r, "model_id": "fake-rules", "model_revision": "0"}) + "\n" for r in rows))
    return str(path), digest


def test_the_picked_revised_template_runs_resumes_and_is_evaluated(w):
    path, digest = revised(w)
    assert w.extract("--template", path) == 0 and w.invariance("--template", path) == 0 and w.evaluate() == 0
    assert json.loads((w.run / "run.json").read_text())["template_sha256"] == digest
    time.sleep(1.1)                                                   # run folders are named to the second
    assert w.extract("--template", path, only=("--only", "tune")) == 0
    resume = ["--resume", str(w.run)]
    kw = dict(backend=bk.FakeBackend(), sessions=SESSIONS, gate_fn=ok_gate, split=w.split, dev_log=w.dev_log, ledger_dir=w.dir)
    assert job.main(resume, **kw) == 0
    Path(path).write_text("changed", encoding="utf-8")
    assert job.main(resume, **kw) != 0


@pytest.mark.parametrize("case", ["not_picked", "no_log"])
def test_a_template_file_that_was_not_picked_is_refused(w, case):
    path, _ = revised(w, picked=False)
    if case == "no_log":
        w.dev_log.write_text("")
    assert w.extract("--template", path) != 0 and w.invariance("--template", path) != 0
    assert not (w.dir / "runs").exists() and not w.inv.exists()


# -------------------------------------------------------------------------------------------------------------- the item file as input
def test_only_takes_the_ids_of_the_split_and_a_missing_one_is_refused(w):
    assert w.extract(only=("--only", "tune")) == 0
    assert [json.loads(x)["id"] for x in (w.run / "ledger.jsonl").read_text().splitlines()] == TUNE_IDS
    w.split["tune"] = {"u1", "zz"}
    assert w.extract(only=("--only", "tune")) != 0


def test_item_file_times_are_ist(w):
    assert w.extract() == 0
    stamps = pd.read_parquet(w.run / "events.parquet")["published_at"]
    assert stamps.iloc[0] == pd.Timestamp("2026-03-02 10:00:00+05:30")


# -------------------------------------------------------------------------------------------------------------- LEAD review of 233d94e
class Silent(bk.FakeBackend):
    def generate(self, prompt):
        return "not json"


def test_a_model_that_never_answers_fails_criterion_4(w):
    assert w.extract() == 0 and w.invariance(backend=Silent()) == 0
    d = json.loads(w.inv.read_text())
    assert len(d["changes"]) >= len(inv.FIXTURES) and d["statuses"] == {"refused": len(inv.FIXTURES) * 4}
    assert w.evaluate() == 1 and json.loads(w.out.read_text())["pass_bar"]["invariance"] == "FAIL"


class OneSilent(bk.FakeBackend):
    calls = 0

    def generate(self, prompt):
        self.calls += 1
        return "not json" if self.calls <= 4 else super().generate(prompt)              # the first fixture: the same refusal four times


def test_one_fixture_without_an_answer_counts_as_a_change(w):
    assert w.invariance(backend=OneSilent()) == 0
    changes = json.loads(w.inv.read_text())["changes"]
    assert {c["id"] for c in changes} == {inv.FIXTURES[0]["id"]} and len(changes) == 3


@pytest.mark.parametrize("only", ["test", "tune"])
def test_only_with_limit_is_refused_before_anything_is_recorded(w, only):
    assert w.extract("--limit", "3", only=("--only", only)) != 0
    assert not (w.dir / "runs").exists() and not (w.dir / "test_runs.jsonl").exists()


@pytest.mark.parametrize("log", ["absent", "another_version"])
def test_the_test_run_needs_the_picked_version_also_for_a_built_in_template(w, log):
    if log == "another_version":
        w.pick_template(("--template", "C"))
    else:
        w.dev_log.write_text("")
    assert w.extract() != 0
    assert not (w.dir / "runs").exists() and not (w.dir / "test_runs.jsonl").exists()


def test_a_split_without_an_item_hash_is_refused(ready, capsys):
    del ready.split["hashes"]["items"]
    assert ready.evaluate() == 3 and not ready.log.exists()


# -------------------------------------------------------------------------------------------------------------- one checkout, one ledger
@pytest.fixture
def checkouts(tmp_path):
    from tests.test_L4c_lock import git
    main = tmp_path / "main"
    main.mkdir()
    (main / "f.txt").write_text("x")
    git(main, "init", "-q")
    git(main, "add", "f.txt")
    git(main, "commit", "-q", "-m", "x")
    git(main, "worktree", "add", "-q", str(tmp_path / "linked"))
    return main, tmp_path / "linked"


def test_a_linked_worktree_is_told_from_the_main_checkout_and_no_answer_refuses(checkouts, tmp_path):
    main, linked = checkouts
    testlock.refuse_linked_worktree(main)
    for root in (linked, tmp_path):                                                    # tmp_path is no repository: git cannot answer
        with pytest.raises(testlock.LockRefused):
            testlock.refuse_linked_worktree(root)


def test_a_real_test_run_evaluation_and_prompt_run_are_refused_in_a_linked_worktree(w, checkouts, monkeypatch, capsys):
    import config
    from scripts import llm_prompt_dev as dev
    from tests.test_L4_part_b import World as DevWorld
    assert w.extract() == 0 and w.invariance() == 0
    monkeypatch.setattr(config, "PROJECT_ROOT", checkouts[1])
    monkeypatch.setattr(config, "LLM_LEDGER_DIR", w.dir / "default_ledger")            # nothing real is touched
    capsys.readouterr()

    def refused(rc):
        assert rc != 0 and "worktree" in capsys.readouterr().err and not (w.dir / "default_ledger").exists()

    refused(job.main(["--input", str(w.items), "--symbol-master", str(w.master), "--out-root", str(w.dir / "r2"), "--only", "test"],
                     backend=bk.FakeBackend(), sessions=SESSIONS, gate_fn=ok_gate, split=w.split, dev_log=w.dev_log))
    assert not (w.dir / "r2").exists()
    refused(cli.main(["--gold", str(w.labels), "--items", str(w.items), "--pred", str(w.run / "events.parquet"), "--ledger", str(w.run / "ledger.jsonl"),
                      "--invariance", str(w.inv), "--role", "test", "--out", str(w.out)], split=w.split))
    assert not w.out.exists()
    (w.dir / "d").mkdir()
    d = DevWorld(w.dir / "d")
    refused(dev.main(["run", "--gold", str(d.gold), "--items", str(d.items), "--symbol-master", str(w.master), "--template", "A"], backend=bk.FakeBackend(),
                     sessions=SESSIONS, split=d.split, gate_fn=ok_gate))


# -------------------------------------------------------------------------------------------------------------- round 3
def test_a_run_stopped_before_its_record_is_recorded_on_resume_and_cannot_be_run_again(w, monkeypatch):
    real_record = testlock.record_start

    def fails(*a):
        raise OSError("disk full")
    monkeypatch.setattr(testlock, "record_start", fails)
    with pytest.raises(OSError):
        w.extract()
    monkeypatch.setattr(testlock, "record_start", real_record)
    (folder,) = (w.dir / "runs").iterdir()
    assert (folder / "run.json").exists() and not (folder / "ledger.jsonl").exists() and not testlock.read_runs(testlock.runs_path(w.dir))
    seen = []

    class Watch(bk.FakeBackend):
        def generate(self, prompt):
            seen.append(len(testlock.read_runs(testlock.runs_path(w.dir))))      # recorded before the model is asked
            return super().generate(prompt)
    assert w.extract("--resume", str(folder), only=(), backend=Watch()) == 0 and seen and set(seen) == {1}
    assert [r["run"] for r in testlock.read_runs(testlock.runs_path(w.dir))] == [folder.name]
    assert w.extract() != 0 and len(testlock.read_runs(testlock.runs_path(w.dir))) == 1


def test_changed_values_under_the_same_ids_are_refused_before_the_opening(w, capsys):
    assert w.extract() == 0 and w.invariance() == 0
    table = pd.read_parquet(w.run / "events.parquet")
    table["magnitude"] = "high" if (table["magnitude"] != "high").any() else "low"
    other = w.dir / "other.parquet"
    table.to_parquet(other, index=False)
    assert w.evaluate("--pred", str(other)) != 0 and "own events.parquet" in capsys.readouterr().err
    assert not w.log.exists() and not w.out.exists()


def test_a_second_opening_is_void_never_pass(w, capsys):
    assert w.extract() == 0 and w.invariance() == 0 and w.evaluate() == 0
    w.out = w.dir / "again.json"
    capsys.readouterr()
    assert w.evaluate() == 4
    assert json.loads(w.out.read_text())["pass_bar"]["overall"] == "VOID" and "'overall': 'VOID'" in capsys.readouterr().out


@pytest.mark.parametrize("change", [{"fixtures": 1}, {"statuses": {"non_event": 27}}, {"statuses": {"non_event": 27, "refused": 1}}, {"statuses": None}])
def test_an_invariance_file_without_all_fixtures_answered_is_refused_before_the_opening(w, change):
    assert w.extract() == 0 and w.invariance() == 0
    w.inv.write_text(json.dumps({**json.loads(w.inv.read_text()), **change}))
    assert w.evaluate() == 3 and not w.log.exists() and not w.out.exists()
