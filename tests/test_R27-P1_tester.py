"""R27-P1 TESTER edge cases for the PRISM pipeline. Synthetic only: no data, no .env, tmp_path only."""
from __future__ import annotations

import json
import warnings
from datetime import date, timedelta

import numpy as np
import pytest

DEFECT = lambda why: pytest.mark.xfail(strict=True, reason=why)   # flips to a failure when DEV fixes it; remove the mark then

from prism import corpus, lineage, normalise, windows

D = np.datetime64


def _raw(n, start="2020-01-01", seed=0, step=1):
    rng = np.random.default_rng(seed)
    dates = (D(start) + np.arange(n) * step).astype("datetime64[D]")
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    return dates, c * 0.999, c * 1.01, c * 0.99, c, rng.integers(1000, 5000, n).astype(float)


def _w(seed=1):
    s = corpus.build_series(*_raw(251, seed=seed))
    return s.values[:250].astype(np.float32).copy()


# ---- corpus / index edges -------------------------------------------------------------------------------
def test_empty_and_one_row_series_give_no_rows_and_no_windows():
    for n in (0, 1):
        s = corpus.build_series(*_raw(n))
        assert len(s.dates) == 0 and s.values.shape == (0, 6)
        assert len(windows.build_index([s])) == 0


def test_exactly_250_input_rows_give_one_window_and_249_give_none():
    one = corpus.build_series(*_raw(251))     # 250 input rows
    short = corpus.build_series(*_raw(250))   # 249 input rows
    assert len(windows.build_index([one])) == 1
    assert len(windows.build_index([short])) == 0


def test_nan_on_the_first_row_of_a_window_excludes_it_and_the_row_before_does_not():
    # 256 input rows -> window ends at input rows 249 (first) and 254 (second). Window two covers rows 5..254.
    d, o, h, l, c, v = _raw(257)
    c4 = c.copy()
    # NaN open on raw row 5 -> input row 4 (just before window two) ; raw row 6 -> input row 5 (first row of window two)
    o_before = o.copy(); o_before[5] = np.nan
    o_first = o.copy(); o_first[6] = np.nan
    before = windows.build_index([corpus.build_series(d, o_before, h, l, c4, v)])
    first = windows.build_index([corpus.build_series(d, o_first, h, l, c4, v)])
    assert list(before.end) == [254]      # input row 4 is in window one (rows 0..249) only
    assert list(first.end) == []          # input row 5 is in window one and window two (rows 5..254)


def test_duplicate_dates_do_not_create_a_gap_or_crash_and_are_not_silently_deduplicated():
    d, o, h, l, c, v = _raw(300)
    d = d.copy(); d[100] = d[99]                       # one duplicated date
    s = corpus.build_series(d, o, h, l, c, v)
    assert len(s.dates) == 299                         # pinned: duplicates are kept as rows (no dedup in build_series)
    assert len(windows.build_index([s])) >= 1


def test_infinite_price_is_nan_not_inf():
    d, o, h, l, c, v = _raw(20)
    h = h.copy(); h[5] = np.inf
    s = corpus.build_series(d, o, h, l, c, v)
    assert np.isnan(s.values[4, :4].astype(float)).all()
    assert not np.isinf(s.values.astype(float)).any()


def test_negative_volume_is_flagged_like_zero():
    d, o, h, l, c, v = _raw(20)
    v = v.copy(); v[7] = -5.0
    s = corpus.build_series(d, o, h, l, c, v)
    assert s.values[6, 5] == 1.0 and s.values[6, 4] == 0.0


def test_all_series_empty_gives_an_empty_index_and_eligible_and_replay_work_on_it():
    idx = windows.build_index([])
    assert len(idx) == 0
    assert len(windows.eligible(idx, date(2020, 1, 1))) == 0
    assert len(windows.replay(idx, date(2020, 1, 1))) == 0


def test_replay_frac_zero_and_one_and_other_seed_differs():
    idx = windows.build_index([corpus.build_series(*_raw(1500))])
    cut = date(2030, 1, 1)
    assert len(windows.replay(idx, cut, frac=0.0)) == 0
    assert len(windows.replay(idx, cut, frac=1.0)) == len(idx)
    a = windows.replay(idx, cut, frac=0.2, seed=1)
    b = windows.replay(idx, cut, frac=0.2, seed=2)
    assert len(a) == len(b) and not np.array_equal(a.end, b.end)
    assert len(set(a.end.tolist())) == len(a)           # without replacement


def test_cutoff_for_needs_60_sessions_before_the_year():
    sessions = [date(2015, 1, 1) + timedelta(days=i) for i in range(59)]
    with pytest.raises(ValueError):
        windows.cutoff_for(2015, sessions + [])          # nothing before 2015-01-01 at all
    s = [date(2014, 1, 1) + timedelta(days=i) for i in range(400)]
    assert windows.cutoff_for(2015, s) == s[s.index(date(2015, 1, 1)) - 60]


# ---- normalisation edges --------------------------------------------------------------------------------
def test_constant_prices_use_the_std_floor_and_give_finite_output():
    w = _w()
    w[:, :4] = 0.0
    x, loss = normalise.normalise_window(w, None)
    assert np.isfinite(x).all() and np.abs(x[:, :4]).max() == 0.0


@DEFECT("normalise_window with every patch masked returns NaN (mean of empty slice); TESTER F1")
def test_all_patches_masked_gives_finite_output():
    w = _w()
    with warnings.catch_warnings():
        warnings.simplefilter("error")                   # an empty-slice mean warning would be a NaN in the making
        x, loss = normalise.normalise_window(w, np.ones(50, bool))
    assert np.isfinite(x).all()


def test_wrong_shapes_are_refused_not_silently_broadcast():
    with pytest.raises(ValueError):
        normalise.normalise_window(np.zeros((249, 6), np.float32), None)
    with pytest.raises((ValueError, IndexError)):
        normalise.normalise_window(_w(), np.zeros(49, bool))


def test_the_input_window_is_not_modified():
    w = _w(); before = w.copy()
    normalise.normalise_window(w, normalise.draw_mask(np.random.default_rng(0)))
    assert np.array_equal(w, before)


def test_float16_input_is_accepted_and_output_is_float32():
    x, loss = normalise.normalise_window(_w().astype(np.float16), None)
    assert x.dtype == np.float32 and loss.shape == (250, 5)


def test_flag_column_is_passed_through_and_flagged_rows_are_zero_not_clipped_garbage():
    w = _w(); w[10:15, 4] = 0.0; w[10:15, 5] = 1.0
    x, loss = normalise.normalise_window(w, None)
    assert (x[10:15, 4] == 0.0).all() and (x[10:15, 5] == 1.0).all() and (x[:10, 5] == 0.0).all()


def test_draw_mask_is_deterministic_per_seed_and_varies_across_seeds():
    a = normalise.draw_mask(np.random.default_rng(5)); b = normalise.draw_mask(np.random.default_rng(5))
    c = normalise.draw_mask(np.random.default_rng(6))
    assert a.sum() == 20 and np.array_equal(a, b) and not np.array_equal(a, c)


# ---- lineage edges --------------------------------------------------------------------------------------
SESSIONS = [date(2012, 1, 1) + timedelta(days=i) for i in range(5000)]
START = date(2021, 6, 1)


def _mk(tmp_path, name, cutoff, parent=None, max_end=None):
    wp = tmp_path / f"{name}.bin"; wp.write_bytes(name.encode())
    inp = tmp_path / f"{name}.in"; inp.write_bytes(b"in")
    return lineage.write_manifest(
        weights_path=wp, fold=2021, cutoff=cutoff, parent_manifest=parent, input_files=[inp], eligible_count=1,
        max_window_end=max_end or (cutoff - timedelta(days=1)), code_commit="c", config_hash="h", seed=0)


def _limit():
    return SESSIONS[SESSIONS.index(START) - 60]


def test_embargo_boundary_cutoff_equal_to_the_limit_passes_and_one_day_later_fails(tmp_path):
    lim = _limit()
    lineage.verify_chain(_mk(tmp_path, "ok", lim), START, SESSIONS)
    with pytest.raises(lineage.LineageError):
        lineage.verify_chain(_mk(tmp_path, "late", lim + timedelta(days=1)), START, SESSIONS)


def test_equal_cutoffs_in_a_chain_pass_and_max_window_end_equal_to_cutoff_fails(tmp_path):
    m1 = _mk(tmp_path, "a", date(2019, 1, 1))
    m2 = _mk(tmp_path, "b", date(2019, 1, 1), parent=m1)
    lineage.verify_chain(m2, START, SESSIONS)
    bad = _mk(tmp_path, "c", date(2019, 1, 1), max_end=date(2019, 1, 1))
    with pytest.raises(lineage.LineageError):
        lineage.verify_chain(bad, START, SESSIONS)


@DEFECT("verify_chain raises KeyError for a missing weights_file/hash key; TESTER F2")
def test_a_manifest_missing_a_field_raises_lineage_error_not_keyerror(tmp_path):
    m = _mk(tmp_path, "a", date(2019, 1, 1))
    rec = json.loads(m.read_text()); del rec["weights_file"]; m.write_text(json.dumps(rec))
    with pytest.raises(lineage.LineageError):
        lineage.verify_chain(m, START, SESSIONS)


@DEFECT("verify_chain raises KeyError for a missing parent_manifest key; TESTER F2")
def test_a_manifest_missing_the_parent_key_raises_lineage_error(tmp_path):
    m = _mk(tmp_path, "a", date(2019, 1, 1))
    rec = json.loads(m.read_text()); del rec["parent_manifest"]; m.write_text(json.dumps(rec))
    with pytest.raises(lineage.LineageError):
        lineage.verify_chain(m, START, SESSIONS)


def test_a_corrupt_manifest_json_raises_lineage_error(tmp_path):
    m = _mk(tmp_path, "a", date(2019, 1, 1)); m.write_text("{not json")
    with pytest.raises(lineage.LineageError):
        lineage.verify_chain(m, START, SESSIONS)


def test_a_loop_in_the_chain_is_caught(tmp_path):
    m1 = _mk(tmp_path, "a", date(2019, 1, 1)); m2 = _mk(tmp_path, "b", date(2019, 1, 1), parent=m1)
    r = json.loads(m1.read_text()); r["parent_manifest"] = m2.name; r["parent_manifest_sha256"] = lineage.sha256_file(m2)
    m1.write_text(json.dumps(r))
    with pytest.raises(lineage.LineageError):
        lineage.verify_chain(m2, START, SESSIONS)


def test_a_test_start_too_early_for_the_calendar_is_refused(tmp_path):
    with pytest.raises(lineage.LineageError):
        lineage.verify_chain(_mk(tmp_path, "a", date(2012, 1, 1)), SESSIONS[10], SESSIONS)


def test_input_files_hash_changes_with_content_and_ignores_order(tmp_path):
    a = tmp_path / "a.x"; b = tmp_path / "b.x"; a.write_bytes(b"1"); b.write_bytes(b"2")
    h = lineage.input_files_hash([a, b])
    assert h == lineage.input_files_hash([b, a])
    b.write_bytes(b"3")
    assert h != lineage.input_files_hash([a, b])


@DEFECT("weights_file may be an absolute or ../ path outside the manifest folder; TESTER F3")
def test_a_weights_file_pointing_outside_the_manifest_folder_is_refused(tmp_path):
    m = _mk(tmp_path, "a", date(2019, 1, 1))
    outside = tmp_path.parent / "elsewhere.bin"; outside.write_bytes(b"a")
    rec = json.loads(m.read_text()); rec["weights_file"] = str(outside); rec["weights_sha256"] = lineage.sha256_file(outside)
    m.write_text(json.dumps(rec))
    with pytest.raises(lineage.LineageError):
        lineage.verify_chain(m, START, SESSIONS)
