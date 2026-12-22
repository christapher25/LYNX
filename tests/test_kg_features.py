"""K3: event features on synthetic events and calendars. No real events table, no data/, no model."""
from __future__ import annotations

import csv
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import config
from data import publication
from kg import edges as ke, features as kf

IST = timezone(timedelta(hours=5, minutes=30))
SESSIONS = [d.date() for d in pd.bdate_range("2026-01-01", "2028-12-31")]
HOLIDAY = SESSIONS[40]                                  # removed from the calendar below
CAL = [s for s in SESSIONS if s != HOLIDAY]
WARM = [d.date() for d in pd.bdate_range(end="2025-12-31", periods=kf.WINDOW_MULT * max(kf.HALF_LIVES))]     # the warm-up calendar a caller passes


def ev_row(symbol, session, etype="order_win", pol=1, mag="material", version="v1", **kw):
    r = {"symbol": symbol, "event_type": etype, "polarity": pol, "magnitude": mag, "usable_from": session, "model_version": version}
    r.update(kw)
    return r


def events(*rows):
    return pd.DataFrame(list(rows), columns=None if rows else kf.EVENT_REQUIRED)


def cover(*symbols, since=WARM[0], until=None):
    return pd.DataFrame([{"symbol": s, "covered_from": since, **({"covered_to": until} if until else {})} for s in symbols])


def bars(sessions, symbols):
    return {d: set(symbols) for d in sessions}


def feats(ev, syms=("A",), cov=None, edges=None, sessions=CAL, **kw):
    sessions = WARM + list(sessions) if list(sessions) == sorted(sessions) else list(sessions)
    kw.setdefault("start", CAL[0])
    if edges is not None and not edges.empty:                                    # K3b: every neighbour has a bar every day unless a test says otherwise
        kw.setdefault("traded", bars(sessions, set(edges.src) | set(edges.dst)))
    return kf.compute_features(ev, sessions, cover(*syms) if cov is None else cov, list(syms), edges, model_version=kw.pop("model_version", "v1"), **kw)


def at(df, symbol, session):
    return df[(df.symbol == symbol) & (df.date == pd.Timestamp(session))].iloc[0]


# ------------------------------------------------------------------------------------------------------------- decay
@pytest.mark.parametrize("h", kf.HALF_LIVES)
def test_decayed_count_matches_the_closed_form(h):
    at_idx = [5, 9, 9, 30]
    ev = events(*[ev_row("A", CAL[i]) for i in at_idx])
    out = feats(ev)
    for t in (0, 5, 6, 9, 12, 30, 31, 80, 150):
        want = sum(0.5 ** ((t - i) / h) for i in at_idx if i <= t)
        assert at(out, "A", CAL[t])[f"ev_count_order_win_hl{h}"] == pytest.approx(want, abs=1e-12), (h, t)


def test_one_half_life_after_the_event_the_weight_is_one_half():
    out = feats(events(ev_row("A", CAL[3])))
    for h in kf.HALF_LIVES:
        assert at(out, "A", CAL[3])[f"ev_count_order_win_hl{h}"] == 1.0
        assert at(out, "A", CAL[3 + h])[f"ev_count_order_win_hl{h}"] == pytest.approx(0.5)


def test_signed_magnitude_is_polarity_times_weight():
    ev = events(ev_row("A", CAL[2], pol=1, mag="material"), ev_row("A", CAL[2], pol=-1, mag="transformative"), ev_row("A", CAL[4], pol=-1, mag="minor"),
                ev_row("A", CAL[4], pol=0, mag="transformative", etype="other"))
    out = feats(ev)
    assert at(out, "A", CAL[2])["ev_signed_mag_hl5"] == (1 * 2) + (-1 * 3)
    assert at(out, "A", CAL[4])["ev_signed_mag_hl5"] == pytest.approx((2 - 3) * 0.5 ** (2 / 5) + (-1))
    assert at(out, "A", CAL[4])["ev_count_other_hl5"] == 1.0                          # a neutral event still counts


def test_each_event_type_has_its_own_count_and_the_columns_are_all_present():
    out = feats(events(ev_row("A", CAL[1], etype="mna"), ev_row("A", CAL[1], etype="litigation")))
    r = at(out, "A", CAL[1])
    assert r["ev_count_mna_hl20"] == 1.0 and r["ev_count_litigation_hl20"] == 1.0 and r["ev_count_order_win_hl20"] == 0.0
    assert list(out.columns) == ["symbol", "date"] + kf.feature_columns() and len(kf.feature_columns()) == 4 + 3 + 54 + 6


def test_days_since_event_and_material_count_sessions():
    ev = events(ev_row("A", CAL[10], mag="minor"), ev_row("A", CAL[20], mag="material"), ev_row("A", CAL[25], mag="minor"))
    out = feats(ev)
    r = at(out, "A", CAL[9])
    assert np.isnan(r.days_since_event) and np.isnan(r.days_since_material) and r.has_event_history is False or r.has_event_history == False   # noqa: E712
    r = at(out, "A", CAL[12])
    assert r.days_since_event == 2 and np.isnan(r.days_since_material) and r.has_event_history == True       # noqa: E712
    r = at(out, "A", CAL[27])
    assert r.days_since_event == 2 and r.days_since_material == 7
    assert at(out, "A", CAL[25]).days_since_event == 0


# ------------------------------------------------------------------------------------------------------------- 6.7 coverage
def test_no_coverage_gives_nan_everywhere_and_an_unknown_history_flag():
    out = feats(events(ev_row("A", CAL[5])), cov=cover())
    num = [c for c in kf.feature_columns() if c not in ("kg_covered", "has_event_history")]
    assert out[num].isna().all().all() and not out.kg_covered.any() and out.has_event_history.isna().all()


def test_coverage_and_no_events_gives_real_zeros_and_nan_days_since():
    out = feats(events(ev_row("B", CAL[5])), syms=("A", "B"))
    a = at(out, "A", CAL[100])
    assert a.kg_covered and a.has_event_history == False and np.isnan(a.days_since_event) and np.isnan(a.days_since_material)    # noqa: E712
    assert a["ev_count_order_win_hl60"] == 0.0 and a["ev_signed_mag_hl5"] == 0.0


def test_a_decayed_value_is_real_only_when_covered_for_the_whole_window():
    out = feats(events(ev_row("A", CAL[60])), cov=cover("A", since=CAL[50]))
    for h in kf.HALF_LIVES:
        w = kf.WINDOW_MULT * h
        first_ok = 50 + w
        col = f"ev_count_order_win_hl{h}"
        assert np.isnan(at(out, "A", CAL[first_ok - 1])[col]) and not np.isnan(at(out, "A", CAL[first_ok])[col])
    assert not np.isnan(at(out, "A", CAL[60]).days_since_event)                            # days since only needs coverage on the day itself
    assert np.isnan(at(out, "A", CAL[49]).days_since_event)


@pytest.mark.parametrize("h", kf.HALF_LIVES)
def test_a_window_that_runs_before_the_calendar_is_nan_however_early_coverage_starts(h):
    w = kf.WINDOW_MULT * h
    out = kf.compute_features(events(), CAL, cover("A", since=SESSIONS[0] - timedelta(days=900)), ["A"], model_version="v1")
    col = f"ev_count_order_win_hl{h}"
    assert np.isnan(at(out, "A", CAL[w - 1])[col]) and at(out, "A", CAL[w])[col] == 0.0
    assert at(out, "A", CAL[0]).kg_covered and np.isnan(at(out, "A", CAL[0])[f"ev_signed_mag_hl{h}"])


def test_two_adjacent_coverage_rows_of_one_symbol_are_one_stretch():
    cov = pd.concat([cover("A", since=WARM[0], until=CAL[100]), cover("A", since=CAL[100])], ignore_index=True)
    out = feats(events(ev_row("A", CAL[5])), cov=cov)
    pd.testing.assert_frame_equal(out, feats(events(ev_row("A", CAL[5]))), check_exact=True)
    gap = pd.concat([cover("A", since=WARM[0], until=CAL[99]), cover("A", since=CAL[100])], ignore_index=True)     # one session uncovered
    assert np.isnan(at(feats(events(), cov=gap), "A", CAL[101])["ev_count_order_win_hl5"])


def test_an_empty_session_list_is_refused_clearly():
    with pytest.raises(ValueError, match="no sessions"):
        kf.compute_features(events(ev_row("A", CAL[3])), [], cover("A"), ["A"], model_version="v1")


@pytest.mark.parametrize("named", ["v1", None])
@pytest.mark.parametrize("blank", [None, np.nan, ""])
def test_an_event_without_a_model_version_is_refused(named, blank):
    with pytest.raises(ValueError, match="model_version"):
        kf.compute_features(events(ev_row("A", CAL[3]), ev_row("A", CAL[4], version=blank)), CAL, cover("A"), ["A"], model_version=named)


def test_each_neighbour_counts_once_a_day_however_many_edge_rows_join_the_pair():
    ev = events(ev_row("B", CAL[10], pol=1, mag="transformative"), ev_row("C", CAL[10], pol=-1, mag="minor"))
    ed = pd.DataFrame([edge("A", "B", CAL[0]), edge("B", "A", CAL[0]), edge("A", "B", CAL[5], CAL[50]), edge("A", "C", CAL[0])])
    out = feats(ev, syms=("A",), cov=cover("A", "B", "C"), edges=ed)
    assert at(out, "A", CAL[10]).group_spill_hl5 == pytest.approx((3 + -1) / 2)


def test_covered_to_is_exclusive_and_ends_every_feature():
    out = feats(events(ev_row("A", CAL[5])), cov=cover("A", until=CAL[100]))
    assert at(out, "A", CAL[99]).kg_covered and not np.isnan(at(out, "A", CAL[99]).days_since_event)
    r = at(out, "A", CAL[100])
    assert not r.kg_covered and np.isnan(r.days_since_event) and np.isnan(r["ev_count_order_win_hl5"])


# ------------------------------------------------------------------------------------------------------------- 6.1 usable_from boundary
def usable(published, sessions=CAL):
    return publication.usable_from(published, sessions)


@pytest.mark.parametrize("published, expect_idx_of", [
    (datetime(2026, 3, 2, 18, 59, tzinfo=IST), "2026-03-02"),       # before the 19:00 cutoff: that evening's run
    (datetime(2026, 3, 2, 19, 0, tzinfo=IST), "2026-03-02"),
    (datetime(2026, 3, 2, 19, 1, tzinfo=IST), "2026-03-03"),        # after: the next session
    (datetime(2026, 3, 6, 19, 1, tzinfo=IST), "2026-03-09"),        # Friday evening: Monday
    (datetime(2026, 3, 7, 11, 0, tzinfo=IST), "2026-03-09"),        # Saturday: Monday
])
def test_the_feature_appears_on_the_session_whose_19h_run_may_use_the_event(published, expect_idx_of):
    uf = usable(published)
    assert uf == pd.Timestamp(expect_idx_of).date()
    out = feats(events(ev_row("A", uf)))
    day = CAL.index(uf)
    assert at(out, "A", CAL[day - 1])["ev_count_order_win_hl5"] == 0.0                       # the session before: not visible
    assert at(out, "A", uf)["ev_count_order_win_hl5"] == 1.0                                 # the usable session itself: visible, age 0


def test_an_event_published_on_a_holiday_is_usable_from_the_next_session():
    pub = datetime.combine(HOLIDAY, datetime.min.time(), tzinfo=IST).replace(hour=11)
    uf = usable(pub)
    assert HOLIDAY not in CAL and uf == CAL[40] and uf > HOLIDAY
    out = feats(events(ev_row("A", uf)))
    assert at(out, "A", CAL[39])["ev_count_order_win_hl5"] == 0.0 and at(out, "A", uf)["ev_count_order_win_hl5"] == 1.0


def test_usable_from_is_taken_as_given_not_recomputed_and_must_be_a_session():
    with pytest.raises(ValueError, match="not a session"):
        feats(events(ev_row("A", HOLIDAY)))
    out = feats(events(ev_row("A", CAL[-1] + timedelta(days=30)), ev_row("A", None)))     # beyond the calendar or never usable: ignored
    assert at(out, "A", CAL[-1])["ev_count_order_win_hl5"] == 0.0


# ------------------------------------------------------------------------------------------------------------- 6.3 truncation, 6.9 versions
def test_features_at_t_are_bit_identical_whether_the_inputs_end_at_t_or_run_on():
    rows = [ev_row("A", CAL[i], etype=kf.EVENT_TYPES[i % 18], pol=(i % 3) - 1, mag=list(kf.MAG_WEIGHT)[i % 3]) for i in range(3, 150, 7)]
    ev = events(*rows)
    full = feats(ev)
    for t in (20, 55, 99, 140):
        cut_ev = events(*[r for r in rows if CAL.index(r["usable_from"]) <= t])
        for cal in (CAL[:t + 1], CAL, CAL[:t + 40]):
            sub = feats(cut_ev, sessions=cal)
            a = sub[sub.date <= pd.Timestamp(CAL[t])].reset_index(drop=True)
            b = full[full.date <= pd.Timestamp(CAL[t])].reset_index(drop=True)
            pd.testing.assert_frame_equal(a, b, check_exact=True)
        future = events(*(rows + [ev_row("A", CAL[t + 1], etype="mna"), ev_row("A", CAL[t + 5], etype="mna")]))
        withf = feats(future)
        pd.testing.assert_frame_equal(withf[withf.date <= pd.Timestamp(CAL[t])].reset_index(drop=True),
                                      full[full.date <= pd.Timestamp(CAL[t])].reset_index(drop=True), check_exact=True)


def test_a_new_model_version_leaves_the_older_versions_features_byte_identical():
    v1 = [ev_row("A", CAL[5]), ev_row("A", CAL[30], pol=-1)]
    only = feats(events(*v1))
    both = feats(events(*v1, ev_row("A", CAL[6], version="v2"), ev_row("A", CAL[7], version="v2", etype="mna")))
    pd.testing.assert_frame_equal(only, both, check_exact=True)
    assert only.to_parquet() == both.to_parquet()
    v2 = feats(events(*v1, ev_row("A", CAL[6], version="v2")), model_version="v2")
    assert at(v2, "A", CAL[6])["ev_count_order_win_hl5"] == 1.0 and at(v2, "A", CAL[5])["ev_count_order_win_hl5"] == 0.0
    with pytest.raises(ValueError, match="several model versions"):
        kf.compute_features(events(*v1, ev_row("A", CAL[6], version="v2")), CAL, cover("A"), ["A"])


def test_confidence_never_feeds_a_feature():
    plain = [ev_row("A", CAL[5]), ev_row("A", CAL[9], pol=-1, mag="transformative")]
    a = feats(events(*plain))
    b = feats(events(*[dict(r, confidence=c) for r, c in zip(plain, (0.01, 0.99))]))
    pd.testing.assert_frame_equal(a, b, check_exact=True)


@pytest.mark.parametrize("bad", [dict(event_type="invented"), dict(pol=2), dict(mag="huge")])
def test_events_outside_the_schema_are_refused(bad):
    with pytest.raises(ValueError):
        feats(events(ev_row("A", CAL[3], **bad)))


def test_the_event_type_list_is_the_extractors_and_sessions_must_increase():
    from tools.labeling.label import EVENT_TYPES
    assert kf.EVENT_TYPES == tuple(EVENT_TYPES)
    with pytest.raises(ValueError, match="increasing"):
        feats(events(ev_row("A", CAL[3])), sessions=CAL[::-1])


# ------------------------------------------------------------------------------------------------------------- spillover
def edge(src, dst, vf, vt=None, etype="same_promoter_group"):
    return {"src": src, "dst": dst, "edge_type": etype, "valid_from": pd.Timestamp(vf), "valid_to": pd.Timestamp(vt) if vt else pd.NaT, "weight": np.nan,
            "source": "t", "built_at": "t", "code_commit": "t"}


def test_group_spill_is_the_neighbours_signed_magnitude_and_excludes_the_symbol():
    ev = events(ev_row("B", CAL[10], pol=1, mag="transformative"), ev_row("A", CAL[10], pol=-1, mag="transformative"))
    out = feats(ev, syms=("A", "B", "C"), edges=pd.DataFrame([edge("A", "B", CAL[0])]))
    for h in kf.HALF_LIVES:
        assert at(out, "A", CAL[10])[f"group_spill_hl{h}"] == 3.0          # B's +3, not A's own -3
        assert at(out, "B", CAL[10])[f"group_spill_hl{h}"] == -3.0
        assert at(out, "A", CAL[10 + h])[f"group_spill_hl{h}"] == pytest.approx(1.5)
    assert np.isnan(at(out, "C", CAL[10]).group_spill_hl5)                    # no verified group: NaN, not 0


def test_spill_is_the_mean_over_neighbours_and_drops_uncovered_ones():
    ev = events(ev_row("B", CAL[10], pol=1, mag="transformative"), ev_row("C", CAL[10], pol=-1, mag="minor"), ev_row("D", CAL[10], pol=1, mag="material"))
    cov = pd.concat([cover("A", "B", "C"), cover("D", since=CAL[200])], ignore_index=True)         # D is not covered around day 10
    ed = pd.DataFrame([edge("A", "B", CAL[0]), edge("C", "A", CAL[0]), edge("A", "D", CAL[0])])
    out = feats(ev, syms=("A",), cov=cov, edges=ed)
    assert at(out, "A", CAL[10]).group_spill_hl5 == pytest.approx((3 + -1) / 2)


def test_neighbours_outside_the_edge_validity_are_ignored_at_both_ends():
    ev = events(ev_row("B", CAL[3], pol=1, mag="material"))
    ed = pd.DataFrame([edge("A", "B", CAL[10], CAL[20])])
    out = feats(ev, syms=("A", "B"), edges=ed)
    assert np.isnan(at(out, "A", CAL[9]).group_spill_hl60) and not np.isnan(at(out, "A", CAL[10]).group_spill_hl60)
    assert not np.isnan(at(out, "A", CAL[19]).group_spill_hl60) and np.isnan(at(out, "A", CAL[20]).group_spill_hl60)
    for t in (9, 10, 19, 20):                                                    # the same rule as kg.edges.as_of
        assert (len(ke.as_of(ed, CAL[t])) == 1) == (not np.isnan(at(out, "A", CAL[t]).group_spill_hl60))


def test_supply_spill_is_nan_everywhere_while_no_such_edges_exist():
    out = feats(events(ev_row("B", CAL[3])), syms=("A", "B"), edges=pd.DataFrame([edge("A", "B", CAL[0])]))
    assert out[[f"supply_spill_hl{h}" for h in kf.HALF_LIVES]].isna().all().all()
    sup = feats(events(ev_row("B", CAL[3])), syms=("A", "B"), edges=pd.DataFrame([edge("A", "B", CAL[0], etype="supplier")]))
    assert at(sup, "A", CAL[3]).supply_spill_hl5 == 2.0 and sup.group_spill_hl5.isna().all()


def promoter_csv(tmp_path, **kw):
    cols = ["group", "symbol", "isin", "valid_from", "valid_to", "source_url", "source_date", "evidence_quote", "filled_by", "filled_on", "verified", "verified_by",
            "verified_on", "notes"]
    base = dict(group="G", source_url="https://x", source_date="2020-01-01", evidence_quote="q", filled_by="AB", filled_on="2026-01-01", verified="true",
                verified_by="CD", verified_on="2026-01-15", notes="", valid_from="", valid_to="")
    rows = [dict(base, symbol="A", isin="INE000A01010", **kw), dict(base, symbol="B", isin="INE000B01011", **kw)]
    with open(tmp_path / "g.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    return tmp_path / "g.csv"


def test_an_unverified_promoter_row_changes_no_feature_and_a_late_filled_start_is_not_used_early(tmp_path):
    ev = events(ev_row("B", CAL[3], pol=1, mag="material"))
    off = ke.load_promoter_edges(promoter_csv(tmp_path, verified="false"))
    assert off.empty and feats(ev, syms=("A", "B"), edges=off).group_spill_hl5.isna().all()
    on = ke.load_promoter_edges(promoter_csv(tmp_path))                          # start unknown: usable only from verified_on 2026-01-15
    out = feats(ev, syms=("A", "B"), edges=on)
    vday = pd.Timestamp("2026-01-15").date()
    before = out[(out.symbol == "A") & (out.date < pd.Timestamp(vday))]
    assert before.group_spill_hl60.isna().all()
    assert not np.isnan(at(out, "A", vday).group_spill_hl60)


def test_the_feature_writer_is_atomic_versioned_and_never_overwrites(tmp_path):
    out = feats(events(ev_row("A", CAL[3])))
    p = kf.write_features(out, tmp_path, "v1", "A")
    assert p == tmp_path / "features" / "v1" / "A.parquet" and not list(p.parent.glob("*.tmp"))
    pd.testing.assert_frame_equal(pd.read_parquet(p), out)
    with pytest.raises(FileExistsError):
        kf.write_features(out, tmp_path, "v1", "A")
    for bad_v, bad_s in (("../x", "A"), ("v1", "../A"), ("v1", "a/b"), ("", "A"), ("v1", "")):
        with pytest.raises(ValueError):
            kf.write_features(out, tmp_path, bad_v, bad_s)


def test_the_module_never_prints_and_uses_no_real_path():
    src = (Path(config.PROJECT_ROOT) / "kg" / "features.py").read_text(encoding="utf-8")
    assert "print(" not in src and "config" not in src and "LABELING" not in src


# ---- K3b: a neighbour with no price bar on T is not in the spill mean -------------------------------------------------------------------
def _k3b():
    ev = events(ev_row("B", CAL[3]), ev_row("C", CAL[3], mag="transformative"))
    ed = pd.DataFrame([edge("A", "B", CAL[0]), edge("A", "C", CAL[0])])
    return ev, ed, cover("A", "B", "C"), WARM + list(CAL)


def test_a_neighbour_with_no_bar_on_the_day_is_not_in_the_spill_mean():
    ev, ed, cov, days = _k3b()
    traded = bars(days, "ABC")
    full = feats(ev, syms=("A",), cov=cov, edges=ed, traded=traded)
    capped = feats(ev, syms=("A",), cov=cov, edges=ed, traded={**traded, CAL[5]: {"A", "B"}})           # C suspended on that day only
    alone = feats(ev, syms=("A",), cov=cov, edges=pd.DataFrame([edge("A", "B", CAL[0])]))
    assert at(capped, "A", CAL[5]).group_spill_hl5 == at(alone, "A", CAL[5]).group_spill_hl5 != at(full, "A", CAL[5]).group_spill_hl5
    assert at(capped, "A", CAL[6]).group_spill_hl5 == at(full, "A", CAL[6]).group_spill_hl5


def test_a_target_with_no_bar_or_a_day_with_no_entry_has_no_spill():
    ev, ed, cov, days = _k3b()
    out = feats(ev, syms=("A",), cov=cov, edges=ed, traded={**bars(days, "ABC"), CAL[5]: {"B", "C"}})
    assert np.isnan(at(out, "A", CAL[5]).group_spill_hl5) and np.isfinite(at(out, "A", CAL[5]).ev_signed_mag_hl5)
    gap = {d: v for d, v in bars(days, "ABC").items() if d != CAL[5]}
    assert np.isnan(at(feats(ev, syms=("A",), cov=cov, edges=ed, traded=gap), "A", CAL[5]).group_spill_hl5)


def test_a_later_bar_changes_nothing():
    ev, ed, cov, days = _k3b()
    before = {d: ({"A", "B"} if d <= CAL[5] else set()) for d in days}
    after = {**before, **{d: {"A", "B", "C"} for d in days if d > CAL[5]}}
    a, b = (feats(ev, syms=("A",), cov=cov, edges=ed, traded=t) for t in (before, after))
    cut = lambda f: f[f.date <= pd.Timestamp(CAL[5])].reset_index(drop=True)
    pd.testing.assert_frame_equal(cut(a), cut(b))


def test_neighbour_edges_without_traded_are_refused():
    ev, ed, cov, days = _k3b()
    with pytest.raises(ValueError, match="traded"):
        kf.compute_features(ev, days, cov, ["A"], ed, model_version="v1")


@pytest.mark.parametrize("key", [lambda d: pd.Timestamp(d, tz="Asia/Kolkata"), lambda d: pd.Timestamp(d) + pd.Timedelta(hours=19)])
def test_traded_keys_that_would_match_no_day_are_refused(key):
    ev, ed, cov, days = _k3b()
    with pytest.raises(ValueError, match="plain dates"):
        kf.compute_features(ev, days, cov, ["A"], ed, traded={key(d): {"A", "B", "C"} for d in days}, model_version="v1")
