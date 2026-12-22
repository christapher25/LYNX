"""TZ-1 follow-up: no real LLM training (or resume) starts between 20:30 and 23:00 IST."""
from datetime import datetime, timezone

import pytest

from data import ist_clock
from llm import gates
from scripts import llm_train

OK = dict(jobs=lambda: [], ram=lambda: 8, vram=lambda: 6)


def ist(h, m):
    return lambda: datetime(2026, 12, 22, h, m, tzinfo=ist_clock.IST)


@pytest.mark.parametrize("h, m, refused", [(20, 29, False), (20, 30, True), (22, 59, True), (23, 0, False)])
def test_the_training_window_edges(h, m, refused):
    if refused:
        with pytest.raises(gates.GateRefused, match="20:30"):
            gates.check_gates(real_backend=True, real_training=True, now=ist(h, m), **OK)
    else:
        gates.check_gates(real_backend=True, real_training=True, now=ist(h, m), **OK)


def test_extraction_and_smoke_runs_are_not_held_by_the_window():
    gates.check_gates(real_backend=True, now=ist(21, 0), **OK)


@pytest.mark.parametrize("args, held", [([], True), (["--smoke"], False), (["--resume", "x"], True)])
def test_the_job_asks_for_the_window_gate_on_real_runs_only(args, held, tmp_path):
    seen = {}

    def gate(**kw):
        seen.update(kw)
        raise gates.GateRefused("stop here")

    files = [] if "--resume" in args else ["--assignment", "a", "--labels", "l", "--items", "i", "--symbol-master", "m"]
    assert llm_train.main(args + files, gate_fn=gate, import_mlflow=lambda: object()) == llm_train.EXIT_REFUSED
    assert seen["real_training"] is held


def test_a_real_run_in_the_window_is_refused_by_the_default_gate_and_writes_nothing(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(ist_clock, "_utcnow", lambda: datetime(2026, 12, 22, 15, 30, tzinfo=timezone.utc))      # 21:00 IST
    rc = llm_train.main(["--assignment", "a", "--labels", "l", "--items", "i", "--symbol-master", "m", "--out-root", str(tmp_path / "out")],
                        import_mlflow=lambda: object())
    assert rc == llm_train.EXIT_REFUSED and "20:30" in capsys.readouterr().err and not (tmp_path / "out").exists()
