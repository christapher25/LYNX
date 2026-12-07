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
@pytest.mark.xfail(strict=True, reason="R21-5 finding 1: route_inputs sets run_m1.M1_DIR but run_m1b.liquidity_rank_frame's fallback scans "
                                       "run_m1b.M1_DIR (still data/processed/m1)")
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


@pytest.mark.xfail(strict=True, reason="R21-5 finding 2: the hold-label chunk key carries no --data-end, so a second run of the same tag "
                                       "with a later cap reuses the first run's unmatured chunk")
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
