"""R26c: the pledging block on the daily path equals a full rebuild. Synthetic adjusted spines and SHP filings in tmp dirs."""
import json
import subprocess
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from data import incremental as inc
from features.blocks import pledging as pl

SESSIONS = [d.date() for d in pd.bdate_range("2026-01-05", "2026-06-30") if d.date() != date(2026, 1, 26)]
SYMS = ["AAA", "BBB", "CCC", "DDD"]


def filing(period_end, broadcast, promoter=1000.0, encumbered=100.0, has_group=True, error=None):
    return {"PERIOD_END": pd.Timestamp(period_end), "BROADCAST_IST": broadcast, "PROMOTER_SHARES": promoter,
            "ENCUMBERED_SHARES": encumbered, "HAS_PROMOTER_GROUP": has_group, "PARSE_ERROR": error}


BASE = {
    "AAA": [filing("2025-12-31", "2026-01-20T16:00:00+05:30", encumbered=100.0), filing("2026-03-31", "2026-04-20T16:00:00+05:30", encumbered=300.0)],
    "BBB": [filing("2026-03-31", "2026-04-22T21:30:00+05:30", encumbered=0.0)],
    "CCC": [filing("2026-03-31", "2026-04-22T16:00:00+05:30", error="404", promoter=None, encumbered=None, has_group=None)],
    "DDD": [],
}


@pytest.fixture
def world(tmp_path, monkeypatch):
    adj, shp, out = tmp_path / "adjusted", tmp_path / "shp", tmp_path / "features"
    for d in (adj, shp, out):
        d.mkdir()
    monkeypatch.setattr(pl, "ADJUSTED_PRICES_DIR", adj)
    monkeypatch.setattr(pl, "SHP_DIR", shp)
    monkeypatch.setattr(pl, "PLEDGING_FEATURES_DIR", out)
    monkeypatch.setattr(pl, "PLEDGING_FEATURES_CHECKPOINT", tmp_path / "ckpt.json")
    monkeypatch.setattr(pl, "trading_sessions", lambda: list(SESSIONS))
    monkeypatch.setattr("signals.indicators.list_universe_symbols", lambda: list(SYMS))
    monkeypatch.setattr(pl, "load_filings", lambda symbol, directory=None: _load(shp, symbol))
    return tmp_path


def _load(shp, symbol):
    p = shp / f"{symbol}.parquet"
    return pd.read_parquet(p) if p.exists() else pd.DataFrame(columns=pl.FILING_COLUMNS)


def lay_out(w, upto, filings=None, skip=None):
    filings = filings or BASE
    for s in SYMS:
        dates = [d for d in SESSIONS[: upto + 1] if d not in (skip or {}).get(s, ())]
        pd.DataFrame({"SYMBOL": s, "DATE": [pd.Timestamp(d) for d in dates]}).to_parquet(w / "adjusted" / f"{s}.parquet")
        if filings.get(s):
            pd.DataFrame(filings[s]).to_parquet(w / "shp" / f"{s}.parquet")
        elif (w / "shp" / f"{s}.parquet").exists():
            (w / "shp" / f"{s}.parquet").unlink()


def reference(w, monkeypatch, upto, filings=None, skip=None):
    ref = w / f"ref{upto}"
    ref.mkdir()
    keep = pl.PLEDGING_FEATURES_DIR, pl.PLEDGING_FEATURES_CHECKPOINT
    monkeypatch.setattr(pl, "PLEDGING_FEATURES_DIR", ref)
    monkeypatch.setattr(pl, "PLEDGING_FEATURES_CHECKPOINT", w / f"ck{upto}.json")
    lay_out(w, upto, filings, skip)
    pl.run_pledging_pipeline(resume=False, list_orphans_only=True)
    monkeypatch.setattr(pl, "PLEDGING_FEATURES_DIR", keep[0])
    monkeypatch.setattr(pl, "PLEDGING_FEATURES_CHECKPOINT", keep[1])
    return ref


def same(a, b):
    assert sorted(p.name for p in a.glob("*.parquet")) == sorted(p.name for p in b.glob("*.parquet"))
    for p in a.glob("*.parquet"):
        pd.testing.assert_frame_equal(pd.read_parquet(p), pd.read_parquet(b / p.name), check_exact=True)


def day_two_step(w, monkeypatch, i, *, changed=frozenset(), new_filings=None, skip=None, mutate=None):
    lay_out(w, i - 1, skip=skip)
    pl.run_pledging_pipeline(resume=False, list_orphans_only=True)
    lay_out(w, i, new_filings, skip)
    if mutate:
        mutate()
    r = pl.run_pledging_incremental(SESSIONS[i], changed)
    same(pl.PLEDGING_FEATURES_DIR, reference(w, monkeypatch, i, new_filings, skip))
    return r


@pytest.mark.parametrize("i", [3, 20, 60, 75, 90])
def test_one_incremental_day_equals_the_full_rebuild(world, monkeypatch, i):
    r = day_two_step(world, monkeypatch, i)
    assert r["appended"] == len(SYMS) and r["full"] == 0 and r["reasons"] == {}


def test_a_filing_usable_today_takes_the_full_path_for_that_symbol(world, monkeypatch):
    i = SESSIONS.index(date(2026, 5, 12))
    new = {**BASE, "DDD": [filing("2026-03-31", "2026-05-12T10:00:00+05:30", encumbered=50.0)]}
    r = day_two_step(world, monkeypatch, i, new_filings=new)
    assert list(r["reasons"]) == ["DDD"] and r["appended"] == 3
    assert pd.read_parquet(pl.PLEDGING_FEATURES_DIR / "DDD.parquet").iloc[-1]["pledged_pct_of_promoter"] == 5.0


def test_a_late_revision_of_an_old_period_changes_older_rows_so_that_symbol_runs_in_full(world, monkeypatch):
    i = SESSIONS.index(date(2026, 5, 12))
    new = {**BASE, "AAA": BASE["AAA"] + [filing("2025-12-31", "2026-05-12T09:00:00+05:30", encumbered=900.0)]}
    r = day_two_step(world, monkeypatch, i, new_filings=new)
    assert "AAA" in r["reasons"] and "filings changed" in r["reasons"]["AAA"]


def test_a_symbol_whose_corporate_actions_changed_takes_the_full_path(world, monkeypatch):
    r = day_two_step(world, monkeypatch, 60, changed=frozenset({"BBB"}))
    assert r["reasons"] == {"BBB": "its corporate actions changed"} and r["full"] == 1 and r["appended"] == 3


def test_a_symbol_with_no_spine_row_today_is_untouched(world, monkeypatch):
    r = day_two_step(world, monkeypatch, 60, skip={"CCC": (SESSIONS[60],)})
    assert r["untouched"] == 1 and len(pd.read_parquet(pl.PLEDGING_FEATURES_DIR / "CCC.parquet")) == 60


def test_a_revised_filing_of_a_symbol_with_no_row_today_still_rebuilds_its_older_rows(world, monkeypatch):
    i = SESSIONS.index(date(2026, 5, 12))
    new = {**BASE, "AAA": BASE["AAA"] + [filing("2025-12-31", "2026-05-08T09:00:00+05:30", encumbered=900.0)]}
    r = day_two_step(world, monkeypatch, i, new_filings=new, skip={"AAA": (SESSIONS[i],)})
    assert "filings changed" in r["reasons"]["AAA"] and r["untouched"] == 0


def test_missing_stays_nan_and_flagged_never_zero(world, monkeypatch):
    day_two_step(world, monkeypatch, 90)
    ccc = pd.read_parquet(pl.PLEDGING_FEATURES_DIR / "CCC.parquet").iloc[-1]       # parse error: no value
    ddd = pd.read_parquet(pl.PLEDGING_FEATURES_DIR / "DDD.parquet").iloc[-1]       # no filings at all
    bbb = pd.read_parquet(pl.PLEDGING_FEATURES_DIR / "BBB.parquet").iloc[-1]       # a real 0% stays 0.0
    assert ccc["is_missing_pledging"] and np.isnan(ccc["pledged_pct_of_promoter"])
    assert ddd["is_missing_pledging"] and np.isnan(ddd["pledged_pct_of_promoter"])
    assert bbb["pledged_pct_of_promoter"] == 0.0 and not bbb["is_missing_pledging"]


def test_the_first_day_after_the_holiday_gap(world, monkeypatch):
    r = day_two_step(world, monkeypatch, SESSIONS.index(date(2026, 1, 27)))
    assert r["full"] == 0


def test_a_rerun_does_not_append_the_day_twice(world, monkeypatch):
    day_two_step(world, monkeypatch, 60)
    r2 = pl.run_pledging_incremental(SESSIONS[60], frozenset())
    assert r2["appended"] == len(SYMS) and r2["full"] == 0
    same(pl.PLEDGING_FEATURES_DIR, world / "ref60")


def test_a_gap_in_the_watermark_or_no_watermark_runs_everything_in_full(world, monkeypatch):
    lay_out(world, 58)
    pl.run_pledging_pipeline(resume=False, list_orphans_only=True)
    lay_out(world, 60)
    r = pl.run_pledging_incremental(SESSIONS[60], frozenset())
    assert r["full"] == len(SYMS) and r["appended"] == 0 and all("gap" in v for v in r["reasons"].values())
    same(pl.PLEDGING_FEATURES_DIR, reference(world, monkeypatch, 60))
    (pl.PLEDGING_FEATURES_DIR / inc.WATERMARK).unlink()
    assert all("no watermark" in v for v in pl.run_pledging_incremental(SESSIONS[60], frozenset())["reasons"].values())


def test_a_missing_fingerprint_file_runs_everything_in_full(world, monkeypatch):
    def drop():
        (pl.PLEDGING_FEATURES_DIR / pl.FINGERPRINTS).unlink()
    r = day_two_step(world, monkeypatch, 60, mutate=drop)
    assert r["full"] == len(SYMS) and all("fingerprint" in v for v in r["reasons"].values())


def test_a_damaged_feature_file_takes_the_full_path(world, monkeypatch):
    def damage():
        p = pl.PLEDGING_FEATURES_DIR / "BBB.parquet"
        pd.read_parquet(p).iloc[:-1].to_parquet(p)
    r = day_two_step(world, monkeypatch, 60, mutate=damage)
    assert "BBB" in r["reasons"] and r["full"] == 1


def test_the_cli_incremental_needs_day_and_changed_file(world):
    r = subprocess.run([sys.executable, "-m", "features.blocks.pledging", "--incremental"], capture_output=True, text=True,
                       cwd=str(Path(pl.__file__).resolve().parents[2]))
    assert r.returncode == 2


def test_a_delisted_symbol_is_untouched(world, monkeypatch):
    r = day_two_step(world, monkeypatch, 60, skip={"CCC": tuple(SESSIONS[20:61])})   # gone long before D: its file simply ends early
    assert r["untouched"] == 1 and r["full"] == 0 and r["reasons"] == {}
