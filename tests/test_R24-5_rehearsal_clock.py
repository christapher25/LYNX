"""R24-5: the rehearsal hides prices after its clock. The live guard in fl.decide ("prices after T are on disk") stays; the rehearsal driver hands each
step a clock view of the provider whose last_price_date() is the last session on or before the step's clock. Fakes only."""
import importlib.util
import re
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


D = _load("r24_5_dev", "tests/test_R24-2_rehearsal.py")
R = D.R
CAL = D.CAL                                                       # 2026-01-01 .. 2026-12-11 weekdays, minus 2026-09-14 and 2026-10-02 (holidays)
NOW = datetime(2026, 12, 11, 10, 0, 0)


class DiskEndProvider(D.StubProvider):
    """As in reality: the files on disk run months past the weeks being rehearsed."""

    def last_price_date(self):
        return CAL[-1]


@pytest.fixture
def real(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "FORWARD_LOG_DIR", tmp_path / "data" / "forward_log")
    return tmp_path / "data" / "forward_log"


def view(day, hhmm="20:00", provider=None):
    return R.ClockView(provider or DiskEndProvider(), R.at(pd.Timestamp(day), hhmm))


# ---------------------------------------------------------------------------------------------------------------- the view
def test_the_clock_exactly_on_a_session_gives_that_session():
    assert view("2026-09-04").last_price_date() == pd.Timestamp("2026-09-04")
    assert view("2026-09-04", "00:00").last_price_date() == pd.Timestamp("2026-09-04")


def test_the_clock_on_a_holiday_or_a_weekend_gives_the_session_before():
    assert view("2026-09-14").last_price_date() == pd.Timestamp("2026-09-11")           # Monday holiday
    assert view("2026-09-05").last_price_date() == pd.Timestamp("2026-09-04")           # Saturday
    assert view("2026-10-02").last_price_date() == pd.Timestamp("2026-10-01")           # holiday on a Friday


def test_the_view_is_never_later_than_the_clock_on_any_day_of_the_calendar():
    for d in pd.date_range("2026-01-01", "2026-12-11"):
        got = view(d).last_price_date()
        assert got <= d.normalize() and got == CAL[CAL <= d][-1], d


def test_a_clock_before_the_first_session_gives_a_date_that_makes_decide_refuse_as_stale():
    got = view("2025-12-01").last_price_date()
    assert got < CAL[0] and got < pd.Timestamp("2026-01-01")


def test_the_view_never_returns_the_real_disk_end():
    assert DiskEndProvider().last_price_date() == pd.Timestamp("2026-12-11")
    assert view("2026-09-04").last_price_date() != DiskEndProvider().last_price_date()


def test_every_other_method_delegates_unchanged():
    p = DiskEndProvider()
    v = view("2026-09-04", provider=p)
    assert v.sessions() is p.sessions() and v.sessions(upto=pd.Timestamp("2026-10-01")) is p.sessions()
    assert v.universe_available(2026) is p.universe_available(2026) and v.inputs_fresh(pd.Timestamp("2026-09-04")) is p.inputs_fresh(None)
    pd.testing.assert_frame_equal(v.features(pd.Timestamp("2026-09-04"), 20), p.features(pd.Timestamp("2026-09-04"), 20))
    assert v.regime(pd.Timestamp("2026-09-04"), 20) == p.regime(pd.Timestamp("2026-09-04"), 20)
    assert v.work_dir is p.work_dir                                                      # plain attributes too


def test_the_view_follows_the_clock_it_was_given_not_the_wall_clock():
    a, b = view("2026-09-04"), view("2026-10-09")
    assert a.last_price_date() == pd.Timestamp("2026-09-04") and b.last_price_date() == pd.Timestamp("2026-10-09")


# ---------------------------------------------------------------------------------------------------------------- the steps
class Hybrid:
    """The real run_forward_log.main for go-live and decide (so fl.decide's own guard runs); a recorder for every other step."""

    def __init__(self, real_main):
        self.real, self.calls = real_main, []

    def __call__(self, argv, **kw):
        cmd = next(a for a in argv if a in ("fit-models", "calibrate", "mature-calibration", "go-live", "decide", "mature", "recheck", "interim",
                                            "verify-chain"))
        self.calls.append(cmd)
        if cmd in ("go-live", "decide"):
            return self.real(argv, **kw)
        return 0


def _run(tmp_path, monkeypatch, view_on=True):
    real_main = R.rfl.main
    h = Hybrid(real_main)
    monkeypatch.setattr(R.rfl, "main", h)
    if not view_on:
        monkeypatch.setattr(R, "ClockView", lambda provider, clock: provider)                 # the mutant: no view at all
    code = R.main(["--out-base", str(tmp_path / "base"), "--model-year", "2026"], provider_factory=DiskEndProvider, now=NOW, m4_rows=lambda T, h_: None)
    sub = next((tmp_path / "base").iterdir())
    return code, h, (sub / "rehearsal_report.md").read_text(encoding="utf-8")


def test_decide_gets_past_the_price_guard_with_the_disk_end_months_after_the_weeks(tmp_path, monkeypatch, real):
    code, h, text = _run(tmp_path, monkeypatch)
    assert "prices after T are on disk" not in text.split("## What the rehearsal does not test")[0]      # the live guard did not fire
    assert "decide 2026-09-04" in text and h.calls[:4] == ["fit-models", "calibrate", "mature-calibration", "go-live"]
    first = text.split("### decide 2026-09-04", 1)[1].split("###", 1)[0]
    assert "no models for 2026" in first                                                       # it reached the checks that come after the guard


def test_without_the_view_decide_is_refused_exactly_as_in_the_real_run(tmp_path, monkeypatch, real):
    code, h, text = _run(tmp_path, monkeypatch, view_on=False)
    assert code == 1 and "prices after T are on disk (last price date 2026-12-11 > 2026-09-04)" in text


def test_go_live_and_the_later_steps_get_a_view_only_where_a_clock_is_set(tmp_path, monkeypatch, real):
    seen = []

    def spy(argv, **kw):
        seen.append((next(a for a in argv if a in ("fit-models", "calibrate", "mature-calibration", "go-live", "decide", "mature", "recheck",
                                                  "interim", "verify-chain")), kw.get("clock"), kw.get("provider")))
        return 0
    monkeypatch.setattr(R.rfl, "main", spy)
    R.main(["--out-base", str(tmp_path / "base"), "--model-year", "2026"], provider_factory=DiskEndProvider, now=NOW, m4_rows=lambda T, h_: None)
    for cmd, clock, provider in seen:
        if clock is not None:
            assert isinstance(provider, R.ClockView), cmd
            assert provider.last_price_date() <= pd.Timestamp(clock().date()), cmd
        else:
            assert not isinstance(provider, R.ClockView), cmd                                 # steps on the real clock see the real provider


# ---------------------------------------------------------------------------------------------------------------- the report and the live guard
def test_the_report_says_what_the_rehearsal_does_not_test(tmp_path, monkeypatch, real):
    monkeypatch.setattr(R.rfl, "main", D.Recorder())
    R.main(["--out-base", str(tmp_path / "base"), "--model-year", "2026"], provider_factory=DiskEndProvider, now=NOW, m4_rows=lambda T, h_: None)
    text = (next((tmp_path / "base").iterdir()) / "rehearsal_report.md").read_text(encoding="utf-8")
    assert "## What the rehearsal does not test" in text
    section = text.split("## What the rehearsal does not test", 1)[1]
    assert "prices after T" in section and "clock view" in section and "test_decide_refuses_when_prices_after_T_are_on_disk" in section


def test_the_named_covering_test_exists():
    assert "def test_decide_refuses_when_prices_after_T_are_on_disk" in (ROOT / "tests" / "test_R24-1_forward_log.py").read_text(encoding="utf-8")


def test_the_live_guard_in_forward_log_is_unchanged():
    src = (ROOT / "vanta" / "forward_log.py").read_text(encoding="utf-8")
    assert 'last = pd.Timestamp(provider.last_price_date()).normalize()' in src
    assert 'if last > T:\n        raise Refused(f"prices after T are on disk (last price date {last.date()} > {T.date()})")' in src.replace("\r\n", "\n")
    run_src = (ROOT / "scripts" / "run_forward_log.py").read_text(encoding="utf-8")
    assert "ClockView" not in run_src and "ClockView" not in src


def test_the_rehearsal_driver_is_the_only_place_with_a_clock_view():
    hits = [str(p.relative_to(ROOT)) for p in (ROOT / "scripts").rglob("*.py") if re.search(r"class ClockView", p.read_text(encoding="utf-8", errors="ignore"))]
    assert hits == ["scripts\\rehearse_forward_log.py"] or hits == ["scripts/rehearse_forward_log.py"]
