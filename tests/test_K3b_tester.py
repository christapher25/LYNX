"""K3b TESTER: the cap with traded_on's own output, both edge types, key spellings and a future that is cut off."""
import numpy as np
import pandas as pd
import pytest

from kg import features as kf
from kg.edges import traded_on
from tests.test_kg_features import CAL, WARM, at, bars, cover, edge, ev_row, events, feats

DAYS = WARM + list(CAL)
EV = events(ev_row("B", CAL[3]), ev_row("C", CAL[3], mag="transformative"))
EDGES = pd.DataFrame([edge("A", "B", CAL[0]), edge("A", "C", CAL[0])])
COV = cover("A", "B", "C")


def run(traded, edges=EDGES, **kw):
    return feats(EV, syms=("A",), cov=COV, edges=edges, traded=traded, **kw)


def test_the_output_of_traded_on_is_read_as_it_is():
    close = pd.DataFrame(1.0, index=pd.to_datetime(DAYS), columns=["A", "B", "C"])
    close.loc[pd.Timestamp(CAL[5]), "C"] = np.nan                                  # suspended for one day
    out = run({d: traded_on(close, d) for d in DAYS})
    pd.testing.assert_frame_equal(out, run({**bars(DAYS, "ABC"), CAL[5]: {"A", "B"}}))
    assert at(out, "A", CAL[5]).group_spill_hl5 != at(run(bars(DAYS, "ABC")), "A", CAL[5]).group_spill_hl5


def test_a_target_with_no_bar_gets_no_spill_that_day():
    out = run({**bars(DAYS, "ABC"), CAL[5]: {"B", "C"}})
    assert np.isnan(at(out, "A", CAL[5]).group_spill_hl5) and np.isfinite(at(out, "A", CAL[6]).group_spill_hl5)


def test_entries_after_a_day_can_be_dropped_without_changing_that_day():
    full = run(bars(DAYS, "ABC"))
    cut = run({d: v for d, v in bars(DAYS, "ABC").items() if d <= CAL[8]})
    upto = lambda f: f[f.date <= pd.Timestamp(CAL[8])].reset_index(drop=True)     # noqa: E731
    pd.testing.assert_frame_equal(upto(full), upto(cut))
    assert cut[cut.date > pd.Timestamp(CAL[8])].group_spill_hl5.isna().all()


def test_supply_edges_are_capped_too_and_need_traded():
    supply = EDGES.assign(edge_type=kf.SUPPLY_TYPES[0])
    out = run({**bars(DAYS, "ABC"), CAL[5]: {"A"}}, edges=supply)
    assert np.isnan(at(out, "A", CAL[5]).supply_spill_hl5) and np.isfinite(at(out, "A", CAL[6]).supply_spill_hl5)
    with pytest.raises(ValueError, match="traded"):
        kf.compute_features(EV, DAYS, COV, ["A"], supply, model_version="v1")


def test_other_edge_types_need_no_traded_and_an_empty_map_drops_every_neighbour():
    other = EDGES.assign(edge_type="same_sector")
    assert kf.compute_features(EV, DAYS, COV, ["A"], other, model_version="v1").group_spill_hl5.isna().all()
    assert run({}).group_spill_hl5.isna().all()


@pytest.mark.xfail(strict=True, reason="TESTER: a date key and a Timestamp key of one day collapse; the later entry silently wins")
def test_two_keys_of_one_day_are_refused():
    with pytest.raises(ValueError):
        run({**bars(DAYS, "ABC"), pd.Timestamp(CAL[5]): {"A"}})
