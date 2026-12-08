"""R22-4: the M4 mechanics check crashed on real data: _folds(mechanics=True) made folds up to 2025 from the full calendar while the
mechanics candidates stop at 2022, so the fold testing 2024 had no training rows. In mechanics mode only folds whose whole test year lies
inside MECH_START..MECH_END are kept (test years 2021 and 2022). The real path is unchanged. The calendar here has the real calendar's
span (1994-11-03 to the M4 data end), as business days, so no data file is read."""
import numpy as np
import pandas as pd
import pytest

from scripts import run_m1, run_m4
from vanta import baselines as bl
from vanta import m1, m4
from vanta import walkforward as wf

SESSIONS = pd.DatetimeIndex(pd.bdate_range("1994-11-03", m4.DATA_END))


def _mech_cands():
    weeks = run_m1.weekly_dates(SESSIONS, run_m4.MECH_START, run_m4.MECH_END)
    return pd.DataFrame({"decision_date": weeks, "symbol": "S0"})


@pytest.mark.parametrize("h", m4.ALL_HORIZONS)
def test_mechanics_folds_test_only_2021_and_2022(h):
    folds = run_m4._folds(SESSIONS, h, _mech_cands(), mechanics=True)
    assert [f.test_start.year for f in folds] == [2021, 2022]
    for f in folds:
        assert f.test_start >= run_m4.MECH_START and f.test_end <= run_m4.MECH_END
        assert f.train_start >= run_m4.MECH_START                      # every fold trains on mechanics candidates


@pytest.mark.parametrize("h", m4.ALL_HORIZONS)
def test_every_mechanics_fold_has_training_rows(h):
    cands = _mech_cands()
    for f in run_m4._folds(SESSIONS, h, cands, mechanics=True):
        d = cands["decision_date"]
        assert ((d >= f.train_start) & (d < f.val_start)).any(), f


@pytest.mark.parametrize("h", m4.ALL_HORIZONS)
def test_the_real_path_is_unchanged(h):
    cands = pd.DataFrame({"decision_date": run_m1.weekly_dates(SESSIONS, run_m1.WINDOW_START, m4.DATA_END), "symbol": "S0"})
    got = run_m4._folds(SESSIONS, h, cands, mechanics=False)
    want = wf.make_folds(SESSIONS, h, train_years=4, val_years=1, first_year=int(cands["decision_date"].min().year), include_val_in_fit=False)
    assert got == want and got[-1].test_end.year > 2022


@pytest.mark.parametrize("h", m4.ALL_HORIZONS)
def test_the_mechanics_window_has_judged_weeks(h):
    """The judged-window rule needs 52 weeks of scored history: scores start with the 2021 test year (2021-01-01), so the first judged week
    is 52 weeks later (2021-12-31) and the 2022 test year is judged."""
    cands = _mech_cands()
    folds = run_m4._folds(SESSIONS, h, cands, mechanics=True)
    d = cands["decision_date"]
    scored = cands[np.logical_or.reduce([(d >= f.test_start) & (d <= f.test_end) for f in folds])].assign(score=1.0)
    win = bl.first_scored_and_judged_week(scored, m1.OOS_START)
    assert pd.notna(win["first_judged_week"])
    judged = scored["decision_date"][scored["decision_date"] >= win["first_judged_week"]].nunique()
    assert win["first_scored_week"] == pd.Timestamp("2021-01-01")
    assert win["first_judged_week"] == win["first_scored_week"] + pd.Timedelta(weeks=52)
    assert judged >= 52, (win, judged)
