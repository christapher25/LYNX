"""R24-6: fit-models --year Y may run before the first Y session is in the bhavcopy files: that one session comes from the committed, verified
year-Y holiday list (fl.extend_calendar, as `decide` does) and is used only as the year boundary. Synthetic data, a deterministic fake trainer, no
real fit."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd
import pytest

import config
from scripts import run_forward_log as rfl
from scripts import run_m3, run_m4
from vanta import baselines as bl
from vanta import forward_log as fl
from vanta import walkforward as wf

YEAR = 2027
HOL_2027 = ["2027-01-01"]                                  # a Friday: the first 2027 session is then Mon 4 Jan
FILES_REACH = pd.Timestamp("2027-01-29")                    # "the bhavcopy files reach year Y" variant


def write_list(tmp_path, year=YEAR, holidays=HOL_2027, source="NSE circular (synthetic)", name=None):
    folder = tmp_path / "docs"
    folder.mkdir(exist_ok=True)
    path = folder / (name or f"nse_holidays_{year}.json")
    path.write_text(json.dumps({"year": year, "source": source, "holidays": holidays, "special_sessions": []}), encoding="utf-8")
    return path


def true_calendar(holidays=HOL_2027):
    days = pd.bdate_range("2021-01-01", FILES_REACH)
    return pd.DatetimeIndex([d for d in days if d.strftime("%Y-%m-%d") not in holidays])


@pytest.fixture
def world(tmp_path, monkeypatch):
    """Patches M4's table builders with synthetic ones; `set_files(last)` decides where the bhavcopy sessions end."""
    cal = true_calendar()
    state = {}

    def set_files(last):
        state["sessions"] = cal[cal <= pd.Timestamp(last)]
    set_files("2026-12-31")
    monkeypatch.setattr(run_m3, "capped_sessions", lambda end=None: state["sessions"])
    monkeypatch.setattr(run_m4, "_sessions", lambda: state["sessions"])
    monkeypatch.setattr(run_m4, "_candidates", lambda sessions, mechanics=False: _cands(sessions))
    monkeypatch.setattr(run_m4, "_labels", lambda cands, h, sessions: cands.assign(
        label_end_date=pd.to_datetime(cands["decision_date"]) + pd.Timedelta(days=int(h * 1.4)), y_net=0.01))
    monkeypatch.setattr(run_m4, "_features", lambda df, sessions, mechanics=False: (
        df[["decision_date", "symbol"]].assign(f1=pd.to_datetime(df["decision_date"]).map(pd.Timestamp.toordinal)), ["f1"]))
    monkeypatch.setattr(run_m3, "_apply_impact", lambda df, mode: df)
    monkeypatch.setattr(bl, "b1_model_factory", lambda **kw: None)

    def fake_make_fit_fn(panel, cols, factory, seeds, target):
        def fit(rows, fold):
            digest = hashlib.sha256(pd.util.hash_pandas_object(rows[["decision_date", "symbol"]], index=False).values.tobytes()
                                    + f"{fold.train_start}{fold.val_start}{fold.test_start}{fold.embargo}{seeds}".encode()).hexdigest()
            out = type("Fitted", (), {})()
            out.models = [type("Model", (), {"save_model": staticmethod(lambda dest, d=digest: Path(dest).write_text(d))})()]
            return out
        return fit
    monkeypatch.setattr(bl, "make_fit_fn", fake_make_fit_fn)
    # DECIDE-GATE: synthetic folders have no refresh record; the gate has its own tests (tests/test_DECIDE_GATE.py)
    monkeypatch.setattr(rfl.M4Provider, "require_refresh", lambda self, *a, **k: [])
    monkeypatch.setattr(config, "nse_holidays_path", lambda year: tmp_path / "docs" / f"nse_holidays_{int(year)}.json")
    write_list(tmp_path)
    return type("W", (), {"set_files": staticmethod(set_files), "tmp": tmp_path, "monkeypatch": monkeypatch})


def _cands(sessions):
    dates = list(sessions[::5])
    return pd.DataFrame({"symbol": ["AAA"] * len(dates) + ["BBB"] * len(dates), "decision_date": dates + dates})


def fit(world, root):
    return rfl.main(["--root", str(root), "fit-models", "--year", str(YEAR)], guard=None)


def manifest(root):
    return json.loads((Path(root) / "models" / str(YEAR) / "manifest.json").read_text(encoding="utf-8"))


def model_bytes(root):
    folder = Path(root) / "models" / str(YEAR)
    return {p.name: p.read_text() for p in sorted(folder.glob("*.model"))}


# ------------------------------------------------------------------------------------------------------------------ (a) equivalence
def test_a_fit_from_the_list_equals_a_fit_with_files_reaching_the_year(world):
    world.set_files(FILES_REACH)
    assert fit(world, world.tmp / "files") == 0
    world.set_files("2026-12-31")
    assert fit(world, world.tmp / "list") == 0
    a, b = model_bytes(world.tmp / "files"), model_bytes(world.tmp / "list")
    assert len(a) == 50 and a == b                                           # identical models, so identical predictions
    ma, mb = manifest(world.tmp / "files"), manifest(world.tmp / "list")
    assert ma.pop("year_boundary_source") == "bhavcopy" and mb.pop("year_boundary_source") == "holiday_list"
    assert ma.pop("year_boundary_list_sha256") is None
    assert mb.pop("year_boundary_list_sha256") == fl.sha256_file(world.tmp / "docs" / "nse_holidays_2027.json")
    assert ma == mb                                                          # nothing else differs


def test_the_training_panel_and_folds_are_identical_in_both_ways(world):
    world.set_files(FILES_REACH)
    _, panel_files, cols_files = rfl.m4_training(YEAR)
    world.set_files("2026-12-31")
    trainer, panel_list, cols_list = rfl.m4_training(YEAR)
    pd.testing.assert_frame_equal(panel_files.reset_index(drop=True), panel_list.reset_index(drop=True))
    assert cols_files == cols_list and trainer.provenance["year_boundary_source"] == "holiday_list"


def test_the_bhavcopy_path_is_unchanged_and_never_reads_a_list(world):
    world.set_files(FILES_REACH)
    (world.tmp / "docs" / "nse_holidays_2027.json").unlink()                 # no list at all: the files path must not need one
    assert fit(world, world.tmp / "files") == 0
    assert manifest(world.tmp / "files")["year_boundary_source"] == "bhavcopy"


# ------------------------------------------------------------------------------------------------------------------ (b) refusals
@pytest.mark.parametrize("how", ["missing", "template", "malformed", "wrong_year", "no_source"])
def test_a_missing_template_or_malformed_list_refuses_and_writes_nothing(world, how, capfd):
    path = world.tmp / "docs" / "nse_holidays_2027.json"
    if how == "missing":
        path.unlink()
    elif how == "template":
        path.write_text(json.dumps({"year": 2027, "source": "TO FILL", "holidays": [], "special_sessions": []}), encoding="utf-8")
    elif how == "malformed":
        path.write_text("{not json", encoding="utf-8")
    elif how == "wrong_year":
        path.write_text(json.dumps({"year": 2026, "source": "x", "holidays": [], "special_sessions": []}), encoding="utf-8")
    else:
        path.write_text(json.dumps({"year": 2027, "source": "", "holidays": [], "special_sessions": []}), encoding="utf-8")
    root = world.tmp / "list"
    assert fit(world, root) == rfl.EXIT_REFUSED
    assert "nse_holidays_2027" in capfd.readouterr().err                      # the message names the list
    assert not (root / "models").exists() or not any((root / "models").iterdir())


# ------------------------------------------------------------------------------------------------------------------ (c) New Year on a holiday
def test_a_list_that_makes_1_jan_a_holiday_gives_4_jan_and_the_boundary_follows(world):
    starts, prov, cal = rfl.boundaries_from_holiday_list(world.set_files("2026-12-31") or run_m3.capped_sessions(), YEAR)
    assert starts[2] == pd.Timestamp("2027-01-04") and prov["year_boundary_source"] == "holiday_list"
    assert pd.Timestamp("2027-01-01") not in cal and cal[-1] == pd.Timestamp("2027-01-29")


def test_a_list_with_no_holiday_on_1_jan_gives_1_jan_when_it_is_a_weekday(world):
    write_list(world.tmp, holidays=[])
    starts, _, _ = rfl.boundaries_from_holiday_list(run_m3.capped_sessions(), YEAR)
    assert starts[2] == pd.Timestamp("2027-01-01")                           # a Friday


def test_a_special_session_on_a_weekend_can_be_the_first_session(world):
    path = world.tmp / "docs" / "nse_holidays_2027.json"
    path.write_text(json.dumps({"year": 2027, "source": "x", "holidays": ["2027-01-01"], "special_sessions": ["2027-01-02"]}), encoding="utf-8")
    starts, _, _ = rfl.boundaries_from_holiday_list(run_m3.capped_sessions(), YEAR)
    assert starts[2] == pd.Timestamp("2027-01-02")                           # Saturday special session, from the list


# ------------------------------------------------------------------------------------------------------------------ (d) no date at or after the boundary
def test_the_training_panel_holds_no_date_at_or_after_the_boundary(world):
    trainer, panel, _ = rfl.m4_training(YEAR)
    starts, _, _ = rfl.boundaries_from_holiday_list(run_m3.capped_sessions(), YEAR)
    assert pd.to_datetime(panel["decision_date"]).max() < starts[2]
    assert pd.to_datetime(panel["decision_date"]).max() < pd.Timestamp(f"{YEAR - 1}-01-01")   # in fact it stops before the validation year


def test_the_assertion_refuses_a_panel_that_reaches_the_boundary():
    panel = pd.DataFrame({"decision_date": pd.to_datetime(["2026-12-28", "2027-01-04"])})
    with pytest.raises(fl.Refused):
        rfl.assert_before_boundary(panel, pd.Timestamp("2027-01-04"))
    rfl.assert_before_boundary(panel.iloc[:1], pd.Timestamp("2027-01-04"))


def test_the_boundary_year_start_only_enters_as_test_start(world):
    seen = {}
    real = wf.fold_training_rows

    def spy(labels, fold, sessions):
        seen["fold"], seen["sessions"] = fold, sessions
        return real(labels, fold, sessions)
    world.monkeypatch.setattr(wf, "fold_training_rows", spy)
    rfl.m4_training(YEAR)
    assert seen["fold"].test_start == pd.Timestamp("2027-01-04") and seen["fold"].test_start in seen["sessions"]


# ------------------------------------------------------------------------------------------------------------------ the earlier years need the files
def test_files_that_end_before_the_previous_year_are_refused(world):
    world.set_files("2025-06-30")
    with pytest.raises(fl.Refused):
        rfl.boundaries_from_holiday_list(run_m3.capped_sessions(), YEAR)
