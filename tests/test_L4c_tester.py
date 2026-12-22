"""L4c TESTER: using up, repeating or altering the one run over the test items, and a model that answers nothing. Synthetic files only."""
import subprocess
import time

import pandas as pd
import pytest

from llm import backend as bk
from llm import invariance as inv
from llm import testlock
from tests.test_L4c import SESSIONS, World


@pytest.fixture
def w(tmp_path):
    return World(tmp_path)


def records(w):
    return testlock.read_runs(testlock.runs_path(w.dir))


@pytest.mark.parametrize("ids", ["test", "tune"])
def test_a_limit_is_refused_with_only_and_uses_nothing(w, ids):
    w.pick_template()
    assert w.extract("--limit", "2", only=("--only", ids)) != 0
    assert records(w) == [] and not (w.dir / "runs").exists()


@pytest.mark.parametrize("ids", ["test", "tune"])
def test_only_reads_exactly_the_split_ids(w, ids):
    assert w.extract(only=("--only", ids)) == 0
    assert len((w.run / "ledger.jsonl").read_text().splitlines()) == len(w.split[ids])


def test_a_finished_test_run_cannot_be_resumed_with_or_without_a_limit(w):
    assert w.extract() == 0
    first = w.run
    for extra in ((), ("--limit", "3")):
        assert w.extract("--resume", str(first), *extra, only=()) != 0
    assert len(records(w)) == 1


def test_a_start_that_died_before_its_record_cannot_be_resumed_after_another_run(w, monkeypatch):
    real = testlock.record_start

    def die(*a):
        raise KeyboardInterrupt

    monkeypatch.setattr(testlock, "record_start", die)
    with pytest.raises(KeyboardInterrupt):
        w.extract()
    orphan = next((w.dir / "runs").iterdir())
    monkeypatch.setattr(testlock, "record_start", real)
    time.sleep(1.1)                                                                   # run folders are named to the second
    assert w.extract() == 0 and w.run != orphan
    assert w.extract("--resume", str(orphan), only=()) != 0 and len(records(w)) == 1


def test_an_invariance_run_with_no_usable_answer_does_not_read_as_invariant():
    res = inv.run(bk.ScriptedBackend("nonsense"), SESSIONS, "A")
    assert len(res["changes"]) == res["fixtures"] * len(inv.SUBSTITUTES) and set(res["statuses"]) == {"refused"}


@pytest.mark.xfail(strict=True, reason="TESTER F1 (LOW): the run record pins inputs, not outputs; events.parquet edited after the run is scored")
def test_predictions_edited_after_the_run_are_refused(w):
    assert w.extract() == 0 and w.invariance() == 0
    path = w.run / "events.parquet"
    frame = pd.read_parquet(path)
    frame["magnitude"] = "minor"
    frame.to_parquet(path, index=False)
    assert w.evaluate() == 3


def _git(root, *a):
    subprocess.run(["git", "-c", "user.email=t@example.invalid", "-c", "user.name=t", *a], cwd=root, check=True, capture_output=True)


def test_a_linked_worktree_is_refused_and_the_main_checkout_is_not(tmp_path):
    main, linked = tmp_path / "main", tmp_path / "linked"
    (main / "sub").mkdir(parents=True)
    (main / "sub" / "f").write_text("x")
    _git(main, "init", "-q")
    _git(main, "add", "sub")
    _git(main, "commit", "-q", "-m", "c")
    _git(main, "worktree", "add", "-q", "--detach", str(linked))
    testlock.refuse_linked_worktree(main)
    testlock.refuse_linked_worktree(main / "sub")
    for root in (linked, linked / "sub", tmp_path / "nothing"):
        with pytest.raises(testlock.LockRefused):
            testlock.refuse_linked_worktree(root)
