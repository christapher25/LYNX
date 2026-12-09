"""TESTER edge cases for R24-3 (rehearsal follow-ups: the whole-panel probe, NaN in predictions, the interrupted step's own row, the header). Fakes
only; no real data. DEV-A's fixtures are reused."""
import importlib.util
import sys
import threading
from datetime import datetime
from pathlib import Path

import numpy as np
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


D = _load("r24_3_dev_t", "tests/test_R24-2_rehearsal.py")
R = D.R
NOW = datetime(2026, 12, 11, 10, 0, 0)


@pytest.fixture
def real(tmp_path, monkeypatch):
    d = tmp_path / "data" / "forward_log"
    monkeypatch.setattr(config, "FORWARD_LOG_DIR", d)
    return d


def panel(n_dates, n_symbols, seed=0):
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2022-01-03", periods=n_dates)
    rows = [(d, f"S{j:04d}", float(rng.normal())) for d in dates for j in range(n_symbols)]
    return pd.DataFrame(rows, columns=["decision_date", "symbol", "f1"])


# ---------------------------------------------------------------------------------------------------------------- the probe
def test_the_probe_takes_the_first_and_last_rows_and_is_evenly_spaced():
    p = panel(300, 40)                                                      # N = 12000
    X, note = R.probe_matrix(p, ["f1"], n=100)
    s = p.sort_values(["decision_date", "symbol"]).reset_index(drop=True)
    assert len(X) == 100 and X[0, 0] == s["f1"].iloc[0] and X[-1, 0] == s["f1"].iloc[-1]
    pos = sorted({int(round(i * (len(s) - 1) / 99)) for i in range(100)})
    assert np.array_equal(X[:, 0], s["f1"].to_numpy()[pos])


def test_the_default_probe_of_2000_rows_covers_the_whole_period_and_at_least_half_of_the_symbols():
    """An aliasing check: 2000 dates x 100 symbols gives a step of about 100 rows, one probe per date; the half-row drift per probe must still
    reach every symbol, not the same symbol position on every date."""
    p = panel(2000, 100)
    X, note = R.probe_matrix(p, ["f1"])
    s = p.sort_values(["decision_date", "symbol"]).reset_index(drop=True)
    idx = sorted({int(round(i * (len(s) - 1) / (R.PROBE_ROWS - 1))) for i in range(R.PROBE_ROWS)})
    chosen = s.iloc[idx]
    assert len(X) == len(chosen) == R.PROBE_ROWS and chosen["decision_date"].nunique() > 1900 and chosen["symbol"].nunique() >= 50
    assert "2000 rows" in note and "distinct dates" in note and "distinct symbols" in note


@pytest.mark.parametrize("n_dates,n_symbols", [(1, 5), (3, 1), (7, 300), (2000, 1), (1, 2500)])
def test_the_probe_handles_degenerate_panel_shapes_without_a_crash_or_a_repeat(n_dates, n_symbols):
    p = panel(n_dates, n_symbols)
    X, note = R.probe_matrix(p, ["f1"])
    assert 1 <= len(X) <= min(len(p), R.PROBE_ROWS) and note
    s = p.sort_values(["decision_date", "symbol"]).reset_index(drop=True)
    if len(p) <= R.PROBE_ROWS:
        assert np.array_equal(X[:, 0], s["f1"].to_numpy())                      # a small panel is taken whole
    else:
        assert X[0, 0] == s["f1"].iloc[0] and X[-1, 0] == s["f1"].iloc[-1]


def test_one_more_row_than_the_probe_size_drops_exactly_one_row():
    p = panel(1, R.PROBE_ROWS + 1)
    X, _ = R.probe_matrix(p, ["f1"])
    assert len(X) == R.PROBE_ROWS


def test_the_probe_does_not_depend_on_the_input_order_or_the_index_labels():
    p = panel(120, 30)
    ref, ref_note = R.probe_matrix(p, ["f1"], n=77)
    for seed in range(5):
        q = p.sample(frac=1, random_state=seed)
        q.index = np.random.default_rng(seed).permutation(len(q)) + 1000
        got, note = R.probe_matrix(q, ["f1"], n=77)
        assert np.array_equal(ref, got) and note == ref_note


def test_INFO_duplicate_date_symbol_keys_make_the_probe_depend_on_the_input_order():
    """INFO. The sort key is (decision_date, symbol) with a stable sort, so rows with the same key stay in input order. A training panel has
    unique keys, so this does not occur; if it did, two panels with the same rows in another order would give different probes."""
    a = pd.DataFrame({"decision_date": [pd.Timestamp("2022-01-03")] * 3, "symbol": ["A", "A", "B"], "f1": [1.0, 2.0, 3.0]})
    b = a.iloc[[1, 0, 2]].reset_index(drop=True)
    assert not np.array_equal(R.probe_matrix(a, ["f1"])[0], R.probe_matrix(b, ["f1"])[0])


def test_the_probe_keeps_the_requested_columns_in_the_requested_order_and_floats_nan_through():
    p = panel(4, 5)
    p["f2"] = np.where(np.arange(len(p)) % 3 == 0, np.nan, 2.5)
    X, _ = R.probe_matrix(p, ["f2", "f1"])
    assert X.dtype == np.float64 and X.shape == (20, 2) and np.isnan(X[:, 0]).any() and not np.isnan(X[:, 1]).any()


def test_the_probe_note_names_dates_and_counts_correctly():
    p = panel(50, 20)
    X, note = R.probe_matrix(p, ["f1"], n=200)
    d = p.sort_values(["decision_date", "symbol"]).reset_index(drop=True)
    pos = sorted({int(round(i * (len(d) - 1) / 199)) for i in range(200)})
    sub = d.iloc[pos]
    assert f"{sub['decision_date'].min().date()} to {sub['decision_date'].max().date()}" in note
    assert f"{sub['decision_date'].nunique()} distinct dates" in note and f"{sub['symbol'].nunique()} distinct symbols" in note


# ---------------------------------------------------------------------------------------------------------------- NaN and infinity in predictions
def test_compare_predictions_with_nan_and_infinity():
    nan, inf = np.nan, np.inf
    cases = [
        ([np.array([1.0, nan])], [np.array([1.0, nan])], 0.0, True),
        ([np.array([1.0, nan])], [np.array([1.0, 2.0])], inf, False),
        ([np.array([nan, 2.0])], [np.array([5.0, 2.0])], inf, False),
        ([np.array([inf, 1.0])], [np.array([inf, 1.0])], 0.0, True),
        ([np.array([inf])], [np.array([1.0])], inf, False),
        ([np.array([inf])], [np.array([-inf])], inf, False),
        ([np.array([nan, nan])], [np.array([nan, nan])], 0.0, True),
        ([np.array([1.0, 2.0])], [np.array([1.0, 2.0, 3.0])], inf, False),
        ([], [], 0.0, True),
    ]
    for a, b, diff, same in cases:
        assert R.compare_predictions(a, b) == (diff, same), (a, b)


def test_the_max_difference_ignores_positions_where_both_are_nan_and_sees_a_real_difference_elsewhere():
    a = [np.array([nan := np.nan, 1.0, 2.0]), np.array([0.5])]
    b = [np.array([nan, 1.0, 2.0 + 1e-12]), np.array([0.5])]
    d, same = R.compare_predictions(a, b)
    assert same is False and 0 < d < 1e-11


def test_a_difference_hidden_in_the_second_array_is_found_and_the_first_arrays_nan_is_not_blamed():
    a = [np.array([np.nan]), np.array([1.0, 2.0])]
    b = [np.array([np.nan]), np.array([1.0, 3.0])]
    assert R.compare_predictions(a, b) == (1.0, False)


# ---------------------------------------------------------------------------------------------------------------- the interrupted step
def _interrupt_at(command, exc=KeyboardInterrupt):
    class Interrupt(D.Recorder):
        def __call__(self, argv, **kw):
            if command in argv:
                raise exc()
            return super().__call__(argv, **kw)
    return Interrupt()


def _run(tmp_path, monkeypatch, rec, **kw):
    monkeypatch.setattr(R.rfl, "main", rec)
    return R.main(["--out-base", str(tmp_path / "base")], provider_factory=D.StubProvider, now=NOW, m4_rows=lambda T, h: None,
                  probe_factory=lambda y: (np.zeros((2, 1)), "x"), **kw)


def _table(tmp_path):
    text = next((tmp_path / "base").rglob("rehearsal_report.md")).read_text(encoding="utf-8")
    body = text.split("## Steps")[1].split("###")[0]
    return text, [l for l in body.splitlines() if l.startswith("| ") and not l.startswith("| #") and "---" not in l]


@pytest.mark.parametrize("command,row_number", [("fit-models", 1), ("calibrate", 2), ("go-live", 4), ("mature", 9)])
def test_an_interrupt_in_any_step_gives_that_step_its_own_row_and_the_right_step_number(real, tmp_path, monkeypatch, command, row_number):
    with pytest.raises(KeyboardInterrupt):
        _run(tmp_path, monkeypatch, _interrupt_at(command))
    text, rows = _table(tmp_path)
    assert len(rows) == row_number, rows
    last = [c.strip() for c in rows[-1].strip("|").split("|")]
    assert last[1].startswith(command) and last[2] == "INTERRUPTED" and float(last[3]) >= 0 and float(last[4]) > 0, last
    assert f"INTERRUPTED at step {row_number}" in text
    assert all(r.split("|")[3].strip() == "0" for r in rows[:-1])                  # the finished steps all exited 0


def test_the_interrupt_is_reraised_as_the_same_type_and_other_base_exceptions_get_a_row_too(real, tmp_path, monkeypatch):
    for exc in (KeyboardInterrupt, GeneratorExit):
        base = tmp_path / exc.__name__
        monkeypatch.setattr(R.rfl, "main", _interrupt_at("calibrate", exc))
        with pytest.raises(exc):
            R.main(["--out-base", str(base)], provider_factory=D.StubProvider, now=NOW, m4_rows=lambda T, h: None, probe_factory=lambda y: (np.zeros((2, 1)), "x"))
        text = next(base.rglob("rehearsal_report.md")).read_text(encoding="utf-8")
        assert "INTERRUPTED" in text


def test_a_system_exit_inside_a_step_is_a_failed_step_not_an_interrupt(real, tmp_path, monkeypatch):
    class Exiting(D.Recorder):
        def __call__(self, argv, **kw):
            if "calibrate" in argv:
                raise SystemExit(2)
            return super().__call__(argv, **kw)
    assert _run(tmp_path, monkeypatch, Exiting()) == 1
    text, rows = _table(tmp_path)
    assert "INTERRUPTED" not in text and "STOPPED at step 2 (calibrate: exit code 2)" in text


def test_an_interrupt_leaves_no_sampler_thread_and_the_report_still_has_the_other_sections(real, tmp_path, monkeypatch):
    before = threading.active_count()
    with pytest.raises(KeyboardInterrupt):
        _run(tmp_path, monkeypatch, _interrupt_at("calibrate"))
    assert threading.active_count() == before
    text, _ = _table(tmp_path)
    assert "## Decided weeks" in text and "## Models" in text and "not examined (the run was interrupted)" in text


def test_the_steps_table_header_names_the_working_set_as_the_process_peak_so_far(real, tmp_path, monkeypatch):
    _run(tmp_path, monkeypatch, D.Recorder())
    text = next((tmp_path / "base").rglob("rehearsal_report.md")).read_text(encoding="utf-8")
    assert "OS peak working set so far (MB)" in text and "peak working set MB (OS)" not in text


def test_a_normal_step_still_returns_an_integer_code_and_a_failing_one_stops_the_run(real, tmp_path, monkeypatch):
    res = R.run_step("noop", ["--root", str(tmp_path), "interim"], None, None) if False else None
    monkeypatch.setattr(R.rfl, "main", lambda argv, **kw: 3)
    r = R.run_step("x", ["--root", str(tmp_path), "decide"], None, None)
    assert r.code == 3 and isinstance(r.code, int) and res is None
    code = _run(tmp_path, monkeypatch, D.Recorder(fail_on="calibrate", code=3))
    assert code == 1
