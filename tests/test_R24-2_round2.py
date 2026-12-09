"""R24-2 round 2 (TESTER findings, LEAD's order): determinism by predictions on a probe matrix, a report on interrupt, a report with a damaged chain,
and the OS peak working set. Fakes only. The tester's KNOWN_GAP tests for the interrupt and the damaged chain, and its hash-based determinism test,
are replaced by the tests here (disclosed in the report)."""
import hashlib
import importlib.util
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import config
from vanta import forward_log as fl

ROOT = Path(__file__).resolve().parents[1]


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / file)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


D = _load("r24_2_dev_r2", "tests/test_R24-2_rehearsal.py")
R = D.R
NOW = datetime(2026, 12, 11, 10, 0, 0)


@pytest.fixture
def real(tmp_path, monkeypatch):
    d = tmp_path / "data" / "forward_log"
    monkeypatch.setattr(config, "FORWARD_LOG_DIR", d)
    return d


class FakeModel:
    def __init__(self, coef):
        self.coef = coef

    def predict(self, X):
        return np.asarray(X)[:, 0] * self.coef


def fake_loader(path):
    return FakeModel(float(Path(path).read_text().split("|")[0]))


def write_models(root, year=2027, coef=2.0, nudge=0.0):
    d = Path(root) / str(year)
    d.mkdir(parents=True)
    (d / "manifest.json").write_text("{}")
    for h in fl.HORIZONS:
        for r in fl.RUNS:
            for s in fl.seeds(r):
                (d / f"h{h}_r{r}_s{s}.model").write_text(f"{float(coef + (nudge if (h, r, s) == (fl.HORIZONS[-1], fl.RUNS[-1], fl.seeds(fl.RUNS[-1])[-1]) else 0.0))!r}|guid-{np.random.rand()}")


class Writer(D.Recorder):
    """Stands in for rfl.main and lays down fake model files for each fit-models step (bytes differ every time, as CatBoost's do)."""

    def __init__(self, sub_coefs=(2.0, 2.0), nudge=0.0, **kw):
        super().__init__(**kw)
        self.coefs, self.nudge, self.n_fit = list(sub_coefs), nudge, 0

    def __call__(self, argv, **kw):
        code = super().__call__(argv, **kw)
        if "fit-models" in argv:
            root = Path(argv[argv.index("--models") + 1]) if "--models" in argv else Path(argv[argv.index("--root") + 1]) / "models"
            write_models(root, coef=self.coefs[min(self.n_fit, len(self.coefs) - 1)], nudge=self.nudge if self.n_fit else 0.0)
            self.n_fit += 1
        return code


def probe_factory(year):
    return np.arange(40, dtype="float64").reshape(10, 4) + 0.5, "first 10 rows of a fake panel by (decision_date, symbol)"


def go(tmp_path, monkeypatch, rec, extra=(), probe=probe_factory):
    monkeypatch.setattr(R.rfl, "main", rec)
    base = tmp_path / "base"
    code = R.main(["--out-base", str(base), *extra], provider_factory=D.StubProvider, now=NOW, m4_rows=lambda T, h: None, probe_factory=probe,
                  model_loader=fake_loader)
    return code, next(base.rglob("rehearsal_report.md")).read_text(encoding="utf-8")


# ---------------------------------------------------------------------------------------------------------------- probe matrix
def test_the_probe_is_the_first_n_rows_ordered_by_date_then_symbol_whatever_the_panel_order():
    rng = np.random.default_rng(0)
    panel = pd.DataFrame({"decision_date": pd.to_datetime(["2020-01-03", "2020-01-02", "2020-01-02", "2020-01-03", "2020-01-02"]),
                          "symbol": ["B", "C", "A", "A", "B"], "f1": rng.normal(size=5), "f2": rng.normal(size=5)})
    X, note = R.probe_matrix(panel, ["f1", "f2"], n=3)
    X2, _ = R.probe_matrix(panel.sample(frac=1, random_state=3), ["f1", "f2"], n=3)
    want = panel.sort_values(["decision_date", "symbol"]).head(3)[["f1", "f2"]].to_numpy("float64")
    assert X.dtype == np.float64 and np.array_equal(X, want) and np.array_equal(X, X2)
    assert "first 3 rows" in note and "decision_date" in note and "symbol" in note


# ---------------------------------------------------------------------------------------------------------------- fingerprint and comparison
def test_the_fingerprint_is_the_sha256_of_the_float64_predictions_in_h_run_seed_order_and_ignores_file_bytes(tmp_path):
    X = probe_factory(2027)[0]
    write_models(tmp_path / "a")
    write_models(tmp_path / "b")                                                       # different guid bytes, same predictions
    fa, preds = R.prediction_fingerprint(tmp_path / "a", 2027, X, loader=fake_loader)
    fb, _ = R.prediction_fingerprint(tmp_path / "b", 2027, X, loader=fake_loader)
    want = hashlib.sha256(b"".join(np.asarray(X[:, 0] * 2.0, dtype="float64").tobytes() for _ in range(len(fl.HORIZONS) * len(fl.RUNS) * 5))).hexdigest()
    assert fa == fb == want and len(preds) == len(fl.HORIZONS) * len(fl.RUNS) * 5


def test_one_last_bit_in_one_model_changes_the_fingerprint_and_shows_in_the_max_difference(tmp_path):
    X = probe_factory(2027)[0]
    write_models(tmp_path / "a")
    write_models(tmp_path / "b", nudge=2.0 * np.finfo(float).eps)
    fa, pa = R.prediction_fingerprint(tmp_path / "a", 2027, X, loader=fake_loader)
    fb, pb = R.prediction_fingerprint(tmp_path / "b", 2027, X, loader=fake_loader)
    diff, same = R.compare_predictions(pa, pb)
    assert fa != fb and not same and diff > 0
    assert R.compare_predictions(pa, pa) == (0.0, True)


# ---------------------------------------------------------------------------------------------------------------- the report
def test_the_determinism_check_compares_predictions_and_says_identical_yes_when_the_files_differ_but_the_predictions_do_not(real, tmp_path, monkeypatch):
    code, text = go(tmp_path, monkeypatch, Writer(), ["--check-determinism"])
    assert code == 0 and "identical: YES" in text and "max |diff|: 0" in text
    assert "Prediction fingerprint" in text and "first 10 rows of a fake panel" in text and "integrity hash" in text


def test_a_changed_prediction_gives_identical_no_and_the_max_difference(real, tmp_path, monkeypatch):
    code, text = go(tmp_path, monkeypatch, Writer(nudge=0.5), ["--check-determinism"])
    assert "identical: NO" in text and "max |diff|: 0" not in text


def test_without_the_flag_the_first_fit_fingerprint_is_still_written(real, tmp_path, monkeypatch):
    code, text = go(tmp_path, monkeypatch, Writer())
    assert "Prediction fingerprint" in text and "Determinism: not tested" in text and "identical:" not in text


def test_no_models_written_means_no_probe_is_built_and_the_report_says_so(real, tmp_path, monkeypatch):
    def boom(year):
        raise AssertionError("the probe must not be built without models")
    code, text = go(tmp_path, monkeypatch, D.Recorder(), probe=boom)
    assert "not written" in text and "Prediction fingerprint: not computed" in text


def test_a_probe_or_loader_failure_is_written_in_the_report_not_raised(real, tmp_path, monkeypatch):
    def bad(year):
        raise RuntimeError("panel unavailable")
    code, text = go(tmp_path, monkeypatch, Writer(), ["--check-determinism"], probe=bad)
    assert code == 0 and "panel unavailable" in text


# ---------------------------------------------------------------------------------------------------------------- interrupt and damaged chain
def test_a_keyboard_interrupt_still_writes_the_report_with_the_steps_so_far_and_reraises(real, tmp_path, monkeypatch):
    class Interrupt(D.Recorder):
        def __call__(self, argv, **kw):
            if "calibrate" in argv:
                raise KeyboardInterrupt
            return super().__call__(argv, **kw)
    monkeypatch.setattr(R.rfl, "main", Interrupt())
    with pytest.raises(KeyboardInterrupt):
        R.main(["--out-base", str(tmp_path / "base")], provider_factory=D.StubProvider, now=NOW, m4_rows=lambda T, h: None, probe_factory=probe_factory,
               model_loader=fake_loader)
    (rep,) = list((tmp_path / "base").rglob("rehearsal_report.md"))
    text = rep.read_text(encoding="utf-8")
    assert "INTERRUPTED at step 2" in text and "calibrate" in text and "| 1 | fit-models |" in text


def test_a_damaged_chain_does_not_stop_the_report(real, tmp_path, monkeypatch):
    class Damaging(D.Recorder):
        def __call__(self, argv, **kw):
            code = super().__call__(argv, **kw)
            if "decide" in argv:
                root = Path(argv[argv.index("--root") + 1])
                root.mkdir(parents=True, exist_ok=True)
                (root / "chain.jsonl").write_text("{not json\n", encoding="utf-8")
            return code
    code, text = go(tmp_path, monkeypatch, Damaging())
    assert "## Decided weeks" in text and "could not be read" in text and "| verify-chain |" in text


# ---------------------------------------------------------------------------------------------------------------- the OS peak
def test_each_step_records_the_os_peak_working_set_beside_the_sampler(real, tmp_path, monkeypatch):
    psutil = pytest.importorskip("psutil")
    if not hasattr(psutil.Process().memory_info(), "peak_wset"):
        pytest.skip("peak_wset exists on Windows only")
    monkeypatch.setattr(R.rfl, "main", D.Recorder())
    res = R.run_step("x", ["--root", str(tmp_path), "interim"], None, D.StubProvider())
    assert res.peak_wset_mb > 0 and res.peak_wset_mb >= res.peak_rss_mb * 0.5
    code, text = go(tmp_path / "g", monkeypatch, D.Recorder())
    assert "peak working set MB (OS)" in text


def test_the_peak_working_set_is_nan_not_a_crash_when_psutil_has_no_such_field(monkeypatch):
    class Info:
        rss = 2 ** 20 * 5
    class P:
        def memory_info(self):
            return Info()
    fake = type(sys)("psutil")
    fake.Process = P
    monkeypatch.setitem(sys.modules, "psutil", fake)
    v = R._peak_wset_mb()
    assert v != v
