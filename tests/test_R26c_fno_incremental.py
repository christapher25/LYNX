"""R26c: the F&O block on the daily path equals a full rebuild. A tiny synthetic archive in tmp dirs; no real data."""
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from data import incremental as inc
from features.blocks import fno

DAYS = pd.bdate_range("2024-01-01", periods=70)
UNIVERSE = ["AAA", "BBB", "CCC"]                 # CCC is never in F&O
ROLLING = ["fut_oi_ratio_20d"]                   # pandas' rolling mean keeps a streaming sum: the last bit depends on the rows before the window


def bhav_file(w, i, day_in_file=None, scale=1.0, symbols=("AAA", "BBB")):
    day = DAYS[i]
    stamp = DAYS[day_in_file] if day_in_file is not None else day
    rows = []
    for k, symbol in enumerate(symbols):
        base = (1000 + 7 * i + 13 * (i % 5) + 5 * k) * scale
        for expiry, share in ((stamp + pd.Timedelta(days=5), 0.7), (stamp + pd.Timedelta(days=35), 0.3)):
            rows.append((symbol, "FUTSTK", expiry, np.nan, None, stamp, base * share))
        rows.append((symbol, "OPTSTK", stamp + pd.Timedelta(days=5), 100.0, "CE", stamp, 40.0 + i))
        rows.append((symbol, "OPTSTK", stamp + pd.Timedelta(days=5), 100.0, "PE", stamp, 30.0 + 2 * i))
    pd.DataFrame(rows, columns=fno.BHAV_COLUMNS).to_parquet(w / "bhav" / f"{day:%Y-%m-%d}.parquet", index=False)


def ban_file(w, i):
    names = ["AAA"] if i % 7 in (1, 2) else [None]
    pd.DataFrame({"DATE": DAYS[i], "SYMBOL": pd.array(names, dtype="string")}).to_parquet(w / "ban" / f"{DAYS[i]:%Y-%m-%d}.parquet", index=False)


@pytest.fixture
def world(tmp_path, monkeypatch):
    for n in ("bhav", "ban", "adj"):
        (tmp_path / n).mkdir()
    real_summaries, real_bans = fno.load_fno_summaries, fno.load_ban_lists
    monkeypatch.setattr(fno, "load_fno_summaries", lambda start=None, end=None: real_summaries(start, end, directory=tmp_path / "bhav"))
    monkeypatch.setattr(fno, "load_ban_lists", lambda start=None, end=None: real_bans(start, end, directory=tmp_path / "ban"))
    monkeypatch.setattr(fno, "FNO_BHAVCOPY_DIR", tmp_path / "bhav")
    monkeypatch.setattr(fno, "FNO_BAN_DIR", tmp_path / "ban")
    monkeypatch.setattr(fno, "list_universe_symbols", lambda: list(UNIVERSE))
    monkeypatch.setattr(fno, "load_price_panel", lambda s: pd.read_parquet(tmp_path / "adj" / f"{s}.parquet"))
    monkeypatch.setattr(fno, "FNO_FEATURES_DIR", tmp_path / "out")
    monkeypatch.setattr(fno, "FNO_FEATURES_CHECKPOINT", tmp_path / "ckpt.json")
    return tmp_path


def lay_out(w, upto, skip=None, factor=None, no_bhav=(), no_ban=()):
    for s in UNIVERSE:
        days = [d for i, d in enumerate(DAYS[: upto + 1]) if i not in (skip or {}).get(s, ())]
        pd.DataFrame({"date": days, "volume_adj_factor": (factor or {}).get(s, 1.0)}).to_parquet(w / "adj" / f"{s}.parquet")
    for i in range(upto + 1):
        if i not in no_bhav and not (w / "bhav" / f"{DAYS[i]:%Y-%m-%d}.parquet").exists():
            bhav_file(w, i)
        if i not in no_ban and not (w / "ban" / f"{DAYS[i]:%Y-%m-%d}.parquet").exists():
            ban_file(w, i)


def check_equals_full(w, name="ref"):
    ref = w / name
    fno.run_fno_pipeline(resume=False, output_dir=ref)
    out = w / "out"
    assert sorted(p.name for p in out.glob("*.parquet")) == sorted(p.name for p in ref.glob("*.parquet"))
    for p in out.glob("*.parquet"):
        a, b = pd.read_parquet(p), pd.read_parquet(ref / p.name)
        pd.testing.assert_frame_equal(a.drop(columns=ROLLING), b.drop(columns=ROLLING), check_exact=True)
        pd.testing.assert_frame_equal(a[ROLLING], b[ROLLING], check_exact=False, rtol=1e-12, atol=0)


def build_through(w, upto, **kw):
    lay_out(w, upto, **kw)
    fno.run_fno_pipeline(resume=False, list_orphans_only=True)


def step(w, i, *, changed=frozenset(), mutate=None, **kw):
    build_through(w, i - 1, **kw)
    lay_out(w, i, **kw)
    if mutate:
        mutate()
    r = fno.run_fno_incremental(DAYS[i], changed)
    check_equals_full(w)
    return r


def last(w, symbol):
    return pd.read_parquet(w / "out" / f"{symbol}.parquet").iloc[-1]


@pytest.mark.parametrize("i", [1, 5, 14, 15, 19, 20, 21, 50])
def test_one_incremental_day_equals_the_full_rebuild_around_every_window_edge(world, i):
    r = step(world, i)
    assert r["appended"] == 3 and r["full"] == 0 and r["reasons"] == {}


def test_missing_files_and_missing_observations_stay_nan_never_zero(world):
    step(world, 40, no_bhav=(40,), no_ban=(40,))
    row = last(world, "AAA")
    assert np.isnan(row["fut_oi"]) and np.isnan(row["fno_in_ban"]) and row["fno_day_unavailable"] and row["is_missing_ban"]
    assert np.isnan(last(world, "CCC")["fut_oi"])


def test_a_changed_symbol_is_rebuilt_in_full_from_the_cached_summaries(world, monkeypatch):
    build_through(world, 39)
    lay_out(world, 40, factor={"BBB": 0.5})                          # a split rescales the whole series
    real = fno.load_fno_summaries
    asked = []
    monkeypatch.setattr(fno, "load_fno_summaries", lambda start=None, end=None: asked.append((start, end)) or real(start, end))
    r = fno.run_fno_incremental(DAYS[40], frozenset({"BBB"}))
    assert r["reasons"] == {"BBB": "its corporate actions changed"} and r["appended"] == 2
    assert asked == [(DAYS[40], DAYS[40])]                           # only D's file is read, not the archive
    check_equals_full(world)


def test_a_symbol_with_no_panel_row_today_is_untouched(world):
    r = step(world, 40, skip={"BBB": (40,)})
    assert r["untouched"] == 1 and r["appended"] == 2


def test_a_split_adjusted_factor_is_applied_to_the_new_row(world):
    step(world, 40, factor={"AAA": 2.0})
    assert last(world, "AAA")["fut_oi"] == pytest.approx(2.0 * (1000 + 7 * 40 + 13 * 0))


@pytest.mark.parametrize("kind", ["bhav", "ban"])
def test_a_rewritten_past_input_file_runs_everything_in_full(world, kind):
    def rewrite():
        if kind == "bhav":
            bhav_file(world, 10, scale=3.0)
        else:
            pd.DataFrame({"DATE": DAYS[10], "SYMBOL": pd.array(["BBB"], dtype="string")}).to_parquet(world / "ban" / f"{DAYS[10]:%Y-%m-%d}.parquet", index=False)
    build_through(world, 39)
    lay_out(world, 40)
    rewrite()
    r = fno.run_fno_incremental(DAYS[40])
    assert r["full"] == 3 and all("input file" in v for v in r["reasons"].values())
    check_equals_full(world)
    lay_out(world, 41)                                               # and the cache was rebuilt: the next day is incremental again
    assert fno.run_fno_incremental(DAYS[41])["appended"] == 3
    check_equals_full(world, "ref2")


def test_a_late_file_holding_an_older_new_date_runs_everything_in_full(world):
    build_through(world, 39, no_bhav=(38,))
    lay_out(world, 40, no_bhav=(38,))
    bhav_file(world, 40, day_in_file=38)                             # D's file name carries the rows of a missed session
    r = fno.run_fno_incremental(DAYS[40])
    assert r["full"] == 3 and all("another date" in v for v in r["reasons"].values())
    check_equals_full(world)


def test_a_rerun_does_not_append_the_day_twice(world):
    step(world, 40)
    r = fno.run_fno_incremental(DAYS[40])
    assert r["appended"] == 3 and r["full"] == 0
    check_equals_full(world, "ref2")


def test_a_gap_no_watermark_or_no_cache_runs_everything_in_full(world):
    build_through(world, 38)
    lay_out(world, 40)
    r = fno.run_fno_incremental(DAYS[40])
    assert r["full"] == 3 and all("gap" in v for v in r["reasons"].values())
    check_equals_full(world)
    (world / "out" / fno.SUMMARY_CACHE).unlink()
    assert all("cache" in v for v in fno.run_fno_incremental(DAYS[40])["reasons"].values())
    (world / "out" / inc.WATERMARK).unlink()
    assert all("no watermark" in v for v in fno.run_fno_incremental(DAYS[40])["reasons"].values())


def test_a_scoped_or_resumed_run_does_not_certify_the_inputs(world):
    lay_out(world, 30)
    fno.run_fno_pipeline(resume=False, output_dir=world / "scoped")
    (world / "ckpt.json").write_text('{"completed_symbols": ["AAA"]}')
    fno.run_fno_pipeline(resume=True, list_orphans_only=True)
    for d in ("scoped", "out"):
        assert not (world / d / inc.WATERMARK).exists() and not (world / d / inc.INPUTS).exists()


def test_a_damaged_feature_file_takes_the_full_path(world):
    def damage():
        p = world / "out" / "BBB.parquet"
        pd.read_parquet(p).iloc[:-1].to_parquet(p)
    r = step(world, 40, mutate=damage)
    assert list(r["reasons"]) == ["BBB"] and r["full"] == 1


def test_the_cli_incremental_needs_day_and_changed_file():
    r = subprocess.run([sys.executable, "-m", "features.blocks.fno", "--incremental"], capture_output=True, text=True,
                       cwd=str(Path(fno.__file__).resolve().parents[2]))
    assert r.returncode == 2


def test_a_delisted_symbol_is_untouched(world):
    r = step(world, 40, skip={"BBB": tuple(range(10, 41))})                  # gone long before D: its file simply ends early
    assert r["untouched"] == 1 and r["full"] == 0 and r["reasons"] == {}
