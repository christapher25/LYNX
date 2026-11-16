"""Tests for scripts/count_row21_affected_trades.py (R21-5 part B): read-only count of M1-M3 trades touching a row-21 symbol-date.
Hand-built logs under tmp_path; a business-day calendar; never the real data/."""
import json

import pandas as pd
import pytest

from scripts import count_row21_affected_trades as cat

SESSIONS = pd.bdate_range("2019-01-01", "2020-12-31")
EX = "2020-03-16"                                          # a Monday


def approved_doc():
    return {"history_cutoff": "2026-09-29",
            "approved": [{"symbol": "AAA", "ex_date": EX, "raw_subject": "Split", "kind": "gain",
                          "old": {"adjustment_factor": None}, "new": {"adjustment_factor": 0.5}},
                         {"symbol": "LATE", "ex_date": "2026-10-22", "raw_subject": "Split", "kind": "gain",
                          "old": {"adjustment_factor": None}, "new": {"adjustment_factor": 0.1}}],
            "held": [{"symbol": "HHH", "ex_date": EX, "raw_subject": "Odd", "new_factor": 0.1, "check_combined": "no_price",
                      "no_price_reason": "no_adjusted_file"}]}


def _entry_exit(decision, h):
    i = SESSIONS.searchsorted(pd.Timestamp(decision), side="right")
    return SESSIONS[i], SESSIONS[i + h - 1]


# (symbol, decision, published): h = 5
TRADES = [
    ("AAA", "2020-03-10", True),    # entry 03-11 .. exit 03-17: spans the ex-date
    ("AAA", "2020-03-09", True),    # entry 03-10 .. exit 03-16: exit ON the ex-date -> spans
    ("AAA", "2020-03-06", True),    # entry 03-09 .. exit 03-13: ends the session before the ex-date -> NOT spanning
    ("AAA", "2020-03-02", True),    # entry 03-03 .. exit 03-09: before
    ("AAA", "2020-04-01", True),    # after the ex-date; the 252-session look-back contains it
    ("AAA", "2020-05-01", False),   # candidate only
    ("HHH", "2020-03-10", True),    # held symbol, spans
    ("ZZZ", "2020-03-10", True),    # untouched
    ("ZZZ", "2020-03-11", False),
]


def log_frame(with_dates: bool, arm="a", h=5):
    rows = []
    for sym, dec, pub in TRADES:
        e, x = _entry_exit(dec, h)
        r = {"decision_date": pd.Timestamp(dec), "symbol": sym, "horizon": h, "score": 0.5, "fill_status": "FILLED",
             "y_net": 0.01, "published": pub, "arm": arm}
        if with_dates:
            r.update(entry_date=e, label_end_date=x)
        rows.append(r)
    return pd.DataFrame(rows)


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "processed"
    (root / "m3").mkdir(parents=True)
    (root / "m1b").mkdir()
    for arm in ("a", "ungated"):
        log_frame(True, arm).to_parquet(root / "m3" / f"log_h5_floor_{arm}.parquet")
    log_frame(True, "a").to_parquet(root / "m3" / "log_h5_zero_a.parquet")         # zero impact: not counted (floor run only)
    (root / "m3" / "meta_h5_floor.json").write_text(json.dumps({"first_judged_week": "2020-03-09", "end": "2020-12-31"}))
    log_frame(False, "gate_age").to_parquet(root / "m1b" / "log_h5_floor_gate_age.parquet")
    approved = tmp_path / "approved.json"
    approved.write_text(json.dumps(approved_doc()))
    return root, approved, tmp_path


def run(tree):
    root, approved, tmp = tree
    out = tmp / "affected.md"
    code = cat.main(["--approved", str(approved), "--out", str(out)], processed_dir=root, sessions=SESSIONS)
    return code, out


def rows_of(out):
    return pd.read_csv(out.with_suffix(".counts.csv"))


def test_counts_for_a_hand_built_log(tree):
    code, out = run(tree)
    assert code == 0
    c = rows_of(out)
    r = c[(c.milestone == "M3") & (c.arm == "a") & (c.horizon == 5) & (c.window == "whole") & (c.list == "approved")].iloc[0]
    assert r.published_total == 7
    assert r.published_in_symbol == 5
    assert r.published_spanning_ex_date == 2                # 03-10 and 03-09; NOT 03-06 (ends the session before)
    assert r.published_spanning_entry_on_ex_date == 0
    assert r.published_before_ex_date == 4                  # every AAA trade decided before the ex-date (prices rescaled)
    assert r.published_lookback_contains_ex_date == 1       # 04-01
    assert r.candidate_rows_in_symbol == 6
    assert r.candidate_weeks_with_symbol == 6
    h = c[(c.milestone == "M3") & (c.arm == "a") & (c.window == "whole") & (c.list == "held")].iloc[0]
    assert h.published_in_symbol == 1 and h.published_spanning_ex_date == 1 and h.candidate_rows_in_symbol == 1


def test_judged_window_starts_at_first_judged_week(tree):
    _, out = run(tree)
    c = rows_of(out)
    r = c[(c.milestone == "M3") & (c.arm == "a") & (c.window == "judged") & (c.list == "approved")].iloc[0]
    assert r.published_total == 5                           # decisions on/after 2020-03-09: AAA 03-10, 03-09, 04-01, HHH, ZZZ
    assert r.published_in_symbol == 3 and r.published_spanning_ex_date == 2


def test_m1_style_log_without_dates_derives_the_window(tree):
    _, out = run(tree)
    c = rows_of(out)
    r = c[(c.milestone == "M1b") & (c.arm == "gate_age") & (c.window == "whole") & (c.list == "approved")].iloc[0]
    assert r.published_spanning_ex_date == 2 and r.published_in_symbol == 5


def test_only_the_floor_run_is_counted(tree):
    _, out = run(tree)
    assert set(rows_of(out)["impact"]) == {"floor"}


def test_held_symbols_are_kept_separate(tree):
    _, out = run(tree)
    c = rows_of(out)
    ap = c[(c.list == "approved")]
    assert (ap.published_in_symbol <= 5).all()               # HHH never counted as approved
    trades = pd.read_csv(out.with_suffix(".csv"))
    assert set(trades.loc[trades["list"] == "held", "symbol"]) == {"HHH"}
    assert set(trades.loc[trades["list"] == "approved", "symbol"]) == {"AAA"}


def test_trade_csv_lists_spanning_published_trades_with_factor_and_y_net(tree):
    _, out = run(tree)
    t = pd.read_csv(out.with_suffix(".csv"))
    m3a = t[(t.milestone == "M3") & (t.arm == "a")]
    assert sorted(m3a["decision_date"]) == ["2020-03-09", "2020-03-10", "2020-03-10"]
    assert set(m3a.columns) >= {"milestone", "arm", "horizon", "symbol", "decision_date", "entry_date", "exit_date", "ex_date", "factor",
                                "y_net", "list"}
    assert m3a.loc[m3a.symbol == "AAA", "factor"].iloc[0] == 0.5


def test_entries_after_the_cutoff_are_not_counted(tree):
    _, out = run(tree)
    assert "LATE" not in out.read_text(encoding="utf-8").split("## Counts")[1]


def test_missing_milestone_directories_are_named(tree):
    _, out = run(tree)
    text = out.read_text(encoding="utf-8")
    assert "M1: no saved logs" in text and "M2: no saved logs" in text


def test_read_only_on_the_processed_tree(tree):
    root = tree[0]
    before = {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in root.rglob("*")}
    run(tree)
    assert {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in root.rglob("*")} == before
