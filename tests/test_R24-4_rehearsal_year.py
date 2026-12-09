"""R24-4: the rehearsal refuses up front (exit 2, before fit-models) when its model year cannot work: (a) the year of a chosen decision week differs from
--model-year (decide() loads the models of T.year), or (b) the session calendar does not reach the first session of --model-year (m4_training refuses).
The default --model-year is the year of the chosen weeks. The report records the refusal as step 0. Fakes only."""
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


D = _load("r24_4_dev", "tests/test_R24-2_rehearsal.py")
R = D.R
NOW = datetime(2026, 12, 11, 10, 0, 0)


@pytest.fixture
def real(tmp_path, monkeypatch):
    d = tmp_path / "data" / "forward_log"
    monkeypatch.setattr(config, "FORWARD_LOG_DIR", d)
    return d


def _sub(tmp_path):
    subs = list((tmp_path / "base").iterdir())
    assert len(subs) == 1
    return subs[0]


def test_weeks_in_2026_with_model_year_2027_are_refused_before_fit_models_runs(tmp_path, monkeypatch, real, capsys):
    code, rec = D.run(tmp_path, monkeypatch, extra=["--model-year", "2027"])
    assert code == 2 and rec.calls == []
    err = capsys.readouterr().err
    assert "2027" in err and "2026" in err and "refused" in err


def test_the_refusal_is_recorded_as_step_0_in_the_report(tmp_path, monkeypatch, real):
    D.run(tmp_path, monkeypatch, extra=["--model-year", "2027"])
    text = (_sub(tmp_path) / "rehearsal_report.md").read_text(encoding="utf-8")
    assert "| 0 |" in text and "2027" in text and "2026" in text and "fit-models" not in text.split("## Steps", 1)[1].split("###")[0]


def test_weeks_in_2026_with_model_year_2026_proceed(tmp_path, monkeypatch, real):
    code, rec = D.run(tmp_path, monkeypatch, extra=["--model-year", "2026"])
    assert code == 0 and rec.calls[0][0] == "fit-models" and rec.calls[0][1][-2:] == ["--year", "2026"]


def test_the_default_model_year_is_the_year_of_the_chosen_weeks(tmp_path, monkeypatch, real):
    code, rec = D.run(tmp_path, monkeypatch)
    assert code == 0
    fit = rec.calls[0][1]
    assert fit[-2:] == ["--year", "2026"]
    cal = next(c for c in rec.calls if c[0] == "calibrate")[1]
    assert cal[cal.index("--model-year") + 1] == "2026"


def test_a_calendar_ending_before_the_model_year_is_refused_and_named(tmp_path, monkeypatch, real, capsys):
    code, rec = D.run(tmp_path, monkeypatch, extra=["--model-year", "2027"])
    assert code == 2 and rec.calls == []
    assert "calendar" in capsys.readouterr().err                       # the calendar ends 2026-12-11, before 2027


def test_check_b_alone_the_weeks_match_the_model_year_but_the_calendar_ends_before_it():
    cal = pd.bdate_range("2026-01-01", "2026-12-11")
    weeks = [(pd.Timestamp("2027-01-08"), pd.Timestamp("2027-01-15"), [])]
    problems = R.preflight_problems(weeks, cal, 2027)
    assert len(problems) == 1 and "calendar" in problems[0] and "2027" in problems[0]


def test_check_a_alone_the_calendar_reaches_the_year_but_a_week_is_in_another_year():
    cal = pd.bdate_range("2026-01-01", "2027-03-31")
    weeks = [(pd.Timestamp("2026-12-25"), pd.Timestamp("2027-01-01"), []), (pd.Timestamp("2027-01-08"), pd.Timestamp("2027-01-15"), [])]
    problems = R.preflight_problems(weeks, cal, 2026)
    assert len(problems) == 1 and "2027-01-08" in problems[0] and "2026" in problems[0]
    assert R.preflight_problems(weeks[:1], cal, 2026) == []


def test_weeks_that_span_a_year_end_are_refused_by_the_default_year(tmp_path, monkeypatch, real, capsys):
    long_cal = pd.bdate_range("2026-01-01", "2027-03-31")

    class Long(D.StubProvider):
        def sessions(self, upto=None):
            return long_cal
    monkeypatch.setattr(R.rfl, "main", D.Recorder())
    code = R.main(["--out-base", str(tmp_path / "base"), "--window-start", "2026-12-01", "--window-end", "2027-01-31", "--weeks", "6"],
                  provider_factory=Long, now=NOW, m4_rows=lambda T, h: None)
    assert code == 2 and "year" in capsys.readouterr().err


def test_a_refusal_writes_nothing_outside_its_own_folder(tmp_path, monkeypatch, real):
    before = D.snap(real.parent)
    D.run(tmp_path, monkeypatch, extra=["--model-year", "2027"])
    assert D.snap(real.parent) == before and not real.exists()
    assert [p.name for p in (tmp_path / "base").iterdir()] == ["20261211T100000"]
