"""R26c: the delivery block on the daily path equals a full rebuild. Synthetic adjusted panels and delivery files in tmp dirs."""
import shutil
from datetime import date

import numpy as np
import pandas as pd
import pytest

from data import incremental as inc
from features.blocks import delivery as dv

SESSIONS = [d.date() for d in pd.bdate_range("2026-01-05", "2026-04-30") if d.date() != date(2026, 1, 26)]
SYMS = ["AAA", "BBB", "CCC", "DDD"]
N = len(SESSIONS)


def adjusted(symbol, upto, factor_before=None, skip_days=()):
    """An adjusted-price file: DATE, VOLUME, ADJ_VOLUME; factor_before = (index, f): rows before that index carry ADJ_VOLUME = VOLUME / f."""
    k = SYMS.index(symbol)
    rows = []
    for i, d in enumerate(SESSIONS[: upto + 1]):
        if d in skip_days:
            continue
        v = 1000.0 + 17 * i + 5 * k
        f = factor_before[1] if factor_before and i < factor_before[0] else 1.0
        rows.append(dict(SYMBOL=symbol, DATE=pd.Timestamp(d), VOLUME=v, ADJ_VOLUME=v / f))
    return pd.DataFrame(rows)


def delivery_file(i, symbols=SYMS, bad=(), missing=()):
    rows = []
    for k, s in enumerate(symbols):
        if (s, i) in missing:
            continue
        vol = 1000.0 + 17 * i + 5 * k
        per = 20 + (i * 7 + k * 11) % 50 + 0.25
        qty = round(vol * per / 100, 2)
        if (s, i) in bad:
            per = 99.0                                                   # contradicts qty / volume: quarantined as missing
        rows.append(dict(SYMBOL=s, SERIES="EQ", DATE=pd.Timestamp(SESSIONS[i]), DELIV_QTY=qty, DELIV_PER=per, VOLUME=vol))
        rows.append(dict(SYMBOL=s, SERIES="BE", DATE=pd.Timestamp(SESSIONS[i]), DELIV_QTY=1.0, DELIV_PER=100.0, VOLUME=1.0))
    return pd.DataFrame(rows)


@pytest.fixture
def world(tmp_path, monkeypatch):
    adj, dlv, out = tmp_path / "adjusted", tmp_path / "delivery", tmp_path / "features"
    for d in (adj, dlv, out):
        d.mkdir()
    monkeypatch.setattr(dv, "ADJUSTED_PRICES_DIR", adj)
    monkeypatch.setattr(dv, "DELIVERY_DIR", dlv)
    monkeypatch.setattr(dv, "DELIVERY_FEATURES_DIR", out)
    monkeypatch.setattr(dv, "DELIVERY_FEATURES_CHECKPOINT", tmp_path / "ckpt.json")
    monkeypatch.setattr(dv, "list_universe_symbols", lambda: list(SYMS))
    return tmp_path


def lay_out(w, upto, **kw):
    """Adjusted panels and delivery files through session `upto`."""
    for s in SYMS:
        adjusted(s, upto, kw.get("factor", {}).get(s), kw.get("skip", {}).get(s, ())).to_parquet(w / "adjusted" / f"{s}.parquet")
    for i in range(upto + 1):
        f = w / "delivery" / f"{SESSIONS[i].isoformat()}.parquet"
        if not f.exists():
            delivery_file(i, bad=kw.get("bad", ()), missing=kw.get("missing", ())).to_parquet(f)


def reference(w, monkeypatch, upto, **kw):
    """The module's own full pipeline through `upto` into a fresh features dir."""
    ref = w / f"ref{upto}"
    stage = w / f"stage{upto}"
    (stage / "adjusted").mkdir(parents=True)
    (stage / "delivery").mkdir()
    lay_out(stage, upto, **kw)
    ref.mkdir()
    keep = dv.ADJUSTED_PRICES_DIR, dv.DELIVERY_DIR, dv.DELIVERY_FEATURES_DIR, dv.DELIVERY_FEATURES_CHECKPOINT
    monkeypatch.setattr(dv, "ADJUSTED_PRICES_DIR", stage / "adjusted")
    monkeypatch.setattr(dv, "DELIVERY_DIR", stage / "delivery")
    monkeypatch.setattr(dv, "DELIVERY_FEATURES_DIR", ref)
    monkeypatch.setattr(dv, "DELIVERY_FEATURES_CHECKPOINT", w / f"ck{upto}.json")
    dv.run_delivery_pipeline(resume=False, list_orphans_only=True)
    for name, val in zip(("ADJUSTED_PRICES_DIR", "DELIVERY_DIR", "DELIVERY_FEATURES_DIR", "DELIVERY_FEATURES_CHECKPOINT"), keep):
        monkeypatch.setattr(dv, name, val)
    return ref


RATIO = "delivery_qty_ratio_20d"          # a pandas rolling mean keeps a streaming sum, so its last bit depends on the rows before the window: rtol 1e-12


def same(a, b):
    """Every column bit-exact (NaN where NaN) except the rolling-mean ratio, which must agree to a relative 1e-12 with the same NaN positions."""
    assert sorted(p.name for p in a.glob("*.parquet")) == sorted(p.name for p in b.glob("*.parquet"))
    for p in a.glob("*.parquet"):
        x, y = pd.read_parquet(p), pd.read_parquet(b / p.name)
        pd.testing.assert_frame_equal(x.drop(columns=RATIO), y.drop(columns=RATIO), check_exact=True)
        assert (x[RATIO].isna() == y[RATIO].isna()).all()
        np.testing.assert_allclose(x[RATIO].dropna().to_numpy(), y[RATIO].dropna().to_numpy(), rtol=1e-12, atol=0)


def day_two_step(w, monkeypatch, i, *, changed=frozenset(), prev_kw=None, kw=None, mutate=None):
    """Full through i-1, then incremental for i; returns the result and compares with a full rebuild through i."""
    prev_kw, kw = prev_kw or {}, kw or {}
    lay_out(w, i - 1, **prev_kw)
    dv.run_delivery_pipeline(resume=False, list_orphans_only=True)
    lay_out(w, i, **kw)                                                  # the new day arrives (adjusted panel and the delivery file)
    if mutate:
        mutate()
    r = dv.run_delivery_incremental(SESSIONS[i], changed)
    same(dv.DELIVERY_FEATURES_DIR, reference(w, monkeypatch, i, **kw))
    return r


@pytest.mark.parametrize("i", [3, 14, 19, 20, 21, 22, 45])
def test_one_incremental_day_equals_the_full_rebuild_around_every_window_edge(world, monkeypatch, i):
    r = day_two_step(world, monkeypatch, i)
    assert r["appended"] == len(SYMS) and r["full"] == 0 and r["reasons"] == {}


def test_missing_and_quarantined_observations_stay_nan_never_zero(world, monkeypatch):
    kw = dict(missing={("AAA", 40), ("BBB", 38)}, bad={("CCC", 40), ("DDD", 30)})
    r = day_two_step(world, monkeypatch, 40, kw=kw, prev_kw=kw)
    out = pd.read_parquet(dv.DELIVERY_FEATURES_DIR / "AAA.parquet")
    last = out.iloc[-1]
    assert last["is_missing_delivery"] and np.isnan(last["delivery_pct"]) and np.isnan(last["delivery_qty_ratio_20d"])
    assert r["appended"] == len(SYMS)


def test_a_symbol_with_a_split_takes_the_full_path_and_the_others_append(world, monkeypatch):
    kw = dict(factor={"BBB": (30, 2.0)})                                  # BBB's volume history was rescaled by the new action
    r = day_two_step(world, monkeypatch, 40, changed=frozenset({"BBB"}), kw=kw)
    assert r["reasons"] == {"BBB": "its corporate actions changed"} and r["full"] == 1 and r["appended"] == 3


def test_a_symbol_with_no_panel_row_today_is_untouched(world, monkeypatch):
    d = SESSIONS[40]
    kw = dict(skip={"CCC": (d,)})
    r = day_two_step(world, monkeypatch, 40, kw=kw, prev_kw={})
    assert r["untouched"] == 1 and len(pd.read_parquet(dv.DELIVERY_FEATURES_DIR / "CCC.parquet")) == 40


def test_the_first_day_after_the_holiday_gap(world, monkeypatch):
    r = day_two_step(world, monkeypatch, SESSIONS.index(date(2026, 1, 27)))
    assert r["full"] == 0


def test_a_rerun_does_not_append_the_day_twice(world, monkeypatch):
    day_two_step(world, monkeypatch, 40)
    r2 = dv.run_delivery_incremental(SESSIONS[40], frozenset())
    assert r2["appended"] == len(SYMS) and r2["full"] == 0
    same(dv.DELIVERY_FEATURES_DIR, world / "ref40")


def test_a_gap_in_the_watermark_or_no_watermark_runs_everything_in_full(world, monkeypatch):
    lay_out(world, 38)
    dv.run_delivery_pipeline(resume=False, list_orphans_only=True)       # built through 38; day 40 arrives, 39 never ran
    lay_out(world, 40)
    r = dv.run_delivery_incremental(SESSIONS[40], frozenset())
    assert r["full"] == len(SYMS) and r["appended"] == 0 and all("gap" in v for v in r["reasons"].values())
    same(dv.DELIVERY_FEATURES_DIR, reference(world, monkeypatch, 40))
    (dv.DELIVERY_FEATURES_DIR / inc.WATERMARK).unlink()
    assert all("no watermark" in v for v in dv.run_delivery_incremental(SESSIONS[40], frozenset())["reasons"].values())


def test_a_stale_reserved_file_inside_the_window_forces_the_full_path(world, monkeypatch):
    lay_out(world, 39)
    dv.run_delivery_pipeline(resume=False, list_orphans_only=True)
    lay_out(world, 40)
    delivery_file(36).to_parquet(world / "delivery" / f"{SESSIONS[39].isoformat()}.parquet")
    r = dv.run_delivery_incremental(SESSIONS[40], frozenset())
    assert r["appended"] == 0 and r["full"] == len(SYMS) and all("another date" in v for v in r["reasons"].values())
    ref = world / "refstale"
    keep = dv.DELIVERY_FEATURES_DIR
    monkeypatch.setattr(dv, "DELIVERY_FEATURES_DIR", ref)
    ref.mkdir()
    dv.run_delivery_pipeline(resume=False, list_orphans_only=True)
    monkeypatch.setattr(dv, "DELIVERY_FEATURES_DIR", keep)
    same(keep, ref)


def test_a_damaged_feature_file_takes_the_full_path(world, monkeypatch):
    def damage():
        p = dv.DELIVERY_FEATURES_DIR / "BBB.parquet"
        pd.read_parquet(p).iloc[:-1].to_parquet(p)
    r = day_two_step(world, monkeypatch, 40, mutate=damage)
    assert "BBB" in r["reasons"] and r["full"] == 1


def test_a_symbol_whose_window_reaches_far_back_takes_the_full_path(world, monkeypatch):
    skip = {"DDD": tuple(SESSIONS[10:68])}                                 # traded rarely: its last 21 rows span more than 90 days
    kw = dict(skip=skip)
    r = day_two_step(world, monkeypatch, 70, kw=kw, prev_kw=kw)
    assert "DDD" in r["reasons"] and "days back" in r["reasons"]["DDD"]


def test_the_pipeline_cli_incremental_needs_day_and_changed_file(world):
    import subprocess, sys
    r = subprocess.run([sys.executable, "-m", "features.blocks.delivery", "--incremental"], capture_output=True, text=True,
                       cwd=str(__import__("pathlib").Path(dv.__file__).resolve().parents[2]))
    assert r.returncode == 2


def test_a_delisted_symbol_is_untouched(world, monkeypatch):
    kw = dict(skip={"CCC": tuple(SESSIONS[20:41])})                        # gone long before D: its file simply ends early
    r = day_two_step(world, monkeypatch, 40, kw=kw, prev_kw=kw)
    assert r["untouched"] == 1 and r["full"] == 0 and r["reasons"] == {}
