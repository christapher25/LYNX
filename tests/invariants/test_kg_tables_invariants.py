"""K1 invariants (KG_DESIGN section 6, tests 2-5), synthetic: validity at both ends, truncation, unverified rows, after-the-fact starts."""
from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

from kg import edges as ke, entities as ent, promoter as pr
from tests.test_kg_tables import LATEST, WINDOWS, PAIR, load, row

D = date


def test_6_2_no_edge_is_visible_outside_its_validity_at_both_ends(tmp_path):
    e, _ = load(tmp_path, [row(symbol="AAA", valid_from="2020-01-10", valid_to="2020-03-10"), row(symbol="BBB", isin="INE222B01012", valid_from="2019-01-01")])
    vf, vt = e.iloc[0].valid_from, e.iloc[0].valid_to
    assert ke.as_of(e, vf - pd.Timedelta(days=1)).empty and len(ke.as_of(e, vf)) == 1
    assert len(ke.as_of(e, vt - pd.Timedelta(days=1))) == 1 and ke.as_of(e, vt).empty


def test_6_3_tables_built_from_inputs_cut_at_t_give_the_same_rows_valid_at_t():
    full = ent.build_entities(WINDOWS)
    for t in (D(2018, 6, 1), D(2019, 12, 31), D(2020, 7, 2), D(2021, 1, 4), D(2022, 5, 31)):
        cut_input = [(i, s, f, min(l, t)) for i, s, f, l in WINDOWS if f <= t]
        cut = ent.build_entities(cut_input)
        replay = ent.build_entities(WINDOWS, as_of_day=t)
        pd.testing.assert_frame_equal(cut, replay)
        day = pd.Timestamp(t)
        while day > pd.Timestamp(D(2017, 12, 25)):
            for sym in {w[1] for w in WINDOWS}:
                assert ent.entity_at(cut, sym, day) == ent.entity_at(full, sym, day), (t, sym, day)
            day -= pd.Timedelta(days=37)


def test_6_3_promoter_edges_from_rows_verified_by_t_equal_the_full_tables_at_t(tmp_path):
    rows = [row(symbol="AAA", verified_on="2026-01-10"), row(symbol="BBB", isin="INE222B01012", verified_on="2026-01-10"),
            row(symbol="CCC", isin="INE333C01013", verified_on="2026-06-01")]
    full, _ = load(tmp_path, rows)
    cut, _ = load(tmp_path, rows[:2])
    t = "2026-03-01"
    pd.testing.assert_frame_equal(ke.as_of(full, t).reset_index(drop=True), ke.as_of(cut, t).reset_index(drop=True))
    assert len(ke.as_of(full, "2026-06-01")) == 3 and len(ke.as_of(cut, "2026-06-01")) == 1


def test_6_4_a_verified_false_row_changes_no_edge_and_no_feature_input(tmp_path):
    base, _ = load(tmp_path, PAIR)
    e, _ = load(tmp_path, PAIR + [row(symbol="CCC", isin="INE333C01013", verified="false")])
    pd.testing.assert_frame_equal(base, e)
    for day in ("2026-12-19", "2026-12-20", "2030-01-01"):
        assert set(ke.as_of(e, day).src) | set(ke.as_of(e, day).dst) <= {"AAA", "BBB"}


def test_6_5_a_start_filled_after_the_fact_is_never_used_before_its_verification_date(tmp_path):
    verified_on = pd.Timestamp("2026-12-20")
    e, _ = load(tmp_path, [row(symbol="AAA", valid_from="", verified_on="2026-12-20"), row(symbol="BBB", isin="INE222B01012", valid_from="", verified_on="2026-12-20")])
    for back in range(1, 4000, 97):
        assert ke.as_of(e, verified_on - pd.Timedelta(days=back)).empty
    assert len(ke.as_of(e, verified_on)) == 1
