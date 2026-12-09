"""TESTER edge cases for R24-2 (the forward-log rehearsal driver). Fakes only; no real data, no real log, no clone. DEV-A's fixtures are reused.
Tests marked KNOWN_GAP pin TODAY's behaviour reported as a finding."""
import hashlib
import importlib.util
import json
import os
import subprocess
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


D = _load("r24_2_dev_t", "tests/test_R24-2_rehearsal.py")
R, A = D.R, D.A
NOW = datetime(2026, 12, 11, 10, 0, 0)


def snap(root):
    return D.snap(root)


@pytest.fixture
def real(tmp_path, monkeypatch):
    d = tmp_path / "data" / "forward_log"
    monkeypatch.setattr(config, "FORWARD_LOG_DIR", d)
    return d


def refuses(base, **kw):
    return R.main(["--out-base", str(base)], provider_factory=D.StubProvider, now=NOW, **kw)


# ---------------------------------------------------------------------------------------------------------------- the folder
def test_a_sibling_whose_name_only_starts_like_the_real_folder_is_allowed(real, tmp_path, monkeypatch):
    """The relation test is by path component, not by string prefix: `forward_log2` and `forward_log_rehearsal` are not the real folder."""
    real.mkdir(parents=True)
    monkeypatch.setattr(R.rfl, "main", D.Recorder())
    for name in ("forward_log2", "forward_log_rehearsal", "forward_log.bak"):
        base = real.parent / name
        assert refuses(base) == 0, name


def test_the_real_folder_is_refused_in_any_spelling_including_other_case_and_a_trailing_separator(real, tmp_path):
    real.mkdir(parents=True)
    for spelling in (str(real) + os.sep, str(real).upper(), str(real).lower(), os.path.join(str(real), "."), os.path.join(str(real), "a", "..")):
        before = snap(tmp_path)
        assert refuses(spelling) == 2, spelling
        assert snap(tmp_path) == before, spelling


def test_a_relative_base_that_resolves_to_the_real_folder_is_refused(real, tmp_path, monkeypatch):
    real.mkdir(parents=True)
    monkeypatch.chdir(real)
    for rel in (".", "..\\forward_log", "../forward_log", "inner/.."):
        assert refuses(rel) == 2, rel


@pytest.mark.skipif(os.name != "nt", reason="NTFS junctions: Windows only")
def test_a_junction_to_the_real_folder_is_refused(real, tmp_path):
    """mklink /J needs no privilege (unlike a symlink on this machine), so DEV-A's symlink test is skipped here; a junction is the realistic
    way a folder ends up aliased on Windows."""
    real.mkdir(parents=True)
    link = tmp_path / "junction"
    got = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(real)], capture_output=True, text=True)
    if got.returncode != 0:
        pytest.skip(f"could not create a junction: {got.stdout} {got.stderr}")
    before = snap(real)
    assert refuses(link) == 2
    assert refuses(link / "inner") == 2
    assert snap(real) == before and list(real.iterdir()) == []


def test_nothing_is_created_outside_the_new_subfolder_by_a_full_run(real, tmp_path, monkeypatch):
    monkeypatch.setattr(R.rfl, "main", D.Recorder())
    before = {p for p in tmp_path.rglob("*")}
    assert R.main(["--out-base", str(tmp_path / "base")], provider_factory=D.StubProvider, now=NOW, m4_rows=lambda T, h: None) == 0
    created = {p for p in tmp_path.rglob("*")} - before
    sub = tmp_path / "base" / NOW.strftime("%Y%m%dT%H%M%S")
    assert created and all(p == tmp_path / "base" or sub in p.parents or p == sub for p in created), sorted(created)
    assert not real.exists()


def test_INFO_a_calendar_refusal_leaves_an_empty_subfolder_behind(real, tmp_path, monkeypatch):
    """INFO. The folder is created before the weeks are chosen: asking for more weeks than the window holds returns 2 but leaves an empty
    timestamped folder (nothing sensitive, never reused, never deleted)."""
    monkeypatch.setattr(R.rfl, "main", D.Recorder())
    code = R.main(["--out-base", str(tmp_path / "base"), "--weeks", "40"], provider_factory=D.StubProvider, now=NOW)
    assert code == 2
    (sub,) = list((tmp_path / "base").iterdir())
    assert list(sub.rglob("*")) == []


# ---------------------------------------------------------------------------------------------------------------- choosing the weeks and the go-live
def test_a_friday_holiday_makes_thursday_the_week_end_and_counts_as_crossing_a_holiday():
    cal = pd.bdate_range("2026-09-01", "2026-11-30").drop([pd.Timestamp("2026-10-02")])
    ends = R.week_ends(cal, "2026-09-25", "2026-10-09")
    thu = [e for e in ends if e[0] == pd.Timestamp("2026-10-01")]
    assert thu and thu[0][1] == pd.Timestamp("2026-10-05") and thu[0][2] == [pd.Timestamp("2026-10-02")]


def test_a_holiday_inside_a_week_is_not_a_crossing():
    cal = pd.bdate_range("2026-09-01", "2026-11-30").drop([pd.Timestamp("2026-10-07")])         # a Wednesday
    weeks, crosses = R.choose_weeks(cal, "2026-09-25", "2026-10-31", 3)
    assert crosses is False and all(w[2] == [] for w in weeks)


def test_the_window_choice_is_the_first_one_that_crosses_and_is_consecutive():
    cal = pd.bdate_range("2026-01-01", "2026-12-11").drop([pd.Timestamp("2026-10-02")])
    weeks, crosses = R.choose_weeks(cal, "2026-09-01", "2026-10-31", 4)
    assert crosses and len(weeks) == 4 and any(w[2] for w in weeks)
    days = [w[0] for w in weeks]
    assert all((b - a).days in (7, 6) for a, b in zip(days, days[1:])), days                      # consecutive week ends (a holiday week is 6 days)


def test_go_live_is_the_first_session_of_the_first_decision_week_even_when_monday_is_a_holiday(real):
    cal = D.CAL                                                                                   # Monday 2026-09-14 is a holiday
    assert R.go_live_date(cal, pd.Timestamp("2026-09-18")) == pd.Timestamp("2026-09-15")
    assert R.go_live_date(cal, pd.Timestamp("2026-09-25")) == pd.Timestamp("2026-09-21")


def test_the_go_live_clock_is_its_own_morning_and_every_decide_clock_is_8pm_of_its_T(real, tmp_path, monkeypatch):
    rec = D.Recorder()
    monkeypatch.setattr(R.rfl, "main", rec)
    R.main(["--out-base", str(tmp_path / "base")], provider_factory=D.StubProvider, now=NOW, m4_rows=lambda T, h: None)
    clocks = {c[0] + (" " + c[1][c[1].index("--date") + 1] if "--date" in c[1] else ""): c[3] for c in rec.calls}
    live = next(v for k, v in clocks.items() if k.startswith("go-live"))
    assert live.hour == 8 and live.minute == 0 and live.tzinfo == fl.IST
    for k, v in clocks.items():
        if k.startswith("decide "):
            assert v.date().isoformat() == k.split()[1] and (v.hour, v.minute) == (20, 0) and v.tzinfo == fl.IST, k
            assert v > live


# ---------------------------------------------------------------------------------------------------------------- the steps
def test_the_run_never_passes_a_guard_or_a_root_other_than_its_subfolder_to_any_step(real, tmp_path, monkeypatch):
    rec = D.Recorder()
    monkeypatch.setattr(R.rfl, "main", rec)
    R.main(["--out-base", str(tmp_path / "base")], provider_factory=D.StubProvider, now=NOW, m4_rows=lambda T, h: None)
    sub = str(tmp_path / "base" / NOW.strftime("%Y%m%dT%H%M%S"))
    assert rec.calls
    for cmd, argv, kw, _ in rec.calls:
        assert set(kw) == {"clock", "provider"}, (cmd, kw)
        assert argv[0] == "--root" and argv[1] == sub, (cmd, argv)
        assert sum(a == "--root" for a in argv) == 1 and "--force" not in argv and "--guard" not in argv


def test_a_step_that_exits_with_system_exit_is_read_as_its_code(real, tmp_path, monkeypatch):
    class Exiting(D.Recorder):
        def __call__(self, argv, **kw):
            cmd = next(a for a in argv if a in ("fit-models", "calibrate", "mature-calibration", "go-live", "decide", "mature", "recheck",
                                                "interim", "verify-chain"))
            self.calls.append((cmd, argv, kw, None))
            if cmd == "calibrate":
                raise SystemExit(2)
            return 0
    monkeypatch.setattr(R.rfl, "main", Exiting())
    code = R.main(["--out-base", str(tmp_path / "base")], provider_factory=D.StubProvider, now=NOW, m4_rows=lambda T, h: None)
    assert code == 1
    report = next((tmp_path / "base").rglob("rehearsal_report.md")).read_text(encoding="utf-8")
    assert "STOPPED at step 2 (calibrate: exit code 2)" in report and "mature-calibration" not in report.split("## Decided weeks")[0].split("### ")[0]


def test_INFO_a_bare_sys_exit_is_read_as_a_failed_step(real, tmp_path, monkeypatch):
    """INFO. `SystemExit(None)` (a bare `sys.exit()`) means success in Python; the driver reads any non-int as 1 and stops. Conservative."""
    class Bare(D.Recorder):
        def __call__(self, argv, **kw):
            raise SystemExit()
    monkeypatch.setattr(R.rfl, "main", Bare())
    assert R.main(["--out-base", str(tmp_path / "base")], provider_factory=D.StubProvider, now=NOW, m4_rows=lambda T, h: None) == 1


# ---------------------------------------------------------------------------------------------------------------- the report
def test_the_report_marks_a_week_where_the_symbol_count_differs_from_m4s(real, tmp_path, monkeypatch):
    sub = tmp_path / "sub"
    log = A.mklog(sub.parent, A.Clock("2027-01-09 12:00:00"))
    log.root = sub / "log"
    A.add_week(fl.ForwardLog(sub, clock=A.Clock("2027-01-09 12:00:00"), commit="c0ffee"), "2027-01-08", "2027-01-11")
    weeks = [(pd.Timestamp("2027-01-08"), pd.Timestamp("2027-01-11"), [])]
    same = R.week_section(sub, weeks, D.StubProvider(), lambda T, h: 6)
    diff = R.week_section(sub, weeks, D.StubProvider(), lambda T, h: 7)
    none = R.week_section(sub, weeks, D.StubProvider(), lambda T, h: None)
    assert any("equal symbol count" in l for l in same) and not any("differs" in l for l in same)
    assert any("**differs**" in l for l in diff)
    assert any("none on file" in l for l in none)


def test_INFO_a_missing_weekday_in_the_data_is_reported_as_a_holiday_gap():
    """INFO. The holiday is read from a gap in the data calendar, so a weekday whose bhavcopy file is simply missing (a failed crawl) looks
    the same; the report says 'named from the data gap' and the NSE circular must confirm it."""
    cal = pd.bdate_range("2026-09-01", "2026-11-30").drop([pd.Timestamp("2026-10-02")])           # could be a holiday or a missing file
    (_, _, gap), = [e for e in R.week_ends(cal, "2026-10-01", "2026-10-01")]
    assert gap == [pd.Timestamp("2026-10-02")]


def test_the_peak_rss_sampler_reports_a_positive_number_and_leaves_no_thread(real, tmp_path, monkeypatch):
    import threading
    monkeypatch.setattr(R.rfl, "main", lambda argv, **kw: 0)
    before = threading.active_count()
    res = R.run_step("noop", ["--root", str(tmp_path), "interim"], None, None)
    assert res.code == 0 and res.seconds >= 0 and res.peak_rss_mb > 0 and threading.active_count() == before


def test_a_crashing_step_is_code_99_with_the_message_in_the_tail_and_no_thread_is_left(real, tmp_path, monkeypatch):
    import threading

    def boom(argv, **kw):
        raise MemoryError("out of memory in the fit")
    monkeypatch.setattr(R.rfl, "main", boom)
    before = threading.active_count()
    res = R.run_step("fit-models", ["--root", str(tmp_path), "fit-models"], None, None)
    assert res.code == 99 and "MemoryError" in res.tail and "out of memory" in res.tail and threading.active_count() == before


# ---------------------------------------------------------------------------------------------------------------- determinism (the report's claim)
def test_KNOWN_GAP_two_identical_catboost_fits_give_different_model_files_so_the_hash_is_not_a_reproducibility_check(tmp_path):
    """MEDIUM (for the report's claim, not for the log). CatBoost writes `train_finish_time` and a random `model_guid` into every saved
    model, so two fits of the same data and seed give identical predictions but different file bytes. The forward log's model hash (SHA-256 of
    the manifest of file hashes) is therefore an integrity hash, not a fingerprint of the fit: `--check-determinism` will print
    'deterministic: NO' for a deterministic fit, and 'the same commit gives the same hash' (the brief's expectation for LEAD's comparison) is
    false. Compare predictions on a fixed probe matrix instead."""
    cb = pytest.importorskip("catboost")
    import time
    rng = np.random.default_rng(0)
    X = rng.normal(size=(300, 4))
    y = X[:, 0] + rng.normal(size=300) * 0.1
    hashes, preds = [], []
    for k in range(2):
        m = cb.CatBoostRegressor(iterations=20, depth=3, learning_rate=0.08, l2_leaf_reg=10, random_seed=3, verbose=0, thread_count=1,
                                  allow_writing_files=False, train_dir=str(tmp_path / f'cb{k}'))
        m.fit(X, y)
        path = tmp_path / f"m{k}.model"
        m.save_model(str(path))
        hashes.append(hashlib.sha256(path.read_bytes()).hexdigest())
        preds.append(cb.CatBoostRegressor().load_model(str(path)).predict(X[:20]))
        time.sleep(1.1)
    assert np.array_equal(preds[0], preds[1])
    assert hashes[0] != hashes[1]


def test_without_the_flag_the_report_says_determinism_was_not_tested(real, tmp_path, monkeypatch):
    monkeypatch.setattr(R, "_model_hash", lambda *a, **k: "aa")
    monkeypatch.setattr(R.rfl, "main", D.Recorder())
    R.main(["--out-base", str(tmp_path / "plain")], provider_factory=D.StubProvider, now=NOW, m4_rows=lambda T, h: None)
    text = next((tmp_path / "plain").rglob("rehearsal_report.md")).read_text(encoding="utf-8")
    assert "Determinism: not tested" in text and "2027 integrity hash" in text and "aa" in text


# ================================================================================================================ round 2
def test_the_probe_is_one_narrow_slice_of_the_earliest_date_KNOWN_GAP():
    """LOW. `probe_matrix` takes the first 200 rows ordered by (decision_date, symbol): on a real panel with about 500 candidates per date that
    is 200 symbols (the alphabetically first) of ONE date, the earliest. Two fits that differ elsewhere (other dates, other symbols, other
    regions of feature space) can give identical predictions on this slice, so `identical: YES` is weaker than it reads. Evenly spaced rows
    across the whole panel cost nothing more."""
    dates = pd.bdate_range("2022-01-03", periods=5)
    panel = pd.DataFrame([(d, f"S{i:04d}", float(i)) for d in dates for i in range(400)], columns=["decision_date", "symbol", "f1"])
    X, note = R.probe_matrix(panel.sample(frac=1, random_state=1), ["f1"])
    assert len(X) == 200 and sorted(set(X[:, 0])) == [float(i) for i in range(200)]               # symbols S0000..S0199 only
    first = panel.sort_values(["decision_date", "symbol"]).head(200)
    assert first["decision_date"].nunique() == 1 and first["decision_date"].iloc[0] == dates[0]


def test_identical_predictions_containing_nan_are_reported_as_not_identical_KNOWN_GAP():
    """INFO. `np.array_equal` treats NaN as unequal, so two fits whose predictions are identical but contain NaN report `identical: NO` (and a
    NaN max difference). CatBoost does not return NaN for NaN inputs, so this only matters for a loader that does; `equal_nan=True` fixes it."""
    a = [np.array([0.1, np.nan, 0.3])]
    diff, same = R.compare_predictions(a, [np.array([0.1, np.nan, 0.3])])
    assert same is False


def test_compare_predictions_flags_a_length_mismatch_and_an_empty_pair():
    assert R.compare_predictions([np.zeros(3)], [np.zeros(3), np.zeros(3)]) == (float("inf"), False)
    assert R.compare_predictions([], []) == (0.0, True)
    d, same = R.compare_predictions([np.array([1.0, 2.0])], [np.array([1.0, 2.0 + 1e-15])])
    assert same is False and 0 < d < 1e-14


def test_INFO_an_interrupted_step_has_no_row_in_the_steps_table(real, tmp_path, monkeypatch):
    """INFO. The report written on Ctrl-C lists the steps that finished; the interrupted step (the long fit, whose RAM peak is the number LEAD
    is watching) has no row, because its StepResult is only built after `rfl.main` returns."""
    class Interrupt(D.Recorder):
        def __call__(self, argv, **kw):
            if "calibrate" in argv:
                raise KeyboardInterrupt
            return super().__call__(argv, **kw)
    monkeypatch.setattr(R.rfl, "main", Interrupt())
    with pytest.raises(KeyboardInterrupt):
        R.main(["--out-base", str(tmp_path / "base")], provider_factory=D.StubProvider, now=NOW, m4_rows=lambda T, h: None, probe_factory=lambda y: (np.zeros((2, 1)), "x"))
    text = next((tmp_path / "base").rglob("rehearsal_report.md")).read_text(encoding="utf-8")
    assert "INTERRUPTED at step 2 (calibrate: KeyboardInterrupt)" in text
    steps_table = text.split("## Steps")[1].split("###")[0]
    assert "| fit-models |" in steps_table and "| calibrate |" not in steps_table
