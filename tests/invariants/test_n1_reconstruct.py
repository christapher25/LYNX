"""R27-N1: reconstruction, point-in-time visibility and the verifier. Synthetic data only; no network, no data."""
from __future__ import annotations

import re
from datetime import date, datetime, timezone, timedelta
from pathlib import Path

import pandas as pd
import pytest

from constituents import reconstruct as R
from constituents import verify as V
from constituents.schema import BASE_COLUMNS, CHANGE_COLUMNS

IST = timezone(timedelta(hours=5, minutes=30))
SESS = [d.date() for d in pd.bdate_range("2015-01-01", "2015-03-31")]
IDX = "Nifty 50"


def _base(isins, as_of="2015-01-01", index=IDX):
    return pd.DataFrame([(index, as_of, f"S{i}", i, "u", "q") for i in isins], columns=BASE_COLUMNS)


def _chg(rows):
    """rows: (action, isin, effective 'YYYY-MM-DD', announced 'YYYY-MM-DD')"""
    return pd.DataFrame([(IDX, f"S{i}", i, e, a, "u", "q", datetime.fromisoformat(an).replace(tzinfo=IST, hour=18))
                         for a, i, e, an in rows], columns=CHANGE_COLUMNS)


def test_a_change_is_visible_from_its_effective_date_not_before():
    base, ch = _base(["A", "B"]), _chg([("add", "C", "2015-02-02", "2015-01-20")])
    assert R.members(IDX, date(2015, 2, 1), base, ch) == {"A", "B"}
    assert R.members(IDX, date(2015, 2, 2), base, ch) == {"A", "B", "C"}


def test_a_change_announced_after_D_is_invisible_at_D_even_if_effective_earlier():
    base, ch = _base(["A", "B"]), _chg([("add", "C", "2015-02-02", "2015-02-10")])
    assert R.members(IDX, date(2015, 2, 5), base, ch) == {"A", "B"}
    assert R.members(IDX, date(2015, 2, 10), base, ch) == {"A", "B", "C"}


def test_same_day_replacement_works_in_either_row_order():
    for rows in ([("remove", "B", "2015-02-02", "2015-01-20"), ("add", "C", "2015-02-02", "2015-01-20")],
                 [("add", "C", "2015-02-02", "2015-01-20"), ("remove", "B", "2015-02-02", "2015-01-20")]):
        assert R.members(IDX, date(2015, 2, 2), _base(["A", "B"]), _chg(rows)) == {"A", "C"}


def test_remove_of_a_non_member_and_duplicate_add_fail_loudly():
    with pytest.raises(R.ReconstructionError, match="not a member"):
        R.members(IDX, date(2015, 3, 1), _base(["A"]), _chg([("remove", "Z", "2015-02-02", "2015-01-20")]))
    with pytest.raises(R.ReconstructionError, match="already a member"):
        R.members(IDX, date(2015, 3, 1), _base(["A"]), _chg([("add", "A", "2015-02-02", "2015-01-20")]))
    with pytest.raises(R.ReconstructionError, match="action"):
        R.members(IDX, date(2015, 3, 1), _base(["A"]), _chg([("swap", "A", "2015-02-02", "2015-01-20")]))


def test_base_snapshot_problems_fail_loudly():
    with pytest.raises(R.ReconstructionError, match="no base"):
        R.members(IDX, date(2015, 3, 1), _base(["A"], index="Nifty 100"), _chg([]))
    mixed = pd.concat([_base(["A"], "2015-01-01"), _base(["B"], "2015-02-01")])
    with pytest.raises(R.ReconstructionError, match="more than one as_of"):
        R.members(IDX, date(2015, 3, 1), mixed, _chg([]))


def test_a_symbol_rename_does_not_matter_because_members_are_keyed_by_isin():
    base = _base(["A", "B"])
    ch = _chg([("remove", "B", "2015-02-02", "2015-01-20")])
    ch.loc[0, "symbol"] = "RENAMED"
    assert R.members(IDX, date(2015, 2, 2), base, ch) == {"A"}


def test_changes_not_after_the_base_date_are_not_applied_twice():
    base = _base(["A", "B"], as_of="2015-02-01")
    ch = _chg([("remove", "B", "2015-01-15", "2015-01-10")])      # already reflected in the snapshot
    assert R.members(IDX, date(2015, 2, 5), base, ch) == {"A", "B"}


# ---- verifier ---------------------------------------------------------------------------------------------
def test_verifier_lists_every_failing_date_and_changes_nothing():
    base, ch = _base(["A", "B"]), _chg([("add", "C", "2015-02-02", "2015-01-20"), ("remove", "A", "2015-03-02", "2015-02-20")])
    b0, c0 = base.copy(), ch.copy()
    bad = V.verify(base, ch, SESS, counts={IDX: 2})
    days = {d for _, d, _, _ in bad}
    assert min(days) == date(2015, 2, 2) and max(days) == date(2015, 2, 27)      # 3 members from Feb 2 to the remove on Mar 2 (Mar 1 is a Sunday)
    assert all(c == 3 and e == 2 for _, _, c, e in bad)
    assert len(bad) == len([s for s in SESS if date(2015, 2, 2) <= s < date(2015, 3, 2)])
    pd.testing.assert_frame_equal(base, b0)
    pd.testing.assert_frame_equal(ch, c0)


def test_verifier_passes_when_every_session_has_the_official_count():
    assert V.verify(_base(["A", "B"]), _chg([]), SESS, counts={IDX: 2}) == []


def test_every_index_is_checked_and_the_default_counts_are_the_official_ones():
    from constituents.schema import INDEX_COUNTS
    assert INDEX_COUNTS == {"Nifty 50": 50, "Nifty Next 50": 50, "Nifty 100": 100, "Nifty 200": 200, "Nifty 500": 500,
                            "Nifty Midcap 150": 150, "Nifty Smallcap 250": 250}
    base = pd.concat([_base(["A"], index="Nifty 50"), _base(["A", "B"], index="Nifty 100")])
    bad = V.verify(base, _chg([]), SESS[:2], counts={"Nifty 50": 1, "Nifty 100": 3})
    assert {b[0] for b in bad} == {"Nifty 100"}


def test_the_report_is_written_and_the_script_exits_non_zero_on_failure(tmp_path):
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from scripts import verify_n1
    from constituents.schema import INDEX_COUNTS
    parts = [_base([f"{n}-{i}" for i in range(c - (1 if n == "Nifty 50" else 0))], "2015-01-01", index=n) for n, c in INDEX_COUNTS.items()]
    base, ch = pd.concat(parts, ignore_index=True), _chg([])
    base.to_parquet(tmp_path / "base.parquet")
    ch.to_parquet(tmp_path / "changes.parquet")
    cal = tmp_path / "cal"
    cal.mkdir()
    for d in ("2026-12-01", "2026-12-02", "2026-12-03"):
        (cal / f"{d}.parquet").write_bytes(b"")
    out = tmp_path / "rep.csv"
    assert verify_n1.main(["--dir", str(tmp_path), "--sessions-dir", str(cal), "--out", str(out), "--from", "2026-12-01"]) == 1
    rep = pd.read_csv(out)
    assert list(rep.columns) == ["index", "date", "count", "expected"] and len(rep)
    assert set(rep["index"]) == {"Nifty 50"} and set(rep["count"]) == {49} and set(rep["expected"]) == {50} and len(rep) == 3


def test_no_auto_repair_code_path_exists():
    root = Path(__file__).resolve().parents[2]
    text = "\n".join(p.read_text(encoding="utf-8") for p in [*(root / "constituents").glob("*.py"), root / "scripts" / "verify_n1.py"])
    code = re.sub(r'""".*?"""|#.*', "", text, flags=re.S)
    assert not re.search(r"\b(repair|autofix|auto_fix|patch|fillna|fix_|force_count)\w*", code, flags=re.I)
