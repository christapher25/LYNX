"""R27-P1: PRISM data pipeline invariants (PRISM_PREREG 1.2, 3, 6). Synthetic series only: no data, no .env."""
from __future__ import annotations

import json
from datetime import date, timedelta

import numpy as np
import pytest

from prism import corpus, lineage, normalise, windows

D = np.datetime64


def _series(n=300, start="2020-01-01", step=1, seed=0, volume=None):
    rng = np.random.default_rng(seed)
    dates = (D(start) + np.arange(n) * step).astype("datetime64[D]")
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    open_ = close * np.exp(rng.normal(0, 0.003, n))
    high = np.maximum(open_, close) * 1.01
    low = np.minimum(open_, close) * 0.99
    vol = rng.integers(1000, 5000, n).astype(float) if volume is None else volume
    return dates, open_, high, low, close, vol


def _build(**kw):
    d, o, h, l, c, v = _series(**kw)
    return corpus.build_series(d, o, h, l, c, v)


def _window(seed=1):
    s = _build(n=251, seed=seed)
    return s.values[:250].astype(np.float32).copy()


# ---- cutoff and eligibility -------------------------------------------------------------------------------
def test_window_ending_on_the_cutoff_is_refused_and_the_day_before_is_kept():
    s = _build(n=260, start="2020-01-01")
    idx = windows.build_index([s])
    end_date = idx.end_date[0]
    assert len(windows.eligible(idx, end_date)) == 0          # boundary day itself: last date == cutoff -> refused
    assert len(windows.eligible(idx, end_date + np.timedelta64(1, "D"))) == 1      # strictly before the cutoff -> kept
    assert len(windows.eligible(idx, end_date - np.timedelta64(1, "D"))) == 0


def test_cutoff_is_the_session_60_before_the_first_session_of_the_test_year():
    sessions = [date(2013, 1, 1) + timedelta(days=i) for i in range(2500)]
    got = windows.cutoff_for(2015, sessions)
    first = next(i for i, d in enumerate(sessions) if d >= date(2015, 1, 1))
    assert got == sessions[first - 60]


def test_the_2027_fold_uses_the_2026_cutoff():
    sessions = [date(2013, 1, 1) + timedelta(days=i) for i in range(5000)]
    assert windows.fold_cutoff(2027, sessions) == windows.cutoff_for(2026, sessions)
    assert windows.fold_cutoff(2016, sessions) == windows.cutoff_for(2016, sessions)


# ---- gap rule and stride ----------------------------------------------------------------------------------
def _gap_series(gap_days):
    d1, *rest1 = _series(n=260, start="2020-01-01")
    start2 = d1[-1] + np.timedelta64(gap_days, "D")
    d2, *rest2 = _series(n=260, start=str(start2), seed=3)
    cat = [np.concatenate([a, b]) for a, b in zip([d1, *rest1], [d2, *rest2])]
    cat[0] = cat[0].astype("datetime64[D]")
    return corpus.build_series(*cat)


def test_a_31_day_gap_splits_and_a_30_day_gap_does_not():
    split = windows.segments(_gap_series(31).dates)
    joined = windows.segments(_gap_series(30).dates)
    assert len(split) == 2
    assert len(joined) == 1


def test_no_window_spans_a_gap_and_stride_is_5_from_the_segment_start():
    s = _gap_series(31)
    seg = windows.segments(s.dates)
    idx = windows.build_index([s])
    for a, b in seg:
        ends = idx.end[(idx.end >= a) & (idx.end < b)]
        assert len(ends) and ends[0] == a + 249
        assert np.all(np.diff(ends) == 5)
    for e in idx.end:
        w = s.dates[e - 249:e + 1]
        assert (np.diff(w).astype(int) <= 30).all()


def test_first_row_has_no_input_row_and_the_row_after_a_gap_has_none_either():
    s = _gap_series(31)
    assert len(s.dates) == 260 + 260 - 2


def test_window_count_matches_the_prereg_formula_without_gaps():
    n = 1000
    s = _build(n=n + 1)                                 # n input rows
    idx = windows.build_index([s])
    assert len(idx.end) == (n - 250) // 5 + 1


def test_a_nan_price_excludes_every_window_that_contains_it_and_is_not_filled():
    d, o, h, l, c, v = _series(n=700)
    o = o.copy()
    o[400] = np.nan
    s = corpus.build_series(d, o, h, l, c, v)
    assert np.isnan(s.values[399, 0])
    idx = windows.build_index([s])
    for e in idx.end:
        assert not np.isnan(s.values[e - 249:e + 1, :5].astype(np.float32)).any()
    assert len(idx.end) < (len(s.dates) - 250) // 5 + 1


def test_non_positive_price_gives_nan_not_a_number():
    d, o, h, l, c, v = _series(n=20)
    l = l.copy()
    l[5] = 0.0
    s = corpus.build_series(d, o, h, l, c, v)
    assert np.isnan(s.values[4, 2])


# ---- missing volume ---------------------------------------------------------------------------------------
def test_zero_or_nan_volume_is_flagged_and_held_at_zero_and_nothing_else_is():
    vol = np.full(30, 2000.0)
    vol[3] = 0.0
    vol[7] = np.nan
    s = _build(n=30, volume=vol)
    flag = s.values[:, 5].astype(np.float32)
    volcol = s.values[:, 4].astype(np.float32)
    # input row k is raw row k+1
    assert flag[2] == 1 and flag[6] == 1
    assert volcol[2] == 0 and volcol[6] == 0
    assert flag.sum() == 2
    ok = np.ones(len(flag), bool)
    ok[[2, 6]] = False
    assert (volcol[ok] > 0).all()


def test_missing_volume_is_left_out_of_the_loss_mask_and_never_read_as_real_zero():
    w = _window()
    w[10, 4] = 0.0
    w[10, 5] = 1.0
    mask = np.zeros(50, bool)
    mask[1] = True                                      # patch 1 covers rows 5-9; make the flagged row sit in it
    w2 = w.copy()
    w2[7, 4] = 0.0
    w2[7, 5] = 1.0
    x, loss = normalise.normalise_window(w2, mask)
    assert not loss[7, 4]
    assert loss[6, 4] and loss[7, 0]
    assert x[7, 4] == 0.0
    # the zero is not in the volume statistics: stats equal those over the unflagged unmasked days only
    unm = np.repeat(~mask, 5) & (w2[:, 5] == 0)
    mu = w2[unm, 4].mean()
    assert np.isclose(x[0, 4], np.clip((w2[0, 4] - mu) / max(w2[unm, 4].std(), 1e-6), -5, 5), atol=1e-5)


def test_a_window_with_no_volume_day_is_flagged_whole_and_dropped_from_the_loss():
    w = _window()
    w[:, 4] = 0.0
    w[:, 5] = 1.0
    mask = normalise.draw_mask(np.random.default_rng(0))
    x, loss = normalise.normalise_window(w, mask)
    assert not loss[:, 4].any()
    assert (x[:, 4] == 0).all() and (x[:, 5] == 1).all()
    assert loss[:, :4].any()


def test_when_only_masked_days_have_volume_the_volume_is_flagged_whole():
    w = _window()
    mask = np.zeros(50, bool)
    mask[:20] = True
    w[100:, 5] = 1.0
    w[100:, 4] = 0.0
    x, loss = normalise.normalise_window(w, mask)
    assert not loss[:, 4].any()
    assert (x[:, 5] == 1).all()


# ---- normalisation ----------------------------------------------------------------------------------------
def test_normalisation_ignores_rows_after_the_window():
    s = _build(n=400, seed=5)
    a = s.values[:250].astype(np.float32).copy()
    s2 = _build(n=400, seed=5)
    s2.values[250:] = np.float16(7)
    b = s2.values[:250].astype(np.float32).copy()
    mask = normalise.draw_mask(np.random.default_rng(1))
    xa, _ = normalise.normalise_window(a, mask)
    xb, _ = normalise.normalise_window(b, mask)
    assert np.array_equal(xa, xb)


def test_scale_invariance_of_the_whole_price_history():
    d, o, h, l, c, v = _series(n=260, seed=2)
    mask = normalise.draw_mask(np.random.default_rng(1))
    a = corpus.build_series(d, o, h, l, c, v).values[:250].astype(np.float32)
    k = 37.5
    b = corpus.build_series(d, o * k, h * k, l * k, c * k, v).values[:250].astype(np.float32)
    xa, _ = normalise.normalise_window(a, mask)
    xb, _ = normalise.normalise_window(b, mask)
    assert np.allclose(xa, xb, atol=2e-2)               # float16 storage of the log returns


def test_masked_raw_values_do_not_change_the_visible_normalised_inputs():
    w = _window()
    mask = normalise.draw_mask(np.random.default_rng(4))
    w2 = w.copy()
    rows = np.repeat(mask, 5)
    w2[rows, :5] = w2[rows, :5] * 3 + 0.5                # change only masked patches
    x1, _ = normalise.normalise_window(w, mask)
    x2, _ = normalise.normalise_window(w2, mask)
    vis = ~rows
    assert np.array_equal(x1[vis], x2[vis])
    assert not np.array_equal(x1[rows], x2[rows])


def test_output_is_clipped_to_plus_minus_5():
    w = _window()
    w[200, 3] = 5.0                                      # a bad tick
    x, _ = normalise.normalise_window(w, None)
    assert x[:, :5].max() <= 5.0 and x[:, :5].min() >= -5.0
    assert x[200, 3] == 5.0


def test_no_mask_means_all_patches_are_unmasked_and_the_loss_mask_is_empty():
    w = _window()
    x, loss = normalise.normalise_window(w, None)
    assert not loss.any()
    price = x[:, :4]
    assert np.allclose(price.mean(axis=0), 0, atol=1e-4)


def test_mask_has_exactly_20_of_50_and_is_redrawn():
    rng = np.random.default_rng(0)
    seen = set()
    for _ in range(50):
        m = normalise.draw_mask(rng)
        assert m.shape == (50,) and m.dtype == bool and m.sum() == 20
        seen.add(m.tobytes())
    assert len(seen) > 1


# ---- replay -----------------------------------------------------------------------------------------------
def test_replay_has_no_window_newer_than_the_previous_cutoff_and_is_deterministic():
    s = [_build(n=1500, seed=i, start="2010-01-01") for i in range(3)]
    idx = windows.build_index(s)
    prev = D("2012-06-01")
    a = windows.replay(idx, prev, frac=0.2, seed=7)
    b = windows.replay(idx, prev, frac=0.2, seed=7)
    c = windows.replay(idx, prev, frac=0.2, seed=8)
    assert (a.end_date < prev).all()
    assert np.array_equal(a.end, b.end) and np.array_equal(a.series_id, b.series_id)
    assert not (np.array_equal(a.end, c.end) and np.array_equal(a.series_id, c.series_id))
    n_elig = len(windows.eligible(idx, prev))
    assert len(a) == int(round(0.2 * n_elig))
    pairs = set(zip(a.series_id.tolist(), a.end.tolist()))
    assert len(pairs) == len(a)                          # without replacement


# ---- env var ----------------------------------------------------------------------------------------------
def test_signalforge_dir_unset_names_the_variable(monkeypatch):
    monkeypatch.setattr("config.SIGNALFORGE_OHLCV_DIR", None)
    with pytest.raises(RuntimeError, match="SIGNALFORGE_OHLCV_DIR"):
        corpus.signalforge_dir()


def test_no_machine_path_in_the_prism_package():
    import pathlib
    for p in pathlib.Path(corpus.__file__).parent.glob("*.py"):
        text = p.read_text(encoding="utf-8")
        assert "SFP" not in text and "C:\\" not in text and "C:/" not in text, p


# ---- lineage / N14 ----------------------------------------------------------------------------------------
SESSIONS = [date(2012, 1, 1) + timedelta(days=i) for i in range(5000)]


def _mk(tmp_path, name, cutoff, parent=None, content=b"w", max_end=None):
    wp = tmp_path / f"{name}.bin"
    wp.write_bytes(content)
    inp = tmp_path / f"{name}.in"
    inp.write_bytes(b"in")
    return lineage.write_manifest(
        weights_path=wp, fold=2020, cutoff=cutoff, parent_manifest=parent, input_files=[inp],
        eligible_count=10, max_window_end=max_end or (cutoff - timedelta(days=1)),
        code_commit="abc", config_hash="cfg", seed=0)


def _chain(tmp_path):
    m1 = _mk(tmp_path, "a", date(2018, 1, 1))
    m2 = _mk(tmp_path, "b", date(2019, 1, 1), parent=m1)
    m3 = _mk(tmp_path, "c", date(2020, 1, 1), parent=m2)
    return m1, m2, m3


TEST_START = date(2021, 6, 1)


def test_a_clean_chain_verifies(tmp_path):
    *_, m3 = _chain(tmp_path)
    lineage.verify_chain(m3, TEST_START, SESSIONS)


def test_manifest_has_the_prereg_fields(tmp_path):
    m = json.loads(_mk(tmp_path, "a", date(2018, 1, 1)).read_text())
    for k in ("fold", "cutoff", "weights_sha256", "parent_manifest_sha256", "input_files_hash", "eligible_count",
              "max_window_end", "code_commit", "config_hash", "seed"):
        assert k in m
    assert m["parent_manifest_sha256"] is None


def test_an_ancestor_cutoff_later_than_the_descendants_is_rejected(tmp_path):
    m1 = _mk(tmp_path, "a", date(2020, 6, 1))
    m2 = _mk(tmp_path, "b", date(2019, 1, 1), parent=m1)
    with pytest.raises(lineage.LineageError, match="cutoff"):
        lineage.verify_chain(m2, TEST_START, SESSIONS)


def test_a_cutoff_later_than_the_test_start_minus_the_embargo_is_rejected(tmp_path):
    late = SESSIONS[(SESSIONS.index(TEST_START) - 59)]   # 59 sessions before the test start: inside the embargo
    m1 = _mk(tmp_path, "a", late)
    with pytest.raises(lineage.LineageError, match="embargo"):
        lineage.verify_chain(m1, TEST_START, SESSIONS)
    ok = SESSIONS[(SESSIONS.index(TEST_START) - 60)]
    lineage.verify_chain(_mk(tmp_path, "b", ok), TEST_START, SESSIONS)


def test_a_changed_weights_file_breaks_the_chain(tmp_path):
    m1, m2, m3 = _chain(tmp_path)
    (tmp_path / "a.bin").write_bytes(b"tampered")
    with pytest.raises(lineage.LineageError, match="weights"):
        lineage.verify_chain(m3, TEST_START, SESSIONS)


def test_a_changed_ancestor_manifest_breaks_the_chain(tmp_path):
    m1, m2, m3 = _chain(tmp_path)
    d = json.loads(m2.read_text())
    d["seed"] = 99
    m2.write_text(json.dumps(d, sort_keys=True, indent=2))
    with pytest.raises(lineage.LineageError, match="parent"):
        lineage.verify_chain(m3, TEST_START, SESSIONS)


def test_a_missing_ancestor_breaks_the_chain(tmp_path):
    m1, m2, m3 = _chain(tmp_path)
    m1.unlink()
    with pytest.raises(lineage.LineageError):
        lineage.verify_chain(m3, TEST_START, SESSIONS)


def test_a_window_end_fed_on_or_after_the_cutoff_is_rejected(tmp_path):
    m1 = _mk(tmp_path, "a", date(2018, 1, 1), max_end=date(2018, 1, 1))
    with pytest.raises(lineage.LineageError, match="window end"):
        lineage.verify_chain(m1, TEST_START, SESSIONS)


def test_segments_split_on_exactly_more_than_30_days():
    base = np.array(["2020-01-01", "2020-01-31", "2020-03-02"], dtype="datetime64[D]")     # gaps 30 and 31
    assert windows.segments(base) == [(0, 2), (2, 3)]
    raw = np.array(["2020-01-01", "2020-01-31", "2020-03-02"], dtype="datetime64[D]")
    s = corpus.build_series(raw, [1, 1, 1], [1, 1, 1], [1, 1, 1], [1, 1, 1], [1, 1, 1])
    assert len(s.dates) == 1 and s.dates[0] == raw[1]                     # 30-day gap keeps its row, 31-day drops it
