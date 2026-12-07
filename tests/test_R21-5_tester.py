"""TESTER edge cases for R21-5 (tagged data-corrected M3 re-run; count of affected trades). Everything under tmp_path; nothing reads or
writes the real data\\ tree except where noted (read-only)."""
import os
import time

import numpy as np
import pandas as pd
import pytest

import config
from scripts import run_m1, run_m1b, run_m2, run_m3

SESSIONS = pd.bdate_range("2019-01-01", "2020-12-31")
SHARED = ("m3", "m1b", "m1", "m2", "baselines")


@pytest.fixture
def tree(tmp_path, monkeypatch):
    root = tmp_path / "processed"
    for d in SHARED:
        (root / d).mkdir(parents=True)
    monkeypatch.setattr(config, "PROCESSED_DATA_DIR", root)
    monkeypatch.setattr(run_m3, "M3_DIR", root / "m3")
    monkeypatch.setattr(run_m1b, "M1B_DIR", root / "m1b")
    monkeypatch.setattr(run_m1b, "M1_DIR", root / "m1")          # run_m1b's OWN module global (import-time value: data/processed/m1)
    monkeypatch.setattr(run_m1, "M1_DIR", root / "m1")
    monkeypatch.setattr(run_m1b, "FORCE", False)
    monkeypatch.setitem(run_m3._ROUTE, "tag", "")
    monkeypatch.setitem(run_m3._ROUTE, "mechanics", False)
    return root


# ------------------------------------------------------------------------------------------------ finding 1: liquidity-rank fallback
def test_isolated_liquidity_rank_never_falls_back_to_shared_m1(tree, tmp_path, monkeypatch):
    adj = tmp_path / "adjusted"
    adj.mkdir()
    pd.DataFrame({"DATE": [SESSIONS[0]], "ADJ_CLOSE": [1.0]}).to_parquet(adj / "AAA.parquet")
    monkeypatch.setattr(config, "ADJUSTED_PRICES_DIR", adj)
    stale = tree / "m1" / "liquidity_rank_2010-01-08.parquet"
    pd.DataFrame({"date": [SESSIONS[5]], "symbol": ["SHARED_M1"], "liquidity_rank": [1.0]}).to_parquet(stale)
    future = time.time() + 10 * 365 * 86400                    # newer than every adjusted file and gates/liquidity.py
    os.utime(stale, (future, future))
    monkeypatch.setattr(run_m1, "liquidity_rank_frame",
                        lambda start: pd.DataFrame({"date": [SESSIONS[5]], "symbol": ["REBUILT"], "liquidity_rank": [1.0]}))
    run_m3.route_inputs("datafix", mechanics=False)
    out = run_m1b.liquidity_rank_frame(SESSIONS[0])
    assert list(out["symbol"]) == ["REBUILT"], "an isolated run read the shared m1/ liquidity rank through the mtime fallback"


def test_untagged_liquidity_rank_fallback_still_works(tree, tmp_path, monkeypatch):
    """The other side of finding 1: today's untagged behaviour (fallback to a fresh m1/ file) must survive any fix."""
    adj = tmp_path / "adjusted"
    adj.mkdir()
    pd.DataFrame({"DATE": [SESSIONS[0]], "ADJ_CLOSE": [1.0]}).to_parquet(adj / "AAA.parquet")
    monkeypatch.setattr(config, "ADJUSTED_PRICES_DIR", adj)
    stale = tree / "m1" / "liquidity_rank_2010-01-08.parquet"
    pd.DataFrame({"date": [SESSIONS[5]], "symbol": ["SHARED_M1"], "liquidity_rank": [1.0]}).to_parquet(stale)
    future = time.time() + 10 * 365 * 86400
    os.utime(stale, (future, future))
    monkeypatch.setattr(run_m1, "liquidity_rank_frame", lambda start: pytest.fail("untagged run should reuse the fresh m1 file"))
    run_m3.route_inputs("", mechanics=False)
    assert list(run_m1b.liquidity_rank_frame(SESSIONS[0])["symbol"]) == ["SHARED_M1"]


# ------------------------------------------------------------------------------------------------ data-end cap, real label code
def _loader(closes_by_symbol):
    def load(symbol):
        if symbol not in closes_by_symbol:
            return None
        c = np.asarray(closes_by_symbol[symbol], float)
        idx = SESSIONS[:len(c)]
        bars = pd.DataFrame({k: c for k in ("raw_open", "raw_high", "raw_low", "raw_close", "open", "high", "low", "close")}, index=idx)
        return bars, pd.Series(1.0, index=idx), pd.DataFrame({"date": pd.to_datetime([]), "symbol": [], "side": []}), set(idx)
    return load


def _fixture_prices(tmp_path, monkeypatch, closes_by_symbol):
    adj, circ = tmp_path / "adjusted", tmp_path / "circuits"
    adj.mkdir(exist_ok=True), circ.mkdir(exist_ok=True)
    monkeypatch.setattr(config, "ADJUSTED_PRICES_DIR", adj)
    monkeypatch.setattr(config, "CIRCUIT_FEATURES_DIR", circ)
    for s in closes_by_symbol:
        (adj / f"{s}.parquet").write_bytes(b"x")
        (circ / f"{s}.parquet").write_bytes(b"x")
    import scripts.report_nel_coverage as rnc
    monkeypatch.setattr(rnc, "load_symbol", _loader(closes_by_symbol))


def test_label_crossing_the_cap_stays_unmatured(tree, tmp_path, monkeypatch):
    """Boundary: a decision 5 sessions before the cap with h=20 must NOT mature on bars after the cap (LEAD answer 1)."""
    closes = np.linspace(100, 200, len(SESSIONS))
    _fixture_prices(tmp_path, monkeypatch, {"AAA": closes})
    cap = pd.Timestamp("2020-06-30")
    capped = SESSIONS[SESSIONS <= cap]
    d = capped[-6]
    cands = pd.DataFrame({"decision_date": [d], "symbol": ["AAA"], "liquidity_rank": [1.0]})
    with run_m3.capped_bars(cap):
        lab = run_m3.build_hold_labels(cands, 20, capped, {}, tag="capchk", mechanics=False)
    assert lab["fill_status"].iloc[0] != "FILLED" or not np.isfinite(lab["y_net"].iloc[0])
    assert not (pd.to_datetime(lab["label_end_date"]) > cap).any()
    # the same request with no cap matures (the cap, not the fixture, is what kept it open); different tag so no chunk is shared
    full = run_m3.build_hold_labels(cands, 20, SESSIONS, {}, tag="nocap", mechanics=False)
    assert full["fill_status"].iloc[0] == "FILLED" and np.isfinite(full["y_net"].iloc[0])


def test_label_ending_exactly_on_the_cap_is_kept(tree, tmp_path, monkeypatch):
    """Boundary: a holding window whose exit is the cap session itself is a normal matured label, identical to the uncapped one."""
    closes = np.linspace(100, 200, len(SESSIONS))
    _fixture_prices(tmp_path, monkeypatch, {"AAA": closes})
    cap = pd.Timestamp("2020-06-30")
    capped = SESSIONS[SESSIONS <= cap]
    cands = pd.DataFrame({"decision_date": list(capped[-26:-14]), "symbol": "AAA", "liquidity_rank": 1.0})
    full = run_m3.build_hold_labels(cands, 20, SESSIONS, {}, tag="nocap", mechanics=False).set_index("decision_date")
    on_cap = full[pd.to_datetime(full["label_end_date"]) == cap]
    assert len(on_cap) == 1                                                  # the fixture really has a window ending on the cap
    with run_m3.capped_bars(cap):
        lab = run_m3.build_hold_labels(cands, 20, capped, {}, tag="capchk", mechanics=False).set_index("decision_date")
    d = on_cap.index[0]
    assert lab.loc[d, "fill_status"] == "FILLED" and lab.loc[d, "y_net"] == pytest.approx(on_cap.loc[d, "y_net"])


def test_bar_cap_alone_stops_maturity(tree, tmp_path, monkeypatch):
    """Defence in depth: even if a caller passed the UNcapped calendar, capped_bars alone must keep post-cap bars out of a label."""
    closes = np.linspace(100, 200, len(SESSIONS))
    _fixture_prices(tmp_path, monkeypatch, {"AAA": closes})
    cap = pd.Timestamp("2020-06-30")
    d = SESSIONS[SESSIONS <= cap][-6]
    cands = pd.DataFrame({"decision_date": [d], "symbol": ["AAA"], "liquidity_rank": [1.0]})
    with run_m3.capped_bars(cap):
        lab = run_m3.build_hold_labels(cands, 20, SESSIONS, {}, tag="capchk", mechanics=False)
    assert lab["fill_status"].iloc[0] != "FILLED" or not np.isfinite(lab["y_net"].iloc[0])
    assert not (pd.to_datetime(lab["label_end_date"]) > cap).any()


def test_delisted_symbol_gives_no_data_not_a_crash(tree, tmp_path, monkeypatch):
    """A symbol with no price file at all (delisted / missing): load_symbol -> None; capped_bars must pass None through, row NO_DATA."""
    _fixture_prices(tmp_path, monkeypatch, {"AAA": np.full(300, 100.0)})
    cands = pd.DataFrame({"decision_date": [SESSIONS[10], SESSIONS[10]], "symbol": ["AAA", "GONE"], "liquidity_rank": [1.0, 2.0]})
    with run_m3.capped_bars("2020-06-30"):
        lab = run_m3.build_hold_labels(cands, 20, SESSIONS[SESSIONS <= "2020-06-30"], {}, tag="capchk", mechanics=False)
    assert lab.set_index("symbol").loc["GONE", "fill_status"] == "NO_DATA"
    assert len(lab) == 2


def test_changing_the_cap_within_a_tag_does_not_reuse_chunks(tree, tmp_path, monkeypatch):
    closes = np.linspace(100, 200, len(SESSIONS))
    _fixture_prices(tmp_path, monkeypatch, {"AAA": closes})
    early, late = pd.Timestamp("2020-06-30"), pd.Timestamp("2020-12-31")
    d = SESSIONS[SESSIONS <= early][-6]
    cands = pd.DataFrame({"decision_date": [d], "symbol": ["AAA"], "liquidity_rank": [1.0]})
    with run_m3.capped_bars(early):
        first = run_m3.build_hold_labels(cands, 20, SESSIONS[SESSIONS <= early], {}, tag="chkfix", mechanics=False)
    with run_m3.capped_bars(late):
        second = run_m3.build_hold_labels(cands, 20, SESSIONS[SESSIONS <= late], {}, tag="chkfix", mechanics=False)
    assert first["fill_status"].iloc[0] != "FILLED"
    assert second["fill_status"].iloc[0] == "FILLED", "the later cap reused the earlier cap's unmatured chunk"


def test_capped_bars_is_restored_after_an_exception(monkeypatch):
    import scripts.report_nel_coverage as rnc
    orig = rnc.load_symbol
    with pytest.raises(RuntimeError):
        with run_m3.capped_bars("2020-06-30"):
            assert rnc.load_symbol is not orig
            raise RuntimeError("interrupted run")
    assert rnc.load_symbol is orig


# ------------------------------------------------------------------------------------------------ argument rules, more cases
def _args(**kw):
    base = dict(horizon=20, impact=None, tune=False, score=False, report=False, end=None, first_year=None, train_years=4, val_years=1,
                max_folds=None, n_boot=2000, force=False, mechanics_check=False, tag="", data_end=None, approved=None)
    base.update(kw)
    return argparse_ns(base)


def argparse_ns(d):
    from types import SimpleNamespace
    return SimpleNamespace(**d)


@pytest.mark.parametrize("kw, ok", [
    (dict(tag="datafix", report=True), False),                                            # the report also needs --data-end
    (dict(tag="datafix", data_end="2026-09-30", report=True), True),
    (dict(tag="datafix", data_end="2026-09-30", end="2026-10-01", impact="floor"), False),  # one day after the cap
    (dict(tag="datafix", data_end="2026-09-30", end="2026-09-30", impact="floor", max_folds=3), False),
    (dict(tag="datafix", data_end="2026-09-30", score=True, train_years=3), False),
    (dict(tag="other", end="2017-12-31", impact="floor"), False),                         # tagged without --data-end: --end refused
    (dict(tag="chk", end="2017-12-31", impact="floor", mechanics_check=True), True),     # today's mechanics check unchanged
    (dict(end="2017-12-31", impact="floor", mechanics_check=True), True),
    (dict(tag="chkfix", data_end="2012-12-31", end="2012-12-31", score=True), True),     # LEAD's small real-data check command
])
def test_more_argument_rules(kw, ok):
    a = _args(**kw)
    if ok:
        run_m3.check_args(a)
    else:
        with pytest.raises(SystemExit):
            run_m3.check_args(a)


def test_cli_refuses_before_reading_any_data(monkeypatch):
    """main() must refuse a bad combination before trading_sessions() or any loader is touched."""
    monkeypatch.setattr(run_m3, "trading_sessions", lambda: pytest.fail("data read before the argument check"))
    monkeypatch.setattr("sys.argv", ["run_m3", "--score", "--horizon", "20", "--tag", "datafix"])
    with pytest.raises(SystemExit):
        run_m3.main()


# ------------------------------------------------------------------------------------------------ report
def test_datafix_header_without_approved_file_says_not_given():
    text = "\n".join(run_m3.datafix_lines("2026-09-30", None))
    assert "NOT GIVEN" in text and "2026-09-30" in text


def test_datafix_header_with_a_missing_approved_file_never_invents_a_hash(tmp_path):
    text = "\n".join(run_m3.datafix_lines("2026-09-30", tmp_path / "nope.json"))
    assert "sha256 NOT GIVEN" in text


def test_comparison_marks_a_cell_the_rerun_does_not_have(tmp_path):
    orig = pd.DataFrame([{"impact": "floor", "arm": a, "horizon": h, "judged": True, "go_all": False, "c1": True, "c2_fdr": 0.3,
                          "c3_worst_year_fdr": 0.4, "c4_publication_rate": 0.5, "c5_diff": np.nan}
                         for a in ("a", "b") for h in (20, 60)] +
                        [{"impact": "zero", "arm": "a", "horizon": 20, "judged": False, "go_all": False, "c1": True, "c2_fdr": 0.9,
                          "c3_worst_year_fdr": 0.9, "c4_publication_rate": 0.9, "c5_diff": 0.0}])
    f = tmp_path / "orig.csv"
    orig.to_csv(f, index=False)
    new = orig.iloc[[0]].assign(c2_fdr=0.25)
    lines = run_m3.comparison_lines(new, f)
    body = [l for l in lines if l.startswith("| a ") or l.startswith("| b ")]
    assert len(body) == 4                                                   # judged rows only; the zero-impact row is not listed
    assert any("0.300 / 0.250" in l for l in body)
    assert sum("not run" in l for l in body) == 3
    assert any("n/a / n/a" in l for l in body)                              # NaN stays n/a, never 0
    assert "0.900" not in "\n".join(lines)


def test_comparison_with_empty_rerun_table(tmp_path):
    orig = pd.DataFrame([{"impact": "floor", "arm": "a", "horizon": 20, "judged": True, "go_all": True, "c1": True, "c2_fdr": 0.3,
                          "c3_worst_year_fdr": 0.4, "c4_publication_rate": 0.5, "c5_diff": 0.01}])
    f = tmp_path / "orig.csv"
    orig.to_csv(f, index=False)
    lines = run_m3.comparison_lines(pd.DataFrame(), f)
    assert any("not run" in l for l in lines)


def test_comparison_without_original_table(tmp_path):
    lines = run_m3.comparison_lines(pd.DataFrame(), tmp_path / "missing.csv")
    assert any("not found" in l for l in lines)


# ================================================================================================ part B: count_row21_affected_trades
import json as _json

from scripts import count_row21_affected_trades as cat

B_SESSIONS = pd.bdate_range("2018-01-01", "2020-12-31")


def _b_log(rows, with_dates=True, h=5, arm="a"):
    out = []
    for sym, dec, pub, *ee in rows:
        i = B_SESSIONS.searchsorted(pd.Timestamp(dec), side="right")
        e, x = (pd.Timestamp(ee[0]), pd.Timestamp(ee[1])) if ee else (B_SESSIONS[i], B_SESSIONS[i + h - 1])
        r = {"decision_date": pd.Timestamp(dec), "symbol": sym, "horizon": h, "score": 0.5, "fill_status": "FILLED", "y_net": 0.02,
             "published": pub, "arm": arm}
        if with_dates:
            r.update(entry_date=e, label_end_date=x)
        out.append(r)
    return pd.DataFrame(out)


def _b_run(tmp_path, logs: dict, doc: dict, metas: dict | None = None):
    root = tmp_path / "processed"
    for rel, df in logs.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        df.to_parquet(root / rel)
    for rel, meta in (metas or {}).items():
        (root / rel).write_text(_json.dumps(meta))
    ap = tmp_path / "approved.json"
    ap.write_text(_json.dumps(doc))
    out = tmp_path / "out" / "affected.md"
    assert cat.main(["--approved", str(ap), "--out", str(out)], processed_dir=root, sessions=B_SESSIONS) == 0
    return pd.read_csv(out.with_suffix(".counts.csv")), pd.read_csv(out.with_suffix(".csv")), out.read_text(encoding="utf-8")


def _appr(sym, ex, factor=0.5):
    return {"symbol": sym, "ex_date": ex, "raw_subject": f"Split {ex}", "kind": "gain", "old": {"adjustment_factor": None},
            "new": {"adjustment_factor": factor}}


def _row(c, **kw):
    m = c
    for k, v in kw.items():
        m = m[m[k] == v]
    assert len(m) == 1, (kw, len(m))
    return m.iloc[0]


def test_b_entry_on_the_ex_date_is_spanning_and_flagged(tmp_path):
    ex = "2020-03-16"
    log = _b_log([("AAA", "2020-03-13", True, "2020-03-16", "2020-03-20")])
    c, t, _ = _b_run(tmp_path, {"m3/log_h5_floor_a.parquet": log}, {"approved": [_appr("AAA", ex)], "held": []})
    r = _row(c, milestone="M3", window="whole", list="approved")
    assert r.published_spanning_ex_date == 1 and r.published_spanning_entry_on_ex_date == 1
    assert r.published_before_ex_date == 1


def test_b_lookback_boundary_is_exactly_252_sessions(tmp_path):
    """Look-back = the 252 sessions ending at the decision date: an ex-date 251 sessions back is in, 252 back is out."""
    dec = B_SESSIONS[600]
    inside, outside = B_SESSIONS[600 - 251], B_SESSIONS[600 - 252]
    log = _b_log([("AAA", dec, True), ("BBB", dec, True)])
    doc = {"approved": [_appr("AAA", str(inside.date())), _appr("BBB", str(outside.date()))], "held": []}
    c, _, _ = _b_run(tmp_path, {"m3/log_h5_floor_a.parquet": log}, doc)
    assert _row(c, milestone="M3", window="whole", list="approved").published_lookback_contains_ex_date == 1


def test_b_two_ex_dates_csv_names_the_one_spanned(tmp_path):
    log = _b_log([("AAA", "2020-06-05", True)])                  # entry 06-08 .. exit 06-12
    doc = {"approved": [_appr("AAA", "2020-01-15", 0.5), _appr("AAA", "2020-06-10", 0.2)], "held": []}
    c, t, _ = _b_run(tmp_path, {"m3/log_h5_floor_a.parquet": log}, doc)
    assert len(t) == 1 and t.iloc[0]["ex_date"] == "2020-06-10" and t.iloc[0]["factor"] == pytest.approx(0.2)
    r = _row(c, milestone="M3", window="whole", list="approved")
    assert r.published_lookback_contains_ex_date == 1 and r.published_before_ex_date == 1   # 01-15 in the look-back; 06-10 after


def test_b_same_symbol_in_both_lists_counted_in_each_never_merged(tmp_path):
    log = _b_log([("AAA", "2020-03-10", True), ("AAA", "2020-06-05", True)])
    doc = {"approved": [_appr("AAA", "2020-03-16")],
           "held": [{"symbol": "AAA", "ex_date": "2020-06-10", "raw_subject": "x", "new_factor": 0.1, "check_combined": "no_price",
                     "no_price_reason": "r"}]}
    c, t, _ = _b_run(tmp_path, {"m3/log_h5_floor_a.parquet": log}, doc)
    assert _row(c, milestone="M3", window="whole", list="approved").published_spanning_ex_date == 1
    assert _row(c, milestone="M3", window="whole", list="held").published_spanning_ex_date == 1
    assert sorted(zip(t["list"], t["ex_date"])) == [("approved", "2020-03-16"), ("held", "2020-06-10")]


def test_b_cutoff_boundary_and_null_ex_date(tmp_path):
    lists = cat.load_lists(_write(tmp_path / "a.json", {
        "approved": [_appr("ON", "2026-09-29"), _appr("AFTER", "2026-09-30")],
        "held": [{"symbol": "NULL", "ex_date": None, "raw_subject": "x", "new_factor": None, "check_combined": "no_price",
                  "no_price_reason": "r"}]}))
    assert list(lists["approved"]["symbol"]) == ["ON"] and lists["held"].empty


def _write(p, doc):
    p.write_text(_json.dumps(doc))
    return p


def test_b_m2_variants_use_their_own_meta_file(tmp_path):
    log = _b_log([("AAA", "2019-06-07", True), ("AAA", "2020-03-10", True)], h=20)
    metas = {"m2/meta_h20_floor_atr.json": {"first_judged_week": "2020-01-03"},
             "m2/meta_h20_floor_hold.json": {"first_judged_week": "2019-01-04"}}
    c, _, _ = _b_run(tmp_path, {"m2/log_h20_floor_atr_a.parquet": log, "m2/log_h20_floor_hold_a.parquet": log},
                     {"approved": [_appr("AAA", "2020-03-16")], "held": []}, metas)
    assert _row(c, milestone="M2", arm="atr_a", window="judged", list="approved").published_total == 1
    assert _row(c, milestone="M2", arm="hold_a", window="judged", list="approved").published_total == 2


def test_b_m1_window_from_a_weekend_decision_date(tmp_path):
    """No recorded dates: entry = first session AFTER the decision date (a Saturday here), exit = h-1 sessions later."""
    log = _b_log([("AAA", "2020-03-07", True)], with_dates=False)     # Saturday -> entry Mon 03-09, exit Fri 03-13 (h=5)
    c1, _, _ = _b_run(tmp_path / "x", {"m1/log_h5_floor_ungated.parquet": log}, {"approved": [_appr("AAA", "2020-03-13")], "held": []})
    c2, _, _ = _b_run(tmp_path / "y", {"m1/log_h5_floor_ungated.parquet": log}, {"approved": [_appr("AAA", "2020-03-16")], "held": []})
    assert _row(c1, milestone="M1", window="whole", list="approved").published_spanning_ex_date == 1
    assert _row(c2, milestone="M1", window="whole", list="approved").published_spanning_ex_date == 0


def test_b_empty_log_and_stray_files(tmp_path):
    empty = _b_log([("AAA", "2020-03-10", True)]).iloc[0:0]
    logs = {"m3/log_h5_floor_a.parquet": empty, "m3/log_h5_floor_b.parquet.bak": _b_log([("AAA", "2020-03-10", True)])}
    c, t, text = _b_run(tmp_path, logs, {"approved": [_appr("AAA", "2020-03-16")], "held": []})
    assert set(c["arm"]) == {"a"} and (c["published_total"] == 0).all() and t.empty
    assert "M1: no saved logs" in text


def test_b_unpublished_rows_are_candidates_not_trades(tmp_path):
    log = _b_log([("AAA", "2020-03-10", False), ("AAA", "2020-03-11", False)])
    c, t, _ = _b_run(tmp_path, {"m3/log_h5_floor_a.parquet": log}, {"approved": [_appr("AAA", "2020-03-16")], "held": []})
    r = _row(c, milestone="M3", window="whole", list="approved")
    assert r.published_total == 0 and r.published_spanning_ex_date == 0 and r.candidate_rows_in_symbol == 2
    assert r.candidate_weeks_with_symbol == 2 and t.empty


# ================================================================================================ round 1 (8e92af0): --data-end keys
def test_r1_mechanics_and_untagged_names_never_carry_the_cap():
    assert run_m3.scored_name(20, True, "chk", "2020-06-30") == "scored_MECHANICS_b1hold_h20.parquet"
    assert run_m3.scored_name(20, False, "", "2020-06-30") == "scored_b1hold_h20.parquet"
    assert run_m3.scored_name(20, False, "datafix", "2026-09-30") == "scored_b1hold_h20_end2026-09-30.parquet"


def test_r1_cap_suffix_is_the_same_for_a_string_and_a_timestamp():
    a = run_m3._end_suffix("datafix", False, "2026-09-30")
    assert a == run_m3._end_suffix("datafix", False, pd.Timestamp("2026-09-30")) == "_end2026-09-30"


def test_r1_nested_caps_restore_the_outer_cap(tree):
    with run_m3.capped_bars("2020-12-31"):
        with run_m3.capped_bars("2020-06-30"):
            assert run_m3._ROUTE["data_end"] == pd.Timestamp("2020-06-30")
        assert run_m3._ROUTE["data_end"] == pd.Timestamp("2020-12-31")
    assert run_m3._ROUTE["data_end"] is None


def test_r1_isolated_label_dir_without_an_active_cap_differs_from_one_with_it(tree):
    run_m3.route_inputs("datafix", mechanics=False)
    bare = run_m3.hold_label_dir(20)
    with run_m3.capped_bars("2026-09-30"):
        capped = run_m3.hold_label_dir(20)
    assert capped.name == bare.name + "_end2026-09-30" and capped.parent == bare.parent


def test_r1_leak_flagged_scores_are_never_loaded(tree):
    """write_outputs prefixes LEAKFLAGGED_ to the keyed stem; the cell loads only the unprefixed keyed file."""
    out = tree / "m3_datafix"
    out.mkdir()
    pd.DataFrame({"decision_date": [pd.Timestamp("2020-03-06")], "symbol": ["A"], "score": [0.1]}).to_parquet(
        out / "scored_LEAKFLAGGED_b1hold_h20_end2026-09-30.parquet")          # the name run_baselines.write_outputs gives it
    with pytest.raises(SystemExit):
        run_m3.load_b1_scores(20, out, False, pd.Timestamp("2020-12-31"), "datafix", "2026-09-30")
