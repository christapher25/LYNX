"""Forward amendment 8 (owner, 2026-12-25): a decision or calibration week whose session before has NO NSDL figure, proven and listed in a
committed file, goes ahead with the three FII inputs missing, exactly as in M4's history. Nothing is filled; every other empty input refuses.
Synthetic data only. FAILS NOW: failed on af41919 (before the fix). GUARD: holds before and after; it stops the fix from being too wide."""
import importlib.util
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from pitstore.store import BLOCK_SPECS
from scripts import m4_inputs, refresh_record
from scripts import run_forward_log as rfl
from vanta import forward_log as fl

ROOT = Path(__file__).resolve().parents[1]


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tests" / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


A = _load("r24_core_for_fii", "test_R24-1_forward_log.py")
M = _load("r22_inputs_for_fii", "test_R22-1_m4_inputs.py")
FII = tuple(BLOCK_SPECS["flows_fii"].value_columns)
GAP, OTHER = "2024-03-18", "2024-03-11"            # GAP: the FII row of this decision date is empty, as after a day without an NSDL figure


def gap_frames(columns=FII):
    """M's synthetic blocks, with the FII row dated GAP empty exactly as features/blocks/flows.py writes it: values NaN, source_date NaT, flag True."""
    frames = M._frames()
    f = frames["flows_fii"]
    row = f["date"] == pd.Timestamp(GAP)
    assert row.sum() == 1
    f.loc[row, list(columns)] = np.nan
    f.loc[row, "source_date"] = pd.NaT          # no stamp: the row counts as known on its own date
    f.loc[row, "is_missing_fii_flows"] = True
    return frames


def build(frames, dates, **kw):
    return m4_inputs.build_m4_inputs(M._cands(dates), M.SESSIONS, loader=M._loader_for(frames), indicators=M._indicators, **kw)[0]


def on(panel, d):
    p = panel[pd.to_datetime(panel["decision_date"]) == pd.Timestamp(d)]
    return p.sort_values("symbol").reset_index(drop=True)


# ------------------------------------------------------------------------------------------------ the fault
def test_0_m4_kept_the_gap_date_but_the_same_date_alone_is_refused():
    """The fault: M4's own call (many dates in one panel) keeps the date with empty FII values; the forward log's call (one date) refuses it.
    Passes on af41919, and after the fix too: without the allowance one date alone is still refused."""
    panel = build(gap_frames(), (OTHER, GAP))
    assert on(panel, GAP)[list(FII)].isna().all().all() and on(panel, OTHER)[list(FII)].notna().all().all()
    with pytest.raises(ValueError, match="fpi_equity_net_cr"):
        build(gap_frames(), (GAP,))


# ------------------------------------------------------------------------------------------------ the builder
def test_1_one_gap_date_gives_exactly_what_m4_got():                                                                     # FAILS NOW
    alone = on(build(gap_frames(), (GAP,), may_be_empty=FII), GAP)
    pd.testing.assert_frame_equal(alone, on(build(gap_frames(), (OTHER, GAP)), GAP))
    assert alone[list(FII)].isna().all().all()                     # missing stays missing: not 0, not the day before's value


def test_2_the_allowance_changes_nothing_on_a_date_with_figures():                                                       # FAILS NOW
    pd.testing.assert_frame_equal(build(M._frames(), (GAP,), may_be_empty=FII), build(M._frames(), (GAP,)))


def test_3_only_some_of_the_three_empty_is_still_refused():                                                              # FAILS NOW, then GUARD
    with pytest.raises(ValueError, match=FII[0]):
        build(gap_frames(columns=FII[:1]), (GAP,), may_be_empty=FII)


def test_4_a_flows_file_that_stops_too_early_is_still_refused():                                                         # FAILS NOW, then GUARD
    """Empty because the file is old (no row within MAX_AGE_SESSIONS) is a broken refresh, not a day without a figure."""
    frames = M._frames()
    f = frames["flows_fii"]
    frames["flows_fii"] = f[f["date"] < pd.Timestamp("2024-03-04")].reset_index(drop=True)
    with pytest.raises(ValueError, match="fpi_equity_net_cr"):
        build(frames, ("2024-03-25",), may_be_empty=FII)


def test_4b_an_empty_row_of_an_earlier_session_is_still_refused():                                                       # FAILS NOW, then GUARD
    """The file ends on GAP and the decision is one session later: the empty row used is not the decision date's own row."""
    frames = gap_frames()
    f = frames["flows_fii"]
    frames["flows_fii"] = f[f["date"] <= pd.Timestamp(GAP)].reset_index(drop=True)
    with pytest.raises(ValueError, match="fpi_equity_net_cr"):
        build(frames, ("2024-03-19",), may_be_empty=FII)


def test_5_any_other_empty_input_is_still_refused():                                                                     # FAILS NOW, then GUARD
    frames = gap_frames()
    frames["circuits"]["price_band_pct"] = np.nan
    with pytest.raises(ValueError, match="price_band_pct"):
        build(frames, (GAP,), may_be_empty=FII)


# ------------------------------------------------------------------------------------------------ calibrate and decide
class GapProvider(A.FakeProvider):
    """`f2` stands for the FII inputs and is empty on every date; `allowed` says whether the provider proves the gap."""

    def __init__(self, allowed, **kw):
        super().__init__(**kw)
        self.allowed = allowed

    def features(self, T, h, may_be_empty=()):
        assert tuple(may_be_empty) == self.may_be_empty(T)          # the data side hears of the allowance, and only when there is one
        return super().features(T, h).assign(f2=np.nan)

    def may_be_empty(self, T):
        return ("f2",) if self.allowed else ()


@pytest.fixture
def nan_model(monkeypatch):
    """A stand-in for a tree model that takes a missing value (CatBoost does). Only this fake model treats NaN as no contribution."""
    monkeypatch.setattr(A.LinearModel, "predict", lambda self, X: np.nansum(np.asarray(X, float)[:, :len(self.w)] * self.w, axis=1))


def store_and_cal(tmp_path):
    store = fl.ModelStore(tmp_path / "models", cols=A.COLS, loader=A.load_linear)
    store.fit(2027, lambda h, r, s, d: d.write_text(json.dumps({"w": [(s + 1) * 0.1, 0.05]}), encoding="utf-8"), A.good_panel())
    return store, fl.Calibration(tmp_path / "forward_log" / "calibration", clock=A.Clock("2027-01-03 12:00:00"))


def test_6_calibrate_scores_a_proven_gap_week(tmp_path, nan_model):                                                      # FAILS NOW
    store, cal = store_and_cal(tmp_path)
    weeks = [pd.Timestamp("2026-02-13"), pd.Timestamp("2026-02-20")]
    fl.calibrate(cal, store, GapProvider(True), weeks, model_year=2027)
    s = pd.read_parquet(cal.scores_path)
    assert set(s["decision_date"]) == set(weeks) and s["b1"].notna().all()


def test_7_calibrate_refuses_an_unproven_gap_and_writes_nothing(tmp_path, nan_model):                                    # GUARD
    store, cal = store_and_cal(tmp_path)
    with pytest.raises(fl.Refused, match="f2"):
        fl.calibrate(cal, store, GapProvider(False), [pd.Timestamp("2026-02-20")], model_year=2027)
    assert not cal.scores_path.exists() and not cal.manifest_path.exists()


def test_8_decide_goes_ahead_on_a_proven_gap_and_refuses_an_unproven_one(tmp_path, nan_model):                           # FAILS NOW
    w = A.make_world(tmp_path)
    with pytest.raises(fl.Refused, match="f2"):
        A.run_decide(w, GapProvider(False))
    assert A.after_go_live(w["log"]) == []
    assert A.run_decide(w, GapProvider(True))["kind"] == "decision"


def test_9_the_block_says_that_the_figure_was_missing_and_why(tmp_path, nan_model):                                      # FAILS NOW
    w = A.make_world(tmp_path)
    meta = A.run_decide(w, GapProvider(True))["meta"]
    assert "no figure that day" in meta["nsdl_gap"]
    assert "Weeks without the NSDL figure: 1" in fl.interim(w["log"]) and w["log"].verify_chain() == []


def test_10_an_allowance_that_was_not_needed_leaves_no_note(tmp_path):                                                   # GUARD
    class Full(A.FakeProvider):
        def may_be_empty(self, T):
            return ("f2",)

        def features(self, T, h, may_be_empty=()):
            return super().features(T, h)
    w = A.make_world(tmp_path)
    assert "nsdl_gap" not in A.run_decide(w, Full())["meta"]


# ------------------------------------------------------------------------------------------------ the real provider
SESS = pd.DatetimeIndex(["2026-02-17", "2026-02-18", "2026-02-19", "2026-02-20", "2026-02-23"])
T20 = pd.Timestamp("2026-02-20")


@pytest.fixture
def real(tmp_path, monkeypatch):
    """The real provider with its calendar, NSDL folder and committed list replaced. NSDL has figures for 17, 18 and 20 February."""
    import config
    folder = tmp_path / "nsdl"
    folder.mkdir()

    def figures(*days):
        pd.DataFrame({"DATE": pd.to_datetime(list(days)), "ASSET": "Equity", "ROUTE": "Sub-total", "NET_CR": 1.0}).to_parquet(folder / "2026-02.parquet")
    figures("2026-02-17", "2026-02-18", "2026-02-20")
    monkeypatch.setattr(config, "NSDL_FPI_DIR", folder)
    monkeypatch.setattr(refresh_record, "no_figure_days", lambda: {"2026-02-19"}, raising=False)
    p = rfl.M4Provider(tmp_path / "work")
    monkeypatch.setattr(p, "sessions", lambda upto=None: SESS)
    p.figures = figures
    return p


def test_11_the_provider_allows_exactly_the_three_fii_inputs_after_a_listed_day(real, monkeypatch):                     # FAILS NOW
    assert real.may_be_empty(T20) == FII and len(FII) == 3
    assert real.may_be_empty(SESS[4]) == () and real.may_be_empty(SESS[2]) == ()          # the day before has a figure
    monkeypatch.setattr(refresh_record, "no_figure_days", lambda: set())
    assert real.may_be_empty(T20) == ()                                                    # missing, but not proven


def test_12_a_figure_on_disk_is_never_treated_as_missing_even_if_the_day_is_listed(real):                                # FAILS NOW
    real.figures("2026-02-18", "2026-02-19")
    assert real.may_be_empty(T20) == ()


def test_13_only_a_committed_line_with_a_reason_counts(tmp_path, monkeypatch):                                           # FAILS NOW
    import subprocess
    def git(*a):
        subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True, capture_output=True)
    git("init", "-q")
    (tmp_path / "scripts").mkdir()
    f = tmp_path / refresh_record.NO_FIGURE
    f.write_text("# 2026-01-05 a comment\n2026-02-19 no figure on NSDL's page\n2026-03-19\n", encoding="utf-8")
    monkeypatch.setattr(refresh_record, "ROOT", tmp_path)
    assert refresh_record.no_figure_days() == set()
    git("add", ".")
    git("commit", "-q", "-m", "x")
    f.write_text(f.read_text(encoding="utf-8") + "2026-04-01 not committed\n", encoding="utf-8")
    assert refresh_record.no_figure_days() == {"2026-02-19"}
