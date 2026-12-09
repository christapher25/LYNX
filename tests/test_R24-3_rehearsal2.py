"""R24-3 (TESTER R24-2 round 2): the probe covers the whole panel, NaN-aware comparison, a row for an interrupted step, a renamed RAM header.
Replaces the tester's KNOWN_GAP tests for the narrow probe, NaN and the missing interrupted row, and the first-N probe test of test_R24-2_round2.py."""
import importlib.util
import math
import sys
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


D = _load("r24_3_dev", "tests/test_R24-2_rehearsal.py")
R = D.R
NOW = datetime(2026, 12, 11, 10, 0, 0)


@pytest.fixture
def real(tmp_path, monkeypatch):
    d = tmp_path / "data" / "forward_log"
    monkeypatch.setattr(config, "FORWARD_LOG_DIR", d)
    return d


def panel(n_dates=120, n_sym=60):
    dates = pd.bdate_range("2021-01-04", periods=n_dates)
    return pd.DataFrame([(d, f"S{i:04d}", float(k * n_sym + i)) for k, d in enumerate(dates) for i in range(n_sym)], columns=["decision_date", "symbol", "f1"])


# ---------------------------------------------------------------------------------------------------------------- the probe
def test_the_probe_is_2000_rows_spread_over_the_whole_panel_first_and_last_included():
    assert R.PROBE_ROWS == 2000
    p = panel()
    X, note = R.probe_matrix(p, ["f1"])
    ordered = p.sort_values(["decision_date", "symbol"])
    assert len(X) == 2000 and X[0, 0] == ordered["f1"].iloc[0] and X[-1, 0] == ordered["f1"].iloc[-1]
    dates_hit = ordered["decision_date"].iloc[[int(np.where(ordered["f1"].to_numpy() == v)[0][0]) for v in X[:, 0]]]
    assert dates_hit.nunique() >= 50 and dates_hit.min() == ordered["decision_date"].min() and dates_hit.max() == ordered["decision_date"].max()


def test_the_positions_are_round_i_times_n_minus_1_over_k_minus_1_without_duplicates():
    p = panel(n_dates=40, n_sym=70)                                       # 2800 rows
    X, _ = R.probe_matrix(p, ["f1"], n=2000)
    N, k = 2800, 2000
    want = sorted({round(i * (N - 1) / (k - 1)) for i in range(k)})
    ordered = p.sort_values(["decision_date", "symbol"])["f1"].to_numpy()
    assert np.array_equal(X[:, 0], ordered[want])


def test_a_small_panel_is_taken_whole_and_a_dedupe_never_repeats_a_row():
    p = panel(n_dates=5, n_sym=7)
    X, _ = R.probe_matrix(p, ["f1"], n=2000)
    assert len(X) == 35 and len(set(X[:, 0])) == 35
    X2, _ = R.probe_matrix(p, ["f1"], n=40)
    assert len(X2) == 35
    X3, _ = R.probe_matrix(p, ["f1"], n=20)
    assert len(X3) == len(set(X3[:, 0])) and len(X3) <= 20


def test_shuffling_the_panel_gives_the_same_probe():
    p = panel()
    X, note = R.probe_matrix(p, ["f1"])
    for seed in (1, 2):
        X2, note2 = R.probe_matrix(p.sample(frac=1, random_state=seed), ["f1"])
        assert np.array_equal(X, X2) and note == note2


def test_the_note_names_the_date_range_and_the_numbers_of_distinct_dates_and_symbols():
    p = panel(n_dates=120, n_sym=60)
    X, note = R.probe_matrix(p, ["f1"])
    assert "2021-01-04" in note and str(p["decision_date"].max().date()) in note
    assert "distinct dates" in note and "distinct symbols" in note and "evenly spaced" in note and "(decision_date, symbol)" in note
    import re
    nd = int(re.search(r"(\d+) distinct dates", note).group(1))
    ns = int(re.search(r"(\d+) distinct symbols", note).group(1))
    assert nd >= 50 and ns == 60


# ---------------------------------------------------------------------------------------------------------------- NaN
def test_two_nan_identical_prediction_sets_are_identical_and_the_difference_ignores_the_shared_nan():
    a = [np.array([0.1, np.nan, 0.3])]
    assert R.compare_predictions(a, [np.array([0.1, np.nan, 0.3])]) == (0.0, True)
    d, same = R.compare_predictions(a, [np.array([0.1, np.nan, 0.3 + 1e-12])])
    assert same is False and 0 < d < 1e-11


def test_a_nan_against_a_number_is_different_and_the_difference_is_infinite():
    d, same = R.compare_predictions([np.array([0.1, np.nan])], [np.array([0.1, 0.2])])
    assert same is False and d == math.inf
    d, same = R.compare_predictions([np.array([0.1, 0.2])], [np.array([0.1, np.nan])])
    assert same is False and d == math.inf


# ---------------------------------------------------------------------------------------------------------------- interrupted step and header
class Interrupt(D.Recorder):
    def __call__(self, argv, **kw):
        if "calibrate" in argv:
            raise KeyboardInterrupt
        return super().__call__(argv, **kw)


def test_an_interrupted_step_gets_its_own_row_with_wall_time_and_ram(real, tmp_path, monkeypatch):
    monkeypatch.setattr(R.rfl, "main", Interrupt())
    with pytest.raises(KeyboardInterrupt):
        R.main(["--out-base", str(tmp_path / "base")], provider_factory=D.StubProvider, now=NOW, m4_rows=lambda T, h: None,
               probe_factory=lambda y: (np.zeros((2, 1)), "x"))
    text = next((tmp_path / "base").rglob("rehearsal_report.md")).read_text(encoding="utf-8")
    table = text.split("## Steps")[1].split("###")[0]
    row = next(l for l in table.splitlines() if l.startswith("| 2 |"))
    cells = [c.strip() for c in row.strip("|").split("|")]
    assert cells[1] == "calibrate" and cells[2] == "INTERRUPTED"
    assert float(cells[3]) >= 0 and float(cells[4]) > 0                     # wall seconds and the sampled peak RSS so far
    assert "INTERRUPTED at step 2 (calibrate: KeyboardInterrupt)" in text and "| 1 | fit-models |" in table


def test_the_interrupted_row_also_carries_the_os_peak_working_set_where_psutil_has_it(real, tmp_path, monkeypatch):
    psutil = pytest.importorskip("psutil")
    if not hasattr(psutil.Process().memory_info(), "peak_wset"):
        pytest.skip("peak_wset exists on Windows only")
    monkeypatch.setattr(R.rfl, "main", Interrupt())
    with pytest.raises(KeyboardInterrupt):
        R.main(["--out-base", str(tmp_path / "base")], provider_factory=D.StubProvider, now=NOW, m4_rows=lambda T, h: None,
               probe_factory=lambda y: (np.zeros((2, 1)), "x"))
    text = next((tmp_path / "base").rglob("rehearsal_report.md")).read_text(encoding="utf-8")
    row = next(l for l in text.split("## Steps")[1].splitlines() if l.startswith("| 2 |"))
    assert float([c.strip() for c in row.strip("|").split("|")][5]) > 0


def test_the_ram_column_header_says_so_far(real, tmp_path, monkeypatch):
    monkeypatch.setattr(R.rfl, "main", D.Recorder())
    R.main(["--out-base", str(tmp_path / "b")], provider_factory=D.StubProvider, now=NOW, m4_rows=lambda T, h: None)
    text = next((tmp_path / "b").rglob("rehearsal_report.md")).read_text(encoding="utf-8")
    assert "OS peak working set so far (MB)" in text and "peak working set MB (OS)" not in text
