"""TESTER edge cases for R24-4 (rehearsal preflight: model year vs weeks and calendar). Fakes only."""
import importlib.util
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd
import pytest

import config

ROOT = Path(__file__).resolve().parents[1]


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / file)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


D = _load("r24_4_tester_dev", "tests/test_R24-2_rehearsal.py")
R = D.R


@pytest.fixture
def real(tmp_path, monkeypatch):
    d = tmp_path / "data" / "forward_log"
    monkeypatch.setattr(config, "FORWARD_LOG_DIR", d)
    return d


def W(d):
    t = pd.Timestamp(d)
    return (t, t + pd.Timedelta(days=7), [])


# ------------------------------------------------------------------------------------------------------------ the calendar boundary
def test_the_calendar_must_reach_the_first_day_of_the_year_not_the_first_session():
    weeks = [W("2026-02-06")]
    assert R.preflight_problems(weeks, pd.DatetimeIndex(["2025-12-31"]), 2026)                  # ends the day before: refused
    assert R.preflight_problems(weeks, pd.DatetimeIndex(["2026-01-01"]), 2026) == []            # ends on Jan 1: m4_training accepts (>=)
    assert R.preflight_problems(weeks, pd.DatetimeIndex(["2026-01-02"]), 2026) == []
    assert R.preflight_problems(weeks, pd.bdate_range("2026-01-01", "2026-12-31"), 2026) == []


def test_it_agrees_with_m4_training_on_the_same_boundary():
    """The preflight must use the very test m4_training uses: sessions[-1] >= Jan 1 of the year."""
    import inspect
    from scripts import run_forward_log as rfl
    assert "sessions[-1] >= first" in inspect.getsource(rfl.m4_training)
    for last in ("2025-12-30", "2025-12-31", "2026-01-01", "2026-01-05"):
        cal = pd.DatetimeIndex([last])
        refuses = bool(R.preflight_problems([W("2026-03-06")], cal, 2026))
        assert refuses == (pd.Timestamp(last) < pd.Timestamp("2026-01-01")), last


def test_an_empty_calendar_is_refused_without_crashing():
    problems = R.preflight_problems([W("2026-03-06")], pd.DatetimeIndex([]), 2026)
    assert len(problems) == 1 and "none" in problems[0]


# ------------------------------------------------------------------------------------------------------------ check (a)
def test_every_off_year_week_is_named_and_all_causes_are_reported_together():
    cal = pd.bdate_range("2026-01-01", "2026-12-11")
    weeks = [W("2025-12-26"), W("2026-03-06"), W("2027-01-08"), W("2027-01-15")]
    problems = R.preflight_problems(weeks, cal, 2026)
    assert len(problems) == 1
    for d in ("2025-12-26", "2027-01-08", "2027-01-15"):
        assert d in problems[0]
    assert "2026-03-06" not in problems[0]
    both = R.preflight_problems([W("2027-01-08")], cal, 2027)
    assert len(both) == 1 and "calendar" in both[0]
    both = R.preflight_problems([W("2026-03-06")], cal, 2027)
    assert len(both) == 2                                                                         # a week off the year AND a calendar that ends early


def test_the_decision_date_not_the_label_end_decides_the_year():
    cal = pd.bdate_range("2026-01-01", "2027-03-31")
    week = (pd.Timestamp("2026-12-25"), pd.Timestamp("2027-01-05"), [])                           # decision in 2026, label end in 2027
    assert R.preflight_problems([week], cal, 2026) == []
    assert R.preflight_problems([week], cal, 2027)


# ------------------------------------------------------------------------------------------------------------ the command line
@pytest.mark.parametrize("year", ["1", "1677", "2262", "2263", "3000"])
def test_far_model_years_are_refused_with_exit_2(tmp_path, monkeypatch, real, year):
    code, rec = D.run(tmp_path, monkeypatch, extra=["--model-year", year])
    assert code == 2 and rec.calls == []


@pytest.mark.parametrize("year", ["0", "-5", "99999", "10000000"])
def test_a_model_year_outside_1_to_9999_crashes_instead_of_a_refusal(tmp_path, monkeypatch, real, year):
    """KNOWN_GAP (pins today, LOW): pd.Timestamp(year=...) raises ValueError for these, so the typo gives a traceback (exit 1) instead of the documented
    exit 2 refusal. Nothing has run yet, so it is harmless; the fix is to range-check the year first (or catch ValueError in the preflight)."""
    with pytest.raises(ValueError):
        D.run(tmp_path, monkeypatch, extra=["--model-year", year])


@pytest.mark.parametrize("bad", ["abc", "2026.5", ""])
def test_a_non_integer_model_year_is_an_argparse_error(tmp_path, monkeypatch, real, bad):
    with pytest.raises(SystemExit) as e:
        D.run(tmp_path, monkeypatch, extra=["--model-year", bad])
    assert e.value.code == 2


def test_the_refusal_report_lists_the_weeks_and_every_cause_and_is_the_only_file(tmp_path, monkeypatch, real):
    D.run(tmp_path, monkeypatch, extra=["--model-year", "2027"])
    sub = next((tmp_path / "base").iterdir())
    files = sorted(p.name for p in sub.rglob("*") if p.is_file())
    assert files == ["rehearsal_report.md"], files
    text = (sub / "rehearsal_report.md").read_text(encoding="utf-8")
    assert "Weeks:" in text and "2026-" in text and "calendar" in text and "decide()" in text and "| 0 | preflight" in text


def test_the_refusal_happens_before_any_command_and_the_provider_is_not_asked_to_train(tmp_path, monkeypatch, real):
    code, rec = D.run(tmp_path, monkeypatch, extra=["--model-year", "2025"])
    assert code == 2 and rec.calls == []


def test_a_normal_run_still_proceeds_with_every_step_and_the_year_is_passed_on(tmp_path, monkeypatch, real):
    code, rec = D.run(tmp_path, monkeypatch, extra=["--model-year", "2026"])
    assert code == 0
    assert [c[0] for c in rec.calls][0] == "fit-models" and any(c[0] == "decide" for c in rec.calls)
    assert all("2027" not in " ".join(c[1]) for c in rec.calls)
