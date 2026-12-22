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
# the brief's instant, and one no real clock will show: a local-date read passes the first by luck on 22 Dec itself
INSTANTS = [(MORNING, TODAY), (datetime(2031, 3, 4, 20, 0, tzinfo=timezone.utc), date(2031, 3, 5))]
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


@pytest.mark.parametrize("instant, today", INSTANTS)
@pytest.mark.parametrize("name", RUN_INGESTION)
def test_the_default_end_of_an_ingester_is_the_ist_date(monkeypatch, name, instant, today):
    module = importlib.import_module(f"data.{name}")
    seen = {}
    at(monkeypatch, instant)
    monkeypatch.setattr(sys, "argv", [name])
    monkeypatch.setattr(module, "run_ingestion", stop_with(seen))
    with pytest.raises(Stop):
        module.main()
    assert seen["end"] == today


@pytest.mark.parametrize("instant, today", INSTANTS)
def test_the_announcements_default_end_is_the_day_before_the_ist_date(monkeypatch, tmp_path, instant, today):
    from data import ingest_announcements as module
    seen = {}
    at(monkeypatch, instant)
    monkeypatch.setattr(sys, "argv", ["ingest_announcements"])
    monkeypatch.setattr(module, "LOG_DIR", tmp_path)
    monkeypatch.setattr(module.logger, "add", lambda *a, **k: 0)
    monkeypatch.setattr(module, "build_symbol_master", lambda *a, **k: None)
    monkeypatch.setattr(module, "run", stop_with(seen))
    with pytest.raises(Stop):
        module.main()
    assert seen["args"][1] == today - timedelta(days=1)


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


@pytest.mark.parametrize("instant, today", INSTANTS)
def test_the_nsdl_audit_uses_the_ist_date(monkeypatch, instant, today):
    from data import audit_nsdl_absent_sessions as module
    from features.blocks import flows
    seen = {}
    at(monkeypatch, instant)
    monkeypatch.setattr(module, "trading_sessions", lambda: [module.FIRST_DAILY, module.FIRST_DAILY + timedelta(days=1)])
    monkeypatch.setattr(flows, "load_fpi_daily", lambda: pd.DataFrame({"date": [module.FIRST_DAILY + timedelta(days=1)], "net_cr": [1.0]}))
    monkeypatch.setattr(module, "_page_for", stop_with(seen))
    with pytest.raises(Stop):
        module.run(delay=0)
    assert seen["args"][2] == today


@pytest.mark.parametrize("instant, today", INSTANTS)
def test_the_repo_rate_series_ends_on_the_ist_date(monkeypatch, tmp_path, instant, today):
    from data import build_repo_rate as module
    seen = {}
    at(monkeypatch, instant)
    monkeypatch.setattr(module, "OUTPUT_PATH", tmp_path / "repo.parquet")
    monkeypatch.setattr(module, "build_daily_series", stop_with(seen))
    with pytest.raises(Stop):
        module.main()
    assert seen["args"][1] == today


def test_corporate_actions_take_the_year_from_the_ist_date(monkeypatch, tmp_path):
    from data import ingest_corporate_actions as module
    at(monkeypatch, NEW_YEAR)
    assert module._today() == date(2027, 1, 1)
    pd.DataFrame({"SYMBOL": ["AAA"], "SERIES": ["EQ"]}).to_parquet(tmp_path / "2026-12-31.parquet")
    monkeypatch.setattr(module, "BHAVCOPY_DIR", tmp_path)
    assert module.get_universe_from_bhavcopy()["AAA"] == (2025, 2027)


# ---- job state, run ids, run folders ----------------------------------------------------------------------------------------------------------------
def test_job_state_stamps_carry_the_ist_offset_and_the_run_id_is_ist(monkeypatch):
    from scripts import run_job as rj
    at(monkeypatch, MORNING)
    assert rj.now_iso() == "2026-12-22T11:13:00+05:30"
    assert rj.new_run_id() == "20261222_111300"


def test_the_job_childs_exit_file_is_stamped_in_ist(tmp_path):
    import json, os, subprocess
    from scripts import run_job as rj
    script = tmp_path / "ok.py"
    script.write_text("pass\n", encoding="utf-8")
    exit_file = tmp_path / "exit.json"
    env = dict(os.environ, LYNX_JOB_EXIT_FILE=str(exit_file), LYNX_JOB_RUN_ID="r1")
    subprocess.run([sys.executable, "-c", rj._BOOT, "script", str(script)], env=env, cwd=str(rj.REPO), check=True, capture_output=True, timeout=120)
    ended = datetime.fromisoformat(json.loads(exit_file.read_text(encoding="utf-8"))["ended_at"])
    assert ended.utcoffset() == timedelta(hours=5, minutes=30) and abs(ended - datetime.now(timezone.utc)) < timedelta(minutes=5)


def test_an_old_state_file_with_naive_stamps_is_still_read(monkeypatch, tmp_path):
    import json
    from scripts import run_job as rj
    monkeypatch.setattr(rj, "STATE_DIR", tmp_path)
    old = {"name": "old", "run_id": "20261216_123541", "state": "succeeded", "started_at": "2026-12-16T12:35:41", "ended_at": "2026-12-16T12:46:22"}
    rj.state_path("old").write_text(json.dumps(old), encoding="utf-8")
    st = rj.refresh("old")
    assert st["ended_at"] == old["ended_at"] and "2026-12-16T12:46:22" in rj.one_line(st)


def test_the_pretraining_run_folder_name_is_ist(monkeypatch):
    pytest.importorskip("torch")
    from scripts import prism_pretrain as pp
    at(monkeypatch, MORNING)
    assert pp.run_folder_name() == "20261222_111300"


def test_the_fold_config_hash_is_unchanged_so_the_fold_2015_checkpoint_stays_resumable():
    pytest.importorskip("torch")
    from prism import train
    cfg = train.FoldConfig(fold=2015, cutoff=date(2014, 12, 31), first_fold=True)
    assert cfg.config_hash() == "e221c280906564e4011cb8d58f07f30f06744df1d407f5dc98262dafe12e0347"


# ---- log stamps and the no-GPU window -----------------------------------------------------------------------------------------------------------------
def test_the_ingestion_log_file_name_and_line_times_are_ist(monkeypatch, tmp_path):
    import logging
    from data import ingest_common
    at(monkeypatch, datetime(2031, 3, 4, 20, 0, tzinfo=timezone.utc))        # 01:30 IST on 5 Mar
    log = ingest_common.get_logger("tz1_probe", tmp_path)
    try:
        assert [p.name for p in tmp_path.glob("*.log")] == ["tz1_probe_20310305_013000.log"]
        record = logging.LogRecord("tz1_probe", logging.INFO, "", 0, "x", None, None)
        record.created = datetime(2031, 3, 4, 20, 0, tzinfo=timezone.utc).timestamp()
        assert log.handlers[0].format(record).startswith("01:30:00")
    finally:
        for handler in list(log.handlers):
            handler.close()
            log.removeHandler(handler)


def ist_at(hour, minute, second=0):
    return lambda: datetime(2027, 1, 8, hour, minute, second, tzinfo=ist_clock.IST)


def open_gates(**kw):
    pytest.importorskip("psutil")
    from prism import gates
    gates.check_gates(job_state=lambda n: None, gpu_other_mb=lambda: 0.0, free_ram_gb=lambda: 16.0, **kw)


@pytest.mark.parametrize("hour, minute, second", [(20, 30, 0), (21, 45, 0), (22, 59, 59)])
def test_a_real_fold_is_refused_inside_the_no_gpu_window(hour, minute, second):
    from prism import gates
    with pytest.raises(gates.GateRefusal, match="20:30"):
        open_gates(real_fold=True, now=ist_at(hour, minute, second))


@pytest.mark.parametrize("hour, minute, second", [(20, 29, 59), (23, 0, 0), (9, 0, 0)])
def test_a_real_fold_starts_outside_the_window(hour, minute, second):
    open_gates(real_fold=True, now=ist_at(hour, minute, second))


def test_the_window_reads_ist_even_from_a_clock_in_another_zone():
    from prism import gates
    with pytest.raises(gates.GateRefusal):
        open_gates(real_fold=True, now=lambda: datetime(2027, 1, 8, 15, 30, tzinfo=timezone.utc))      # 21:00 IST


def test_the_window_does_not_apply_to_a_smoke_or_an_unmarked_call():
    open_gates(now=ist_at(21, 0))


@pytest.mark.parametrize("argv, real", [(["--fold", "2015", "--i-am-lead"], True), (["--smoke"], False)])
def test_the_pretraining_script_marks_a_real_fold_for_the_gate(monkeypatch, argv, real):
    pytest.importorskip("torch")
    from scripts import prism_pretrain as pp
    seen = {}
    monkeypatch.setattr(pp.tracking, "require_mlflow", lambda: None)
    monkeypatch.setattr(pp.gates, "check_gates", stop_with(seen))
    with pytest.raises(Stop):
        pp.main([*argv, "--device", "cpu"])
    assert seen["real_fold"] is real
