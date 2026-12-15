"""R24-6 TESTER: edge cases for fit-models taking the first year-Y session from the verified holiday list. Reuses DEV's synthetic world fixture
(no real data, no real fit, tmp_path only)."""
from __future__ import annotations

import importlib
import json
from pathlib import Path

import pandas as pd
import pytest

from scripts import run_forward_log as rfl
from scripts import run_m3
from vanta import forward_log as fl

D = importlib.import_module("tests.test_R24-6_fit_from_holiday_list")
world = D.world                                    # DEV's fixture, re-exported so pytest finds it here
YEAR = D.YEAR


def _all_jan_weekdays():
    return [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2027-01-01", "2027-01-31")]


def test_a_list_that_leaves_no_session_in_january_refuses_and_names_the_list(world):
    D.write_list(world.tmp, holidays=_all_jan_weekdays())
    with pytest.raises(fl.Refused) as ei:
        rfl.boundaries_from_holiday_list(run_m3.capped_sessions(), YEAR)
    assert "nse_holidays_2027" in str(ei.value)


def test_the_cli_exits_refused_and_writes_nothing_for_an_all_holiday_january(world, capfd):
    D.write_list(world.tmp, holidays=_all_jan_weekdays())
    root = world.tmp / "r"
    assert D.fit(world, root) == rfl.EXIT_REFUSED
    assert "nse_holidays_2027" in capfd.readouterr().err
    assert not (root / "models").exists() or not any((root / "models").iterdir())


def test_the_fitted_store_verifies_and_the_manifest_carries_the_list_hash(world):
    root = world.tmp / "r"
    assert D.fit(world, root) == 0
    m = D.manifest(root)
    assert m["year_boundary_source"] == "holiday_list"
    assert m["year_boundary_list_sha256"] == fl.sha256_file(world.tmp / "docs" / "nse_holidays_2027.json")
    store = fl.ModelStore(root / "models", cols=m["cols"], loader=lambda p: None) if "loader" in fl.ModelStore.__init__.__code__.co_varnames \
        else fl.ModelStore(root / "models", cols=m["cols"])
    assert store.verify(YEAR) == []


def test_two_fits_from_the_same_list_give_the_same_manifest_hash(world):
    assert D.fit(world, world.tmp / "a") == 0 and D.fit(world, world.tmp / "b") == 0
    assert D.manifest(world.tmp / "a") == D.manifest(world.tmp / "b")


def test_a_different_list_changes_the_recorded_hash_and_the_boundary(world):
    assert D.fit(world, world.tmp / "a") == 0
    D.write_list(world.tmp, holidays=[])                           # 1 Jan is now a session
    assert D.fit(world, world.tmp / "b") == 0
    ma, mb = D.manifest(world.tmp / "a"), D.manifest(world.tmp / "b")
    assert ma["year_boundary_list_sha256"] != mb["year_boundary_list_sha256"]


def test_files_ending_in_mid_december_need_the_previous_years_list_and_name_it(world):
    world.set_files("2026-12-18")                                   # the extension must also cover 21-31 Dec 2026
    with pytest.raises(fl.Refused) as ei:
        rfl.boundaries_from_holiday_list(run_m3.capped_sessions(), YEAR)
    assert "2026" in str(ei.value)


def test_a_mid_december_end_with_both_lists_gives_the_same_models_as_files_reaching_the_year(world):
    D.write_list(world.tmp, year=2026, holidays=[])                # a 2026 list with no holiday: the weekday calendar the fixture uses
    world.set_files(D.FILES_REACH)
    assert D.fit(world, world.tmp / "files") == 0
    world.set_files("2026-12-18")
    assert D.fit(world, world.tmp / "list") == 0
    assert D.model_bytes(world.tmp / "files") == D.model_bytes(world.tmp / "list") and len(D.model_bytes(world.tmp / "list")) == 50
    assert D.manifest(world.tmp / "list")["year_boundary_source"] == "holiday_list"


def test_the_earlier_boundaries_come_from_the_files_not_the_list(world):
    starts, _, cal = rfl.boundaries_from_holiday_list(run_m3.capped_sessions(), YEAR)
    sessions = run_m3.capped_sessions()
    assert starts[0] == sessions[sessions.searchsorted(pd.Timestamp("2022-01-01"))]
    assert starts[1] == sessions[sessions.searchsorted(pd.Timestamp("2026-01-01"))]
    assert set(sessions) <= set(cal) and (cal > sessions[-1]).any()


def test_the_boundary_is_strictly_after_every_bhavcopy_session(world):
    starts, _, _ = rfl.boundaries_from_holiday_list(run_m3.capped_sessions(), YEAR)
    assert starts[2] > run_m3.capped_sessions()[-1]


def test_unsorted_or_duplicated_sessions_give_the_same_boundaries(world):
    sessions = run_m3.capped_sessions()
    messy = pd.DatetimeIndex(list(sessions[::-1]) + list(sessions[-5:]))
    a = rfl.boundaries_from_holiday_list(sessions, YEAR)
    b = rfl.boundaries_from_holiday_list(messy, YEAR)
    assert list(a[0]) == list(b[0])


def test_the_assertion_refuses_a_nat_free_panel_that_ends_exactly_on_the_boundary_and_accepts_the_day_before():
    b = pd.Timestamp("2027-01-04")
    with pytest.raises(fl.Refused):
        rfl.assert_before_boundary(pd.DataFrame({"decision_date": [b]}), b)
    rfl.assert_before_boundary(pd.DataFrame({"decision_date": [b - pd.Timedelta(days=1)]}), b)


def test_the_provenance_is_not_added_to_a_manifest_when_a_trainer_has_none(world, tmp_path):
    """An injected trainer without .provenance keeps the manifest exactly as before (no new keys)."""
    seen = {}
    store = fl.ModelStore(tmp_path / "m", cols=["f1"])
    import pandas as _pd
    panel = _pd.DataFrame({"decision_date": _pd.to_datetime(["2026-01-05"]), "symbol": ["A"], "f1": [1.0]})
    store.fit(2027, lambda h, r, s, dest: Path(dest).write_text("x"), panel, provenance=None)
    man = json.loads((tmp_path / "m" / "2027" / "manifest.json").read_text(encoding="utf-8"))
    assert "year_boundary_source" not in man and "year_boundary_list_sha256" not in man
