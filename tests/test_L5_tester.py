"""L5 TESTER: a pause in the one test run must not use it up or let it be scored half done. Synthetic only."""
from functools import partial

from llm import testlock
from tests import test_L4c as C
from tests.test_L4c import World


def test_a_paused_test_run_resumes_as_the_same_run_and_cannot_be_scored_before_that(tmp_path, monkeypatch):
    w, seen, real = World(tmp_path), [], C.job.main

    def pause():
        seen.append(1)
        return "window" if len(seen) == 4 else None

    monkeypatch.setattr(C.job, "main", partial(real, pause_fn=pause))
    assert w.extract() == 75
    folder = next((tmp_path / "runs").iterdir())
    assert len(testlock.read_runs(testlock.runs_path(tmp_path))) == 1 and not (folder / "events.parquet").exists()
    assert w.invariance() == 0
    w.run = folder
    assert w.evaluate() == 3 and not w.log.exists() and not w.out.exists()
    monkeypatch.setattr(C.job, "main", partial(real, pause_fn=lambda: None))
    assert w.extract() != 0                                                          # no second run while one is paused
    assert w.extract("--resume", str(folder), only=()) == 0
    ids = [line.split('"id": "')[1].split('"')[0] for line in (folder / "ledger.jsonl").read_text().splitlines()]
    assert sorted(ids) == sorted(w.split["test"]) and len(testlock.read_runs(testlock.runs_path(tmp_path))) == 1
    assert w.evaluate() in (0, 1)


def test_a_dry_run_is_never_paused_even_with_a_pause_function(tmp_path, monkeypatch):
    w = World(tmp_path)
    monkeypatch.setattr(C.job, "main", partial(C.job.main, pause_fn=lambda: "window"))
    assert w.extract("--dry-run", only=("--only", "tune")) == 0
