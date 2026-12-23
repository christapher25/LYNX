"""CA-COMBINED item 3: on the REAL files, no applied factor is contradicted by the first open beyond the declared band (HELD-ACTIONS rule), unless
the line is named below with its reason. Skips without data. READ-ONLY.

Small on purpose (it runs in every full run): one symbol at a time, a few columns of that symbol's adjusted file, only symbols with a factor, and
only results are kept. The adjusted file holds EQ rows only, so an ex date is judged only if the share has EQ rows on two consecutive sessions
around it (after a stretch in another series, PREV_CLOSE is that series' close and would look like a restatement). The rest is not judged here;
scripts/ca_combined_evidence.py reads every series and is the full check."""
from pathlib import Path

import pandas as pd
import pytest

import config
from scripts import held_actions_evidence as H

HALF = "half of a bonus-and-split is applied: awaiting the owner's correction (D-11)"
NOT_EQUITY = "a factor for preference shares or debentures: awaiting the owner's correction (D-11)"
HELD = "one of two actions is applied: awaiting the owner's correction (D-3)"
UNPRICED = "the parser reads a split, nothing is stored and there is no price around the date: stored rows stay as they are"
# NOT JUDGED HERE (10 of the lines below, no EQ rows on two consecutive sessions around the ex date; only scripts/ca_combined_evidence.py,
# which reads every series, sees them): CUPID 2024-04-04, JBMA 2014-10-08, LAL 2024-03-28, MINDACORP 2015-01-05, RNBDENIMS 2026-04-02,
# SARVESHWAR 2023-09-15, SBC 2022-02-22, VAKRANGEE 2012-04-12, VERTOZ 2024-07-05, VINNY 2023-02-24.
# Remove a line once its correction is applied. A new contradiction must be explained here or fixed.
EXPLAINED: dict = {
    ("3PLAND", "2008-03-11"): UNPRICED, ("ASTRAZEN", "2006-06-15"): UNPRICED, ("BIRLAMONEY", "2008-07-11"): UNPRICED,
    ("CORALHUB", "2009-02-27"): UNPRICED, ("DELTACORP", "2008-01-15"): UNPRICED, ("KGL", "2008-04-04"): UNPRICED,
    ("KMSUGAR", "2010-03-26"): UNPRICED, ("SHREEKRPET", "2000-08-23"): UNPRICED,
    ("ASHOKA", "2013-07-03"): HALF,
    ("AVANTIFEED", "2018-06-26"): HALF,
    ("BAJFINANCE", "2016-09-08"): HALF,
    ("BLKASHYAP", "2010-09-29"): HALF,
    ("CCL", "2013-08-19"): HALF,
    ("DEEPAKNTR", "2014-06-20"): HALF,
    ("DPSCLTD", "2011-12-15"): HALF,
    ("EIHOTEL", "2006-09-12"): HALF,
    ("HINDCOMPOS", "2017-05-25"): HALF,
    ("HINDZINC", "2011-03-07"): HALF,
    ("INDOCO", "2012-05-17"): HALF,
    ("JBMA", "2014-10-08"): HALF,
    ("MINDACORP", "2015-01-05"): HALF,
    ("MMTC", "2010-07-29"): HALF,
    ("NATIONALUM", "2011-03-15"): HALF,
    ("ONGC", "2011-02-08"): HALF,
    ("RAJTV", "2014-03-25"): HALF,
    ("RAMASTEEL", "2016-03-14"): HALF,
    ("RASOYPR", "2013-03-21"): HALF,
    ("RESURGERE", "2010-09-15"): HALF,
    ("SHARONBIO", "2014-02-20"): HALF,
    ("STER", "2010-06-21"): HALF,
    ("SUDARSCHEM", "2014-09-30"): HALF,
    ("SUNILHITEC", "2016-12-01"): HALF,
    ("TECHM", "2015-03-19"): HALF,
    ("TITAN", "2011-06-23"): HALF,
    ("VAKRANGEE", "2012-04-12"): HALF,
    ("ASTRAZEN", "2008-01-04"): NOT_EQUITY,
    ("BRITANNIA", "2010-03-08"): NOT_EQUITY,
    ("SIYSIL", "2026-08-21"): NOT_EQUITY,
    ("TVSHLTD", "2026-09-08"): NOT_EQUITY,
    ("TVSMOTOR", "2025-08-25"): NOT_EQUITY,
    ("CUPID", "2024-04-04"): HELD,
    ("LAL", "2024-03-28"): HELD,
    ("RNBDENIMS", "2026-04-02"): HELD,
    ("SARVESHWAR", "2023-09-15"): HELD,
    ("SBC", "2022-02-22"): HELD,
    ("VERTOZ", "2024-07-05"): HELD,
    ("VINNY", "2023-02-24"): HELD,
    ("DVL", "2021-08-05"): "text says bonus 1:2, the price did not move: unsettled",
    ("KWALITY", "2010-06-15"): "bonus 5:7, price fit 1.46: unsettled",
    ("LAKSHVILAS", "2006-11-17"): "bonus and rights on one day: the rights move the price too",
}


def contradicted_lines(actions_dir: Path, adjusted_dir: Path, sessions: list) -> set:
    """(symbol, ex date) whose stored factor the first open (or NSE's restated previous close) contradicts."""
    found = set()
    for f in sorted(Path(actions_dir).glob("*.parquet")):
        actions = pd.read_parquet(f, columns=["ex_date", "adjustment_factor"])
        days = pd.to_datetime(actions.loc[actions["adjustment_factor"].notna(), "ex_date"], errors="coerce").dropna().unique()
        prices = Path(adjusted_dir) / f.name
        if not len(days) or not prices.exists():
            continue
        bars = pd.read_parquet(prices, columns=["DATE", "OPEN", "CLOSE", "PREV_CLOSE"]).assign(SERIES="EQ")
        empty = bars.iloc[:0].assign(ADJ_CLOSE=0.0)
        for day in days:
            applied = H.recorded_factor(actions, day)
            if abs(applied - 1) <= H.TOLERANCE:
                continue
            ev = H.price_evidence(bars, empty, day)
            gap = None if ev["last_date"] is None or ev["resume_date"] is None else H.gap_sessions(sessions, ev["last_date"], ev["resume_date"])
            if gap == 1 and H.verdict(applied, ev["implied_factor"], ev["move"], gap) == "CONTRADICTED":
                found.add((f.stem, str(pd.Timestamp(day).date())))
    return found


def test_a_contradicted_factor_is_found_and_a_right_one_is_not(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "p").mkdir()
    days = [pd.Timestamp("2024-01-05"), pd.Timestamp("2024-01-08")]
    for symbol, factor in (("HALF", 0.5), ("RIGHT", 0.1)):
        pd.DataFrame({"ex_date": [days[1]], "adjustment_factor": [factor]}).to_parquet(tmp_path / "a" / f"{symbol}.parquet")
        pd.DataFrame({"DATE": days, "OPEN": [100.0, 10.0], "CLOSE": [100.0, 10.0], "PREV_CLOSE": [100.0, 100.0]}).to_parquet(tmp_path / "p" / f"{symbol}.parquet")
    assert contradicted_lines(tmp_path / "a", tmp_path / "p", days) == {("HALF", "2024-01-08")}
    # a session without an EQ row between the two: PREV_CLOSE is another series' close, so the date is not judged
    between = [days[0], pd.Timestamp("2024-01-06"), days[1]]
    assert contradicted_lines(tmp_path / "a", tmp_path / "p", between) == set()


@pytest.mark.skipif(not any(config.CORPORATE_ACTIONS_DIR.glob("*.parquet")) or not any(config.ADJUSTED_PRICES_DIR.glob("*.parquet")), reason="needs the real data")
def test_no_applied_factor_is_contradicted_by_the_first_open_unless_named():
    sessions = [pd.Timestamp(f.stem) for f in sorted(config.BHAVCOPY_DIR.glob("*.parquet"))]
    new = sorted(contradicted_lines(config.CORPORATE_ACTIONS_DIR, config.ADJUSTED_PRICES_DIR, sessions) - set(EXPLAINED))
    assert not new, f"applied factors the price contradicts, not on the named list: {new}"
