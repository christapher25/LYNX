"""TESTER edge cases for R24-5 (rehearsal ClockView). Fakes only."""
import copy
import importlib.util
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


T5 = _load("r24_5_tester_base", "tests/test_R24-5_rehearsal_clock.py")
R, D, CAL, NOW, config = T5.R, T5.D, T5.CAL, T5.NOW, T5.config


class RealLike(T5.DiskEndProvider):
    """Like M4Provider: sessions() = the days of the files (ends at `files_end`); sessions(upto) = those plus the holiday-list days to `upto`."""
    files_end = pd.Timestamp("2026-09-02")

    def sessions(self, upto=None):
        return CAL if upto is not None else CAL[CAL <= self.files_end]


def v(day, hhmm="20:00", provider=None):
    return R.ClockView(provider or RealLike(), R.at(pd.Timestamp(day), hhmm))


def test_view_uses_the_files_only_calendar_not_the_holiday_extended_one():
    """With files only to 09-02, a clock on 09-04 must NOT see 09-04 (a holiday-list day that has no price file)."""
    assert v("2026-09-04").last_price_date() == pd.Timestamp("2026-09-02")


def test_every_clocked_step_sees_exactly_its_own_session_on_each_decision_week():
    seen = []

    def spy(argv, **kw):
        if kw.get("clock") is not None:
            seen.append((argv, kw["clock"](), kw["provider"].last_price_date()))
        return 0
    import pytest as _p
    mp = _p.MonkeyPatch()
    try:
        mp.setattr(R.rfl, "main", spy)
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            mp.setattr(config, "FORWARD_LOG_DIR", Path(d) / "fl")
            R.main(["--out-base", str(Path(d) / "base"), "--model-year", "2026"], provider_factory=T5.DiskEndProvider, now=NOW, m4_rows=lambda T, h_: None)
    finally:
        mp.undo()
    decides = [s for s in seen if "decide" in s[0]]
    assert decides
    for argv, clk, last in decides:
        T = pd.Timestamp(argv[argv.index("--date") + 1])
        assert last == T, (argv, last)


def test_clock_late_in_the_day_and_just_after_midnight_use_the_calendar_date():
    assert v("2026-09-04", "23:59", T5.DiskEndProvider()).last_price_date() == pd.Timestamp("2026-09-04")
    assert v("2026-09-05", "00:01", T5.DiskEndProvider()).last_price_date() == pd.Timestamp("2026-09-04")


def test_empty_calendar_gives_the_sentinel_without_crashing():
    class Empty(T5.DiskEndProvider):
        def sessions(self, upto=None):
            return pd.DatetimeIndex([])
    assert v("2026-09-04", provider=Empty()).last_price_date() == pd.Timestamp("1900-01-01")


def test_the_result_is_a_normalized_timestamp():
    got = v("2026-09-04").last_price_date()
    assert isinstance(got, pd.Timestamp) and got == got.normalize() and got.tzinfo is None


def test_a_view_does_not_mutate_or_cache_the_provider():
    p = T5.DiskEndProvider()
    a = R.ClockView(p, R.at(pd.Timestamp("2026-09-04"), "20:00"))
    a.last_price_date()
    assert p.last_price_date() == CAL[-1]
    assert R.ClockView(p, R.at(pd.Timestamp("2026-10-09"), "20:00")).last_price_date() == pd.Timestamp("2026-10-09")


def test_the_view_has_no_other_overridden_methods():
    own = {k for k in vars(R.ClockView) if not k.startswith("__")}
    assert own == {"last_price_date", "require_refresh"}          # DECIDE-GATE: a past week has no record of its own day


def test_decide_guard_text_and_order_unchanged_in_live_code():
    import re
    src = (ROOT / "vanta" / "forward_log.py").read_text(encoding="utf-8").replace("\r\n", "\n")
    i = src.index("last = pd.Timestamp(provider.last_price_date()).normalize()")
    blk = src[i:i + 500]
    assert blk.index("prices after T are on disk") < blk.index("stale input")
    assert len(re.findall("last_price_date", src)) == 2          # the guard and one docstring mention: no new comparison with the disk end was added


# ----- known gaps (INFO), pinned so a change shows up
def test_KNOWN_GAP_an_unsorted_calendar_gives_the_last_listed_not_the_latest(  ):
    """INFO: before[-1] assumes sorted sessions. M4Provider's are sorted (capped_sessions); a fake that is not would get a wrong day."""
    class Unsorted(T5.DiskEndProvider):
        def sessions(self, upto=None):
            return pd.DatetimeIndex(["2026-09-04", "2026-09-01"])
    assert v("2026-09-04", provider=Unsorted()).last_price_date() == pd.Timestamp("2026-09-01")


def test_KNOWN_GAP_copying_a_view_recurses_forever():
    """INFO: __getattr__ without a guard on _provider; nothing copies or pickles the view today (steps run in-process)."""
    with pytest.raises(RecursionError):
        copy.copy(v("2026-09-04"))
