"""R27-P1: the 12 fold cutoffs against the real NSE session calendar (PRISM_PREREG section 3). Needs data/raw/bhavcopy."""
from __future__ import annotations

from datetime import date

import pytest

from prism import windows

TABLE = {2015: "2014-09-29", 2016: "2015-10-05", 2017: "2016-10-05", 2018: "2017-10-05", 2019: "2018-10-03",
         2020: "2019-10-03", 2021: "2020-10-07", 2022: "2021-10-06", 2023: "2022-10-06", 2024: "2023-10-04",
         2025: "2024-10-04", 2026: "2025-10-06"}


def _sessions():
    from config import BHAVCOPY_DIR
    from data.trading_calendar import trading_sessions
    if not BHAVCOPY_DIR.exists():
        pytest.skip("equity bhavcopy not present")
    return trading_sessions((BHAVCOPY_DIR,))


def test_the_12_fold_cutoffs_equal_the_prereg_table():
    s = _sessions()
    for year, expected in TABLE.items():
        assert windows.cutoff_for(year, s) == date.fromisoformat(expected), year
    assert windows.fold_cutoff(2027, s) == date(2025, 10, 6)
