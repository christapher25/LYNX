"""R26c: the circuits block on the daily path equals a full rebuild. Synthetic adjusted spines, sec_list and bh files in tmp dirs."""
import subprocess
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from data import incremental as inc
from features.blocks import circuits as cc

SESSIONS = [d.date() for d in pd.bdate_range("2026-01-05", "2026-03-31") if d.date() != date(2026, 1, 26)]
SYMS = ["AAA", "BBB", "CCC", "DDD"]


def band_file(w, i, day_in_file=None):
    d = SESSIONS[i]
    rows = [{"DATE": pd.Timestamp(day_in_file or d), "SYMBOL": s, "SERIES": "EQ", "BAND_PCT": np.nan if s == "BBB" else (5.0 if i % 2 else 10.0),
             "IS_NO_BAND": s == "BBB"} for s in SYMS if s != "DDD"]                    # DDD is never listed
    pd.DataFrame(rows).to_parquet(w / "bands" / f"{d.isoformat()}.parquet")


def hit_file(w, i, day_in_file=None, side="H"):
    d = SESSIONS[i]
    pd.DataFrame([{"DATE": pd.Timestamp(day_in_file or d), "SYMBOL": SYMS[i % 3], "SERIES": "EQ", "HIT": side}]).to_parquet(w / "hits" / f"{d.isoformat()}.parquet")


@pytest.fixture
def world(tmp_path, monkeypatch):
    for n in ("adjusted", "bands", "hits", "features"):
        (tmp_path / n).mkdir()
    monkeypatch.setattr(cc, "ADJUSTED_PRICES_DIR", tmp_path / "adjusted")
    monkeypatch.setattr(cc, "SEC_LIST_DIR", tmp_path / "bands")
    monkeypatch.setattr(cc, "PRICE_BAND_HITS_DIR", tmp_path / "hits")
    monkeypatch.setattr(cc, "CIRCUIT_FEATURES_DIR", tmp_path / "features")
    monkeypatch.setattr(cc, "CIRCUIT_FEATURES_CHECKPOINT", tmp_path / "ckpt.json")
    monkeypatch.setattr(cc, "trading_sessions", lambda: list(SESSIONS))
    monkeypatch.setattr("signals.indicators.list_universe_symbols", lambda: list(SYMS))
    return tmp_path


def lay_out(w, upto, skip=None, no_band=(), no_hit=()):
    for s in SYMS:
        dates = [d for d in SESSIONS[: upto + 1] if d not in (skip or {}).get(s, ())]
        pd.DataFrame({"SYMBOL": s, "DATE": [pd.Timestamp(d) for d in dates], "HIGH": 101.0, "LOW": 99.0, "PREV_CLOSE": 100.0}
                     ).to_parquet(w / "adjusted" / f"{s}.parquet")
    for i in range(upto + 1):
        if i not in no_band and not (w / "bands" / f"{SESSIONS[i].isoformat()}.parquet").exists():
            band_file(w, i)
        if i not in no_hit and not (w / "hits" / f"{SESSIONS[i].isoformat()}.parquet").exists():
            hit_file(w, i)


def check_equals_full(w, monkeypatch, name):
    """A full rebuild from the inputs as they stand now, into a second folder, must equal the incremental folder byte for byte."""
    ref = w / name
    ref.mkdir()
    out = cc.CIRCUIT_FEATURES_DIR
    monkeypatch.setattr(cc, "CIRCUIT_FEATURES_DIR", ref)
    cc.run_circuits_pipeline(resume=False, list_orphans_only=True)
    monkeypatch.setattr(cc, "CIRCUIT_FEATURES_DIR", out)
    assert sorted(p.name for p in out.glob("*.parquet")) == sorted(p.name for p in ref.glob("*.parquet"))
    for p in out.glob("*.parquet"):
        pd.testing.assert_frame_equal(pd.read_parquet(p), pd.read_parquet(ref / p.name), check_exact=True)


def step(w, monkeypatch, i, *, changed=frozenset(), mutate=None, **kw):
    lay_out(w, i - 1, **kw)
    cc.run_circuits_pipeline(resume=False, list_orphans_only=True)
    lay_out(w, i, **kw)
    if mutate:
        mutate()
    r = cc.run_circuits_incremental(SESSIONS[i], changed)
    check_equals_full(w, monkeypatch, "ref")
    return r


def last(symbol):
    return pd.read_parquet(cc.CIRCUIT_FEATURES_DIR / f"{symbol}.parquet").iloc[-1]


@pytest.mark.parametrize("i", [1, 2, 15, 40])
def test_one_incremental_day_equals_the_full_rebuild(world, monkeypatch, i):
    r = step(world, monkeypatch, i)
    assert r["appended"] == len(SYMS) and r["full"] == 0 and r["reasons"] == {}


def test_a_missing_band_or_hit_file_gives_nan_and_a_flag_never_zero(world, monkeypatch):
    r = step(world, monkeypatch, 20, no_band=(19,), no_hit=(20,))
    assert r["full"] == 0
    row = last("AAA")
    assert np.isnan(row["price_band_pct"]) and row["is_missing_circuit_band"] and np.isnan(row["hit_upper_circuit"]) and row["is_missing_circuit_hits"]


def test_a_symbol_absent_from_the_band_file_stays_nan(world, monkeypatch):
    step(world, monkeypatch, 20)
    assert np.isnan(last("DDD")["price_band_pct"]) and last("DDD")["is_missing_circuit_band"] and last("DDD")["hit_upper_circuit"] == 0.0


def test_a_changed_symbol_takes_the_full_path(world, monkeypatch):
    r = step(world, monkeypatch, 20, changed=frozenset({"BBB"}))
    assert r["reasons"] == {"BBB": "its corporate actions changed"} and r["full"] == 1 and r["appended"] == 3


def test_a_symbol_with_no_spine_row_today_is_untouched(world, monkeypatch):
    r = step(world, monkeypatch, 20, skip={"CCC": (SESSIONS[20],)})
    assert r["untouched"] == 1 and r["appended"] == 3


@pytest.mark.parametrize("kind", ["bands", "hits"])
@pytest.mark.parametrize("how", ["added", "rewritten"])
def test_a_late_or_rewritten_input_file_for_an_older_date_runs_everything_in_full(world, monkeypatch, kind, how):
    kw = {"no_band" if kind == "bands" else "no_hit": (5,)} if how == "added" else {}

    def later():
        if kind == "bands":
            band_file(world, 5 if how == "added" else 4)
            if how == "rewritten":
                p = world / "bands" / f"{SESSIONS[4].isoformat()}.parquet"
                pd.read_parquet(p).assign(BAND_PCT=20.0).to_parquet(p)
        else:
            hit_file(world, 5 if how == "added" else 4, side="L")

    lay_out(world, 19, **kw)
    cc.run_circuits_pipeline(resume=False, list_orphans_only=True)
    lay_out(world, 20, **kw)
    later()
    r = cc.run_circuits_incremental(SESSIONS[20])
    assert r["full"] == len(SYMS) and all("input file" in v for v in r["reasons"].values())
    check_equals_full(world, monkeypatch, "ref")


def test_a_stale_reserved_hit_file_for_the_day_runs_everything_in_full(world, monkeypatch):
    r = step(world, monkeypatch, 20, mutate=lambda: hit_file(world, 20, day_in_file=SESSIONS[19]))
    assert r["full"] == len(SYMS) and all("another date" in v for v in r["reasons"].values())


def test_the_day_after_a_holiday_reads_the_previous_sessions_file(world, monkeypatch):
    r = step(world, monkeypatch, SESSIONS.index(date(2026, 1, 27)))
    assert r["full"] == 0 and not last("AAA")["is_missing_circuit_band"]


def test_a_rerun_does_not_append_the_day_twice(world, monkeypatch):
    step(world, monkeypatch, 20)
    r = cc.run_circuits_incremental(SESSIONS[20])
    assert r["appended"] == len(SYMS) and r["full"] == 0
    check_equals_full(world, monkeypatch, "ref2")


def test_a_gap_no_watermark_or_no_input_record_runs_everything_in_full(world, monkeypatch):
    lay_out(world, 18)
    cc.run_circuits_pipeline(resume=False, list_orphans_only=True)
    lay_out(world, 20)
    r = cc.run_circuits_incremental(SESSIONS[20])
    assert r["full"] == len(SYMS) and all("gap" in v for v in r["reasons"].values())
    check_equals_full(world, monkeypatch, "ref")
    (cc.CIRCUIT_FEATURES_DIR / inc.INPUTS).unlink()
    assert all("no record" in v for v in cc.run_circuits_incremental(SESSIONS[20])["reasons"].values())
    (cc.CIRCUIT_FEATURES_DIR / inc.WATERMARK).unlink()
    assert all("no watermark" in v for v in cc.run_circuits_incremental(SESSIONS[20])["reasons"].values())


def test_a_resumed_full_run_does_not_certify_the_inputs(world):
    lay_out(world, 19)
    cc.CIRCUIT_FEATURES_CHECKPOINT.write_text('{"completed_symbols": ["AAA"]}')
    cc.run_circuits_pipeline(resume=True, list_orphans_only=True)
    assert not (cc.CIRCUIT_FEATURES_DIR / inc.INPUTS).exists() and not (cc.CIRCUIT_FEATURES_DIR / inc.WATERMARK).exists()


def test_a_damaged_feature_file_takes_the_full_path(world, monkeypatch):
    def damage():
        p = cc.CIRCUIT_FEATURES_DIR / "BBB.parquet"
        pd.read_parquet(p).iloc[:-1].to_parquet(p)
    r = step(world, monkeypatch, 20, mutate=damage)
    assert list(r["reasons"]) == ["BBB"] and r["full"] == 1


def test_the_cli_incremental_needs_day_and_changed_file():
    r = subprocess.run([sys.executable, "-m", "features.blocks.circuits", "--incremental"], capture_output=True, text=True,
                       cwd=str(Path(cc.__file__).resolve().parents[2]))
    assert r.returncode == 2


def test_a_delisted_symbol_is_untouched(world, monkeypatch):
    r = step(world, monkeypatch, 40, skip={"CCC": tuple(SESSIONS[10:41])})   # gone long before D: its file simply ends early
    assert r["untouched"] == 1 and r["full"] == 0 and r["reasons"] == {}
