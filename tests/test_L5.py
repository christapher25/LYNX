"""L5: no real extraction starts 20:30-23:00 IST; a run already going stops between items, frees the GPU with exit 75 and resumes to the same table."""
import json
from datetime import datetime
from pathlib import Path

import pandas as pd
import pytest

from data.ist_clock import IST
from llm import backend as bk
from llm import gates
from scripts import llm_extract as job

FIXTURES = Path(__file__).parent / "fixtures" / "llm"
SESSIONS = [d.date() for d in pd.bdate_range("2026-01-01", "2026-12-31")]
CLOCK = lambda: datetime(2026, 3, 3, 9, 0, tzinfo=IST)      # noqa: E731
IDS = [f"X{k}" for k in range(6)]


def at(h, m, s=0):
    return datetime(2026, 3, 2, h, m, s, tzinfo=IST)


@pytest.mark.parametrize("when, paused", [(at(20, 29, 59), False), (at(20, 30), True), (at(22, 59, 59), True), (at(23, 0), False)])
def test_the_window_is_20_30_to_23_00_ist(when, paused):
    assert bool(gates.pause_reason(now=lambda: when, jobs=lambda: [])) is paused


def test_the_window_is_read_in_ist_and_a_running_job_also_stops():
    assert gates.pause_reason(now=lambda: pd.Timestamp("2026-03-02 15:00:00+00:00").to_pydatetime(), jobs=lambda: [])      # 20:30 IST
    assert "daily_refresh" in gates.pause_reason(now=lambda: at(12, 0), jobs=lambda: ["daily_refresh"])
    assert gates.pause_reason(now=lambda: at(12, 0), jobs=lambda: []) is None


class Model(bk.FakeBackend):
    def __init__(self, *a, **k):
        pass


@pytest.fixture
def real(tmp_path, monkeypatch):
    """The real-backend path with the model replaced by the deterministic fake."""
    monkeypatch.setattr(bk, "TransformersBackend", Model)
    pd.DataFrame([{"id": i, "symbol": "ALPHA", "isin": "INE000A01010", "published_at": "2026-03-02 10:00+05:30",
                   "text": "Alpha Industries Limited has received an order worth Rs 50 crore." if k % 2 == 0 else "Trading window closure."}
                  for k, i in enumerate(IDS)]).to_csv(tmp_path / "in.csv", index=False)
    split = {"test": set(), "tune": set()}

    def run(out, *extra, gate_fn=lambda **k: None, pause_fn=lambda: None, resume=None):
        args = ["--resume", str(resume)] if resume else ["--input", str(tmp_path / "in.csv"), "--symbol-master", str(FIXTURES / "symbol_master.csv"),
                                                          "--out-root", str(tmp_path / out)]
        return job.main([*args, *extra], sessions=SESSIONS, gate_fn=gate_fn, pause_fn=pause_fn, clock=CLOCK, split=split)

    run.dir = tmp_path
    return run


def folder(real, out):
    return next((real.dir / out).iterdir())


def ledger(path):
    return [json.loads(x)["id"] for x in (path / "ledger.jsonl").read_text().splitlines()]


def test_a_real_run_is_gated_with_the_window(real):
    seen = []
    assert real("a", gate_fn=lambda **k: seen.append(k)) == 0
    assert seen == [{"real_backend": True, "real_training": True}]

    def inside(**kw):
        gates.check_gates(**kw, now=lambda: at(21, 0), jobs=lambda: [], ram=lambda: 16.0, vram=lambda: 8.0)
    assert real("b", gate_fn=inside) == job.EXIT_REFUSED and not (real.dir / "b").exists()


def test_a_run_crossing_20_30_stops_between_items_and_the_resume_gives_the_same_table(real, capsys):
    assert real("whole") == 0
    times = iter([at(20, 28), at(20, 29), at(20, 29, 59), at(20, 30)])
    assert real("cut", pause_fn=lambda: gates.pause_reason(now=lambda: next(times), jobs=lambda: [])) == 75
    cut = folder(real, "cut")
    assert ledger(cut) == IDS[:3] and not (cut / "events.parquet").exists() and "--resume" in capsys.readouterr().out
    assert real(None, resume=cut) == 0
    assert ledger(cut) == IDS                                                                       # no item twice, none missing
    pd.testing.assert_frame_equal(pd.read_parquet(cut / "events.parquet"), pd.read_parquet(folder(real, "whole") / "events.parquet"))


def test_a_pause_before_the_first_item_leaves_a_resumable_folder(real):
    assert real("p", pause_fn=lambda: "a data job is running") == 75
    path = folder(real, "p")
    assert not (path / "ledger.jsonl").exists() and real(None, resume=path) == 0 and ledger(path) == IDS


def test_a_real_run_pauses_by_default_and_a_dry_run_never_does(real, monkeypatch):
    monkeypatch.setattr(gates, "pause_reason", lambda: "inside the window")
    assert real("d", pause_fn=None) == 75
    assert real("dry", "--dry-run", pause_fn=None) == 0 and real("dry2", "--dry-run", pause_fn=lambda: "x") == 0
