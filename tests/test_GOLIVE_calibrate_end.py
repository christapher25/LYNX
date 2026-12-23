"""GOLIVE-CAL: calibrate builds its never-rebuilt file only when the last week it scores ends exactly on --to and the adjusted prices reach it.
Synthetic sessions, models and price files only; the week selection and the adjusted-date read are M4Provider's own."""
import importlib.util
import json
from pathlib import Path

import pandas as pd
import pytest

import config
from scripts import run_forward_log as rfl
from vanta import forward_log as fl

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("r24_core_for_golive", ROOT / "tests" / "test_R24-1_forward_log.py")
A = importlib.util.module_from_spec(spec)
spec.loader.exec_module(A)

END = "2026-12-24"                                   # a Thursday: Friday 25 December is a holiday
SESSIONS = pd.bdate_range("2026-12-01", END)


class Provider(rfl.M4Provider):
    """M4Provider with preset sessions and synthetic features."""

    def __init__(self, sessions):
        super().__init__(work_dir=Path("unused"))
        self._sessions = pd.DatetimeIndex(sessions)

    def require_refresh(self, *a, **k):          # synthetic folders have no refresh record; the gate: tests/test_DECIDE_GATE.py
        return []

    def features(self, T, h):
        return A.FakeProvider().features(T, h)

    def regime(self, T, h):
        return A.FakeProvider().regime(T, h)


@pytest.fixture
def run(tmp_path, monkeypatch, capsys):
    adjusted, bhav = tmp_path / "adjusted", tmp_path / "bhavcopy"
    adjusted.mkdir()
    bhav.mkdir()
    monkeypatch.setattr(config, "ADJUSTED_PRICES_DIR", adjusted)
    monkeypatch.setattr(config, "BHAVCOPY_DIR", bhav)
    root = tmp_path / "forward_log"
    store = fl.ModelStore(root / "models", cols=A.COLS, loader=A.load_linear)
    store.fit(2027, lambda h, r, s, d: d.write_text(json.dumps({"w": [(s + 1) * 0.1, 0.05]}), encoding="utf-8"), A.good_panel())

    def go(sessions=SESSIONS, adjusted_to=END, to=END):
        for d in sessions:
            (bhav / f"{d.date()}.parquet").touch()
        if adjusted_to:
            # one delisted symbol ending early: the panel's last date is the newest of all files
            pd.DataFrame({"DATE": pd.bdate_range("2026-11-02", "2026-11-30")}).to_parquet(adjusted / "OLD.parquet")
            pd.DataFrame({"DATE": pd.bdate_range("2026-12-01", adjusted_to)}).to_parquet(adjusted / "AAA.parquet")
        code = rfl.main(["--root", str(root), "calibrate", "--from", "2026-12-01", "--to", to],
                        provider=Provider(sessions), guard=None, cols=A.COLS, loader=A.load_linear)
        return code, capsys.readouterr(), root / "calibration"

    return go


def nothing_written(cal):
    return not cal.exists() or not list(cal.iterdir())


def test_the_normal_case_builds_the_file_to_the_stated_week(run):
    code, out, cal = run()
    assert code == 0 and "calibration hash" in out.out
    assert json.loads((cal / "manifest.json").read_text(encoding="utf-8"))["last_week"] == END


@pytest.mark.parametrize("last, found", [("2026-12-23", "2026-12-23"), ("2026-12-22", "2026-12-22")])
def test_a_missing_last_day_or_an_early_run_is_refused_and_names_the_file(run, last, found):
    code, out, cal = run(sessions=pd.bdate_range("2026-12-01", last), adjusted_to=last)
    assert code == 2 and nothing_written(cal)
    assert f"the last week it would score ends on {found}" in out.err and f"{END}.parquet is missing" in out.err


def test_a_to_date_that_is_not_the_last_session_of_its_week_is_refused(run):
    code, out, cal = run(to="2026-12-23")
    assert code == 2 and nothing_written(cal)
    assert "ends on 2026-12-18" in out.err and "is missing" not in out.err


def test_no_week_at_all_is_refused(run):
    code, out, cal = run(sessions=pd.bdate_range("2026-11-02", "2026-11-30"), adjusted_to="2026-11-30")
    assert code == 2 and nothing_written(cal) and "no week" in out.err


@pytest.mark.parametrize("adjusted_to, says", [("2026-12-23", "end on 2026-12-23"), (None, "no adjusted price file")])
def test_adjusted_prices_that_do_not_reach_the_to_date_are_refused(run, adjusted_to, says):
    code, out, cal = run(adjusted_to=adjusted_to)
    assert code == 2 and nothing_written(cal) and says in out.err and f"{END}.parquet" in out.err
