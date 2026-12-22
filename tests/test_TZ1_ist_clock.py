"""TZ-1: "today" is the IST date whatever the laptop's zone. The instant is fixed at the one UTC source data.ist_clock reads."""
import importlib
import sys
from datetime import date, datetime, timedelta, timezone

import pandas as pd
import pytest

from data import ist_clock

# 05:43 UTC is 11:13 IST on 22 Dec, while the laptop (US Central) still says 21 Dec
MORNING = datetime(2026, 12, 22, 5, 43, tzinfo=timezone.utc)
NEW_YEAR = datetime(2026, 12, 31, 20, 0, tzinfo=timezone.utc)      # 01:30 IST on 1 Jan 2027
TODAY = date(2026, 12, 22)
RUN_INGESTION = ["ingest_bhavcopy", "ingest_bhavdata", "ingest_fno_ban", "ingest_fno_bhavcopy", "ingest_indices", "ingest_price_band_hits", "ingest_sec_list"]


class Stop(Exception):
    pass


def at(monkeypatch, instant):
    monkeypatch.setattr(ist_clock, "_utcnow", lambda: instant)


def stop_with(seen):
    def capture(*args, **kwargs):
        seen.update(kwargs)
        seen["args"] = args
        raise Stop
    return capture


def test_now_ist_carries_the_ist_offset_and_today_is_the_ist_date(monkeypatch):
    at(monkeypatch, MORNING)
    assert ist_clock.now_ist().utcoffset() == timedelta(hours=5, minutes=30) and ist_clock.now_ist().hour == 11
    assert ist_clock.today_ist() == TODAY


def test_the_real_clock_source_is_aware_utc():
    assert ist_clock._utcnow().utcoffset() == timedelta(0)


@pytest.mark.parametrize("name", RUN_INGESTION)
def test_the_default_end_of_an_ingester_is_the_ist_date(monkeypatch, name):
    module = importlib.import_module(f"data.{name}")
    seen = {}
    at(monkeypatch, MORNING)
    monkeypatch.setattr(sys, "argv", [name])
    monkeypatch.setattr(module, "run_ingestion", stop_with(seen))
    with pytest.raises(Stop):
        module.main()
    assert seen["end"] == TODAY


def test_the_announcements_default_end_is_the_day_before_the_ist_date(monkeypatch, tmp_path):
    from data import ingest_announcements as module
    seen = {}
    at(monkeypatch, MORNING)
    monkeypatch.setattr(sys, "argv", ["ingest_announcements"])
    monkeypatch.setattr(module, "LOG_DIR", tmp_path)
    monkeypatch.setattr(module.logger, "add", lambda *a, **k: 0)
    monkeypatch.setattr(module, "build_symbol_master", lambda *a, **k: None)
    monkeypatch.setattr(module, "run", stop_with(seen))
    with pytest.raises(Stop):
        module.main()
    assert seen["args"][1] == date(2026, 12, 21)


def test_the_nsdl_default_end_is_the_ist_date(monkeypatch, tmp_path):
    from data import ingest_nsdl_fpi as module
    seen = {}
    at(monkeypatch, NEW_YEAR)
    monkeypatch.setattr(module, "get_logger", lambda *a, **k: None)
    monkeypatch.setattr(module, "Manifest", lambda *a, **k: None)
    monkeypatch.setattr(module, "NSDL_FPI_DIR", tmp_path)
    monkeypatch.setattr(module, "_months", stop_with(seen))
    with pytest.raises(Stop):
        module.run()
    assert seen["args"][1] == date(2027, 1, 1)


def test_the_nsdl_audit_uses_the_ist_date(monkeypatch):
    from data import audit_nsdl_absent_sessions as module
    from features.blocks import flows
    seen = {}
    at(monkeypatch, MORNING)
    monkeypatch.setattr(module, "trading_sessions", lambda: [module.FIRST_DAILY, module.FIRST_DAILY + timedelta(days=1)])
    monkeypatch.setattr(flows, "load_fpi_daily", lambda: pd.DataFrame({"date": [module.FIRST_DAILY + timedelta(days=1)], "net_cr": [1.0]}))
    monkeypatch.setattr(module, "_page_for", stop_with(seen))
    with pytest.raises(Stop):
        module.run(delay=0)
    assert seen["args"][2] == TODAY


def test_the_repo_rate_series_ends_on_the_ist_date(monkeypatch, tmp_path):
    from data import build_repo_rate as module
    seen = {}
    at(monkeypatch, MORNING)
    monkeypatch.setattr(module, "OUTPUT_PATH", tmp_path / "repo.parquet")
    monkeypatch.setattr(module, "build_daily_series", stop_with(seen))
    with pytest.raises(Stop):
        module.main()
    assert seen["args"][1] == TODAY


def test_corporate_actions_take_the_year_from_the_ist_date(monkeypatch, tmp_path):
    from data import ingest_corporate_actions as module
    at(monkeypatch, NEW_YEAR)
    assert module._today() == date(2027, 1, 1)
    pd.DataFrame({"SYMBOL": ["AAA"], "SERIES": ["EQ"]}).to_parquet(tmp_path / "2026-12-31.parquet")
    monkeypatch.setattr(module, "BHAVCOPY_DIR", tmp_path)
    assert module.get_universe_from_bhavcopy()["AAA"] == (2025, 2027)
