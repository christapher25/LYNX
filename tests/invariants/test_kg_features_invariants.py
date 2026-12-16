"""K3 invariants (KG_DESIGN section 6, tests 1, 3, 7, 9) on the pure feature code; the detailed cases live in tests/test_kg_features.py."""
from __future__ import annotations

import numpy as np
import pandas as pd

from tests.test_kg_features import CAL, at, cover, ev_row, events, feats, kf


def test_6_1_no_event_is_visible_before_its_usable_from():
    out = feats(events(ev_row("A", CAL[30])))
    before = out[out.date < pd.Timestamp(CAL[30])]
    assert (before["ev_count_order_win_hl5"] == 0).all() and before.days_since_event.isna().all() and (before.has_event_history == False).all()   # noqa: E712
    assert at(out, "A", CAL[30])["ev_count_order_win_hl5"] == 1.0


def test_6_3_truncation_and_appended_future_rows_leave_every_earlier_feature_identical():
    rows = [ev_row("A", CAL[i], pol=(i % 3) - 1) for i in range(2, 120, 9)]
    full = feats(events(*rows))
    t = 60
    cut = feats(events(*[r for r in rows if CAL.index(r["usable_from"]) <= t]), sessions=CAL[:t + 1])
    pd.testing.assert_frame_equal(cut.reset_index(drop=True), full[full.date <= pd.Timestamp(CAL[t])].reset_index(drop=True), check_exact=True)


def test_6_7_missing_is_nan_not_zero_and_covered_nothing_is_zero():
    unc = feats(events(), cov=cover())
    assert unc["ev_count_mna_hl20"].isna().all() and unc.days_since_event.isna().all()
    cov = feats(events())
    assert (cov["ev_count_mna_hl20"] == 0).all() and cov.days_since_event.isna().all()


def test_6_9_a_new_model_version_leaves_the_old_versions_features_byte_identical():
    base = [ev_row("A", CAL[5]), ev_row("A", CAL[40], pol=-1)]
    a = feats(events(*base))
    b = feats(events(*base, ev_row("A", CAL[6], version="v2"), ev_row("A", CAL[50], version="v2", etype="mna")))
    assert a.to_parquet() == b.to_parquet()
