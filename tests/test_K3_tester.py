"""K3 TESTER: edge cases on synthetic events and calendars only; no data/, no network. Strict xfail = open defect (remove the mark when fixed)."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from tests.test_kg_features import CAL, at, cover, edge, ev_row, events, feats, kf

C60 = "ev_count_order_win_hl60"
DEFECT = lambda why: pytest.mark.xfail(strict=True, reason=why)


def test_a_shorter_calendar_never_turns_an_uncovered_window_into_a_real_zero():
    # compute_features directly: the shared helper prepends a warm-up calendar, which would hide a clamp
    def run(sessions, since):
        return kf.compute_features(events(), sessions, cover("A", since=since), ["A"], model_version="v1")
    for since in (CAL[100], CAL[0]):
        for sessions in (CAL, CAL[100:]):
            got = at(run(sessions, since), "A", CAL[100])[C60]
            assert np.isnan(got), (since, sessions[0], got)
    short = run(CAL[100:], CAL[0])
    assert np.isnan(at(short, "A", CAL[399])[C60]) and at(short, "A", CAL[400])[C60] == 0.0      # 300 sessions held by the calendar, not before


def test_a_neighbour_listed_twice_counts_once_in_the_spill_mean():
    ev = events(ev_row("B", CAL[3], mag="transformative"), ev_row("C", CAL[3], pol=-1, mag="transformative"))
    ed = pd.DataFrame([edge("A", "B", CAL[0]), edge("B", "A", CAL[0]), edge("A", "C", CAL[0])])
    out = feats(ev, syms=("A",), cov=cover("A", "B", "C"), edges=ed)
    assert at(out, "A", CAL[3]).group_spill_hl5 == 0.0


def test_a_row_without_a_model_version_is_not_mixed_into_a_version():
    with pytest.raises(ValueError):
        kf.compute_features(events(ev_row("A", CAL[3]), ev_row("A", CAL[3], version=None)), CAL, cover("A"), ["A"])


@pytest.mark.parametrize("missing", [None, pd.NaT, np.nan])
def test_a_coverage_row_with_no_start_covers_nothing(missing):
    out = feats(events(ev_row("A", CAL[3])), cov=pd.DataFrame([{"symbol": "A", "covered_from": missing}]))
    assert not out.kg_covered.any() and out[C60].isna().all() and out.days_since_event.isna().all()


def test_a_delisted_symbol_whose_coverage_ended_is_nan_and_stays_nan():
    out = feats(events(ev_row("A", CAL[5])), cov=cover("A", until=CAL[50]))
    after = out[out.date >= pd.Timestamp(CAL[50])]
    assert not after.kg_covered.any() and after[[C60, "ev_signed_mag_hl5", "days_since_event"]].isna().all().all() and after.has_event_history.isna().all()


def test_one_session_and_one_symbol():
    out = feats(events(ev_row("A", CAL[0])), sessions=CAL[:1])
    assert len(out) == 1 and out.iloc[0].days_since_event == 0 and out.iloc[0]["ev_count_order_win_hl5"] == 1.0


def test_an_event_on_the_last_session_shows_only_there():
    out = feats(events(ev_row("A", CAL[50])), sessions=CAL[:51])
    assert out["ev_count_order_win_hl5"].iloc[-1] == 1.0 and (out["ev_count_order_win_hl5"].iloc[:-1] == 0).all()


def test_start_and_end_select_inclusively_and_keep_the_values():
    ev = events(ev_row("A", CAL[3]))
    full = feats(ev)
    sat, fri = pd.Timestamp("2026-04-04"), pd.Timestamp("2026-04-10")          # a Saturday and a session
    cut = feats(ev, start=sat, end=fri)
    want = full[(full.date >= sat) & (full.date <= fri)].reset_index(drop=True)
    assert len(want) == 5
    pd.testing.assert_frame_equal(cut.reset_index(drop=True), want, check_exact=True)


def test_an_edge_with_no_start_is_never_active():
    ed = pd.DataFrame([{**edge("A", "B", CAL[0]), "valid_from": pd.NaT}])
    out = feats(events(ev_row("B", CAL[3])), syms=("A",), cov=cover("A", "B"), edges=ed)
    assert out.group_spill_hl5.isna().all()


def test_a_covered_neighbour_with_no_events_is_a_real_zero_in_the_mean():
    ed = pd.DataFrame([edge("A", "B", CAL[0]), edge("A", "C", CAL[0])])
    out = feats(events(ev_row("B", CAL[3], mag="material")), syms=("A",), cov=cover("A", "B", "C"), edges=ed)
    assert at(out, "A", CAL[3]).group_spill_hl5 == 1.0


def test_an_uncovered_target_gets_no_spill_even_when_the_neighbour_has_events():
    out = feats(events(ev_row("B", CAL[3])), syms=("A",), cov=cover("B"), edges=pd.DataFrame([edge("A", "B", CAL[0])]))
    assert out.group_spill_hl5.isna().all()


def test_an_interrupted_write_leaves_no_target_and_a_rerun_completes(tmp_path, monkeypatch):
    out = feats(events(ev_row("A", CAL[3])), sessions=CAL[:10])
    monkeypatch.setattr(kf.os, "replace", lambda a, b: (_ for _ in ()).throw(OSError("killed")))
    with pytest.raises(OSError):
        kf.write_features(out, tmp_path, "v1", "A")
    assert not (tmp_path / "features" / "v1" / "A.parquet").exists()
    monkeypatch.undo()
    pd.testing.assert_frame_equal(pd.read_parquet(kf.write_features(out, tmp_path, "v1", "A")), out)


def test_a_pair_joined_in_two_separate_periods_counts_only_inside_them_and_once():
    ev = events(ev_row("B", CAL[3], mag="material"), ev_row("C", CAL[3], pol=-1, mag="material"))
    ed = pd.DataFrame([edge("A", "B", CAL[0], CAL[10]), edge("A", "B", CAL[20], CAL[30]), edge("B", "A", CAL[5], CAL[10]), edge("A", "C", CAL[0])])
    out = feats(ev, syms=("A",), cov=cover("A", "B", "C"), edges=ed)
    c = at(out, "A", CAL[15]).group_spill_hl60                                     # only C
    assert c < 0 and at(out, "A", CAL[7]).group_spill_hl60 == 0.0 and at(out, "A", CAL[25]).group_spill_hl60 == 0.0


def test_overlapping_coverage_rows_merge_but_a_later_gap_still_breaks_the_window():
    cov = pd.concat([cover("A", until=CAL[60]), cover("A", since=CAL[40], until=CAL[100]), cover("A", since=CAL[101])], ignore_index=True)
    out = feats(events(), cov=cov)
    assert at(out, "A", CAL[99])[C60] == 0.0 and not at(out, "A", CAL[100]).kg_covered
    assert at(out, "A", CAL[101]).kg_covered and np.isnan(at(out, "A", CAL[101])[C60]) and at(out, "A", CAL[401])[C60] == 0.0
