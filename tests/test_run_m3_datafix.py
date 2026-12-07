"""R21-5 part A: a tagged (data-corrected) M3 run rebuilds every price-dependent input under data/processed/m3_<tag>/ and never reads or
writes m3/, m1b/, m1/, m2/ or baselines/; --data-end caps the calendar and the price bars; the tagged report has its own path and header.
Everything under tmp_path; heavy builders are stubbed (they record where they were pointed)."""
import hashlib
import json
from types import SimpleNamespace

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
        (root / d / "sentinel.txt").write_text(d)
    monkeypatch.setattr(config, "PROCESSED_DATA_DIR", root)
    monkeypatch.setattr(run_m3, "M3_DIR", root / "m3")
    monkeypatch.setattr(run_m1b, "M1B_DIR", root / "m1b")
    monkeypatch.setattr(run_m1, "M1_DIR", root / "m1")
    monkeypatch.setattr(run_m1b, "M1_DIR", root / "m1")
    monkeypatch.setattr(run_m1b, "FORCE", False)
    monkeypatch.setitem(run_m3._ROUTE, "tag", "")
    monkeypatch.setitem(run_m3._ROUTE, "mechanics", False)
    monkeypatch.setitem(run_m3._ROUTE, "data_end", None)
    return root


def snapshot(root):
    return {d: sorted(str(p.relative_to(root)) for p in (root / d).rglob("*")) for d in SHARED}


def _cands():
    d = pd.Timestamp("2020-03-06")
    return pd.DataFrame({"decision_date": [d, d], "symbol": ["AAA", "BBB"], "mom": 0.1, "score": 0.5, "univ_rank": 1,
                         "liquidity_rank": [1.0, 2.0], "gate_status": "PASS"})


def test_tagged_run_never_touches_the_shared_directories(tree, monkeypatch):
    """Fail-first: on the old code the candidates come from m1b/ and the hold labels go to m3/labels_hold."""
    seen = {"read": [], "label_dirs": [], "cand_dirs": [], "regime_dirs": []}
    real_read = run_m1b._read_or_none
    monkeypatch.setattr(run_m1b, "_read_or_none", lambda p, quiet=False: (seen["read"].append(str(p)), real_read(p, quiet))[1])
    monkeypatch.setattr(run_m1b, "_candidate_key", lambda dates, cliff: "k")
    monkeypatch.setattr(run_m1b, "build_candidates",
                        lambda dates, cliff: (seen["cand_dirs"].append((run_m1b.M1B_DIR, run_m1.M1_DIR)), _cands())[1])

    def fake_labels(cands, h, ks, kt, cache_dir, sessions, terminal):
        seen["label_dirs"].append(cache_dir)
        return cands[["symbol", "decision_date"]].assign(fill_status="FILLED", y_net=0.01, label_end_date=pd.Timestamp("2020-04-03"),
                                                         entry_date=pd.Timestamp("2020-03-09"))
    monkeypatch.setattr(run_m1b, "build_labels", fake_labels)
    monkeypatch.setattr(run_m1, "regime_posterior",
                        lambda *a, **k: (seen["regime_dirs"].append(run_m1.M1_DIR),
                                         pd.DataFrame({"p0": [0.3], "p1": [0.3], "p2": [0.4], "hmm_version": ["x"]},
                                                      index=pd.DatetimeIndex(["2020-03-06"])))[1])
    before = snapshot(tree)
    run_m3.route_inputs("datafix", mechanics=False)
    cands = run_m3.load_candidates(SESSIONS, tag="datafix", mechanics=False)
    run_m3.build_hold_labels(cands, 20, SESSIONS, {}, tag="datafix", mechanics=False)
    run_m1b.regime_posterior(20, 2015, 2020, pd.Timestamp("2020-12-31"))
    mine = tree / "m3_datafix"
    touched = seen["read"] + [str(p) for p in seen["label_dirs"]] + [str(a) for a, _ in seen["cand_dirs"]] \
        + [str(b) for _, b in seen["cand_dirs"]] + [str(p) for p in seen["regime_dirs"]]
    assert touched and all(str(mine) in p for p in touched), touched
    assert snapshot(tree) == before                                             # nothing written under the shared directories
    assert any((mine / "inputs").glob("candidates_cliff*_k.parquet"))


def test_untagged_routing_is_unchanged(tree, monkeypatch):
    called = []
    monkeypatch.setattr(run_m2, "load_candidates", lambda sessions: (called.append(run_m1b.M1B_DIR), _cands())[1])
    run_m1.M1_DIR = tree / "m1"
    run_m3.route_inputs("", mechanics=False)
    run_m3.load_candidates(SESSIONS)
    assert called == [tree / "m1b"] and run_m1.M1_DIR == tree / "m1"
    assert run_m3.hold_label_dir(20) == tree / "m3" / "labels_hold" / f"h20_cliff{run_m3.CLIFF}_hold_{run_m3.m3.hold_label_source_fp()}"
    assert run_m3.report_path("") == config.LOG_DIR / "m3_report.md"


def test_a_mechanics_check_keeps_todays_routing(tree, monkeypatch):
    called = []
    monkeypatch.setattr(run_m2, "load_candidates", lambda sessions: (called.append(run_m1b.M1B_DIR), _cands())[1])
    run_m3.route_inputs("chk", mechanics=True)
    run_m3.load_candidates(SESSIONS, tag="chk", mechanics=True)
    assert called == [tree / "m1b"]
    assert run_m3.hold_label_dir(20, tag="chk", mechanics=True).parent.parent == tree / "m3"


def _price_file(path, closes):
    dates = SESSIONS[:len(closes)]
    pd.DataFrame({"DATE": dates, "OPEN": closes, "HIGH": closes, "LOW": closes, "CLOSE": closes}).to_parquet(path)


def test_two_price_fixtures_never_share_labels(tree, monkeypatch, tmp_path):
    """Regression for the trap: the second run on different prices must not reuse the first run's label chunks."""
    adj, circ = tmp_path / "adjusted", tmp_path / "circuits"
    adj.mkdir(), circ.mkdir()
    monkeypatch.setattr(config, "ADJUSTED_PRICES_DIR", adj)
    monkeypatch.setattr(config, "CIRCUIT_FEATURES_DIR", circ)
    (circ / "AAA.parquet").write_bytes(b"x")

    def load(symbol):
        raw = pd.read_parquet(adj / f"{symbol}.parquet")
        idx = pd.DatetimeIndex(raw["DATE"])
        bars = pd.DataFrame({k: raw[c].to_numpy(float) for k, c in (("raw_open", "OPEN"), ("raw_high", "HIGH"), ("raw_low", "LOW"),
                                                                     ("raw_close", "CLOSE"), ("open", "OPEN"), ("high", "HIGH"),
                                                                     ("low", "LOW"), ("close", "CLOSE"))}, index=idx)
        return bars, pd.Series(1.0, index=idx), pd.DataFrame(columns=["date", "symbol", "side"]), set(idx)
    import scripts.report_nel_coverage as rnc
    monkeypatch.setattr(rnc, "load_symbol", load)
    cands = pd.DataFrame({"decision_date": [SESSIONS[10]], "symbol": ["AAA"], "liquidity_rank": [1.0]})
    _price_file(adj / "AAA.parquet", np.full(60, 100.0))
    first = run_m3.build_hold_labels(cands, 20, SESSIONS, {}, tag="datafix", mechanics=False)
    _price_file(adj / "AAA.parquet", np.r_[np.full(15, 100.0), np.full(45, 50.0)])         # the corrected prices differ
    second = run_m3.build_hold_labels(cands, 20, SESSIONS, {}, tag="datafix", mechanics=False)
    assert first["y_net"].iloc[0] != pytest.approx(second["y_net"].iloc[0])


def test_data_end_caps_the_calendar_and_the_bars(monkeypatch):
    monkeypatch.setattr(run_m3, "trading_sessions", lambda: list(SESSIONS.date))
    s = run_m3.capped_sessions("2020-06-30")
    assert s.max() == pd.Timestamp("2020-06-30") and s.min() == SESSIONS.min()
    assert run_m3.capped_sessions(None).max() == SESSIONS.max()
    import scripts.report_nel_coverage as rnc
    idx = SESSIONS
    full = (pd.DataFrame({"close": 1.0}, index=idx), pd.Series(1.0, index=idx),
            pd.DataFrame({"date": [idx[-1], idx[0]], "symbol": "A", "side": "UPPER"}), set(idx))
    monkeypatch.setattr(rnc, "load_symbol", lambda s: full)
    with run_m3.capped_bars("2020-06-30"):
        bars, atr, hits, cov = rnc.load_symbol("A")
    assert bars.index.max() == pd.Timestamp("2020-06-30") and atr.index.max() == pd.Timestamp("2020-06-30")
    assert list(hits["date"]) == [idx[0]] and max(cov) == pd.Timestamp("2020-06-30")
    assert rnc.load_symbol("A") is full                                         # restored after the block


def _args(**kw):
    base = dict(horizon=20, impact=None, tune=False, score=False, report=False, end=None, first_year=None, train_years=4, val_years=1,
                max_folds=None, n_boot=2000, force=False, mechanics_check=False, tag="", data_end=None, approved=None)
    base.update(kw)
    return SimpleNamespace(**base)


@pytest.mark.parametrize("kw, ok", [
    (dict(tag="datafix", data_end="2026-09-30", end="2026-09-30", score=True), True),
    (dict(tag="datafix", data_end="2026-09-30", impact="floor", end="2026-09-30"), True),
    (dict(tag="datafix", score=True), False),                                   # datafix needs --data-end
    (dict(data_end="2026-09-30", score=True), False),                           # --data-end needs a tag
    (dict(end="2026-09-30", impact="floor"), False),                            # untagged judged run: --end still refused
    (dict(tag="datafix", data_end="2026-09-30", end="2026-10-30", score=True), False),   # --end after --data-end
    (dict(tag="datafix", data_end="2026-09-30", tune=True), False),             # no re-tuning for the tag
    (dict(tag="datafix", data_end="2026-09-30", score=True, first_year=2012), False),    # the fold schedule stays fixed
])
def test_argument_rules(kw, ok):
    a = _args(**kw)
    if ok:
        run_m3.check_args(a)
    else:
        with pytest.raises(SystemExit):
            run_m3.check_args(a)


def test_end_is_respected_for_a_tagged_judged_run():
    run_m3.refuse_schedule_overrides(_args(tag="datafix", data_end="2026-09-30", end="2026-09-30"), "score")
    with pytest.raises(SystemExit):
        run_m3.refuse_schedule_overrides(_args(end="2026-09-30"), "score")


def test_tagged_report_path_header_and_comparison(tree, tmp_path, monkeypatch):
    approved = tmp_path / "approved.json"
    approved.write_text("{}")
    sha = hashlib.sha256(approved.read_bytes()).hexdigest()
    assert run_m3.report_path("datafix") == config.LOG_DIR / "m3_report_datafix.md"
    orig = pd.DataFrame([{"impact": "floor", "arm": "a", "horizon": 20, "judged": True, "go_all": False, "c1": True, "c2": True,
                          "c2_fdr": 0.30, "c3": True, "c3_worst_year_fdr": 0.45, "c4": True, "c4_publication_rate": 0.4, "c5": False,
                          "c5_diff": -0.001, "c5_ci_lo": -0.01, "c5_ci_hi": 0.008}])
    orig.to_csv(tree / "m3" / "m3_go_table.csv", index=False)
    text = run_m3.report("datafix", 10, invariants=(True, "ok"), data_end="2026-09-30", approved=approved)
    assert text.splitlines()[0].startswith("# M3 report")
    head = text[:2500]
    assert "DATA-CORRECTED RE-RUN (row 21)" in head and "docs/vanta/M3_PREREG.md, unchanged" in head
    assert "not re-tuned" in head and "2026-09-30" in head and sha in head and str(approved) in head
    assert "297 owner-approved corporate-action corrections" in head and "44 proposed corrections were held" in head
    assert "Data end (calendar and price bars capped): 2026-09-30" in head
    assert "## Original vs data-corrected (judged cells)" in text and "0.300" in text          # the original number is shown
    assert (tree / "m3").joinpath("m3_go_table.csv").read_text().startswith("impact")          # read-only on the original


def test_untagged_report_has_no_datafix_block(tree):
    text = run_m3.report("", 10, invariants=(True, "ok"))
    assert "DATA-CORRECTED" not in text and "Original vs data-corrected" not in text


# ================================================================================================ Round 1 (2026-12-07)
def test_r1_isolated_run_points_run_m1b_own_m1_dir_at_its_inputs(tree):
    d = run_m3.route_inputs("datafix", mechanics=False)
    assert run_m1b.M1_DIR == d and run_m1.M1_DIR == d and run_m1b.M1B_DIR == d
    assert d == tree / "m3_datafix" / "inputs"


def test_r1_untagged_after_isolated_points_back_at_the_shared_m1(tree):
    run_m3.route_inputs("datafix", mechanics=False)
    run_m3.route_inputs("", mechanics=False)
    assert run_m1b.M1_DIR == tree / "m1" and run_m1b.M1B_DIR == tree / "m1b"


def _hold_fp():
    return run_m3.m3.hold_label_source_fp()


def test_r1_hold_label_dir_carries_the_active_cap_for_an_isolated_run(tree):
    base = tree / "m3_datafix" / "labels_hold"
    with run_m3.capped_bars("2026-09-30"):
        a = run_m3.hold_label_dir(20, tag="datafix", mechanics=False)
    with run_m3.capped_bars("2026-06-30"):
        b = run_m3.hold_label_dir(20, tag="datafix", mechanics=False)
    assert a == base / f"h20_cliff{run_m3.CLIFF}_hold_{_hold_fp()}_end2026-09-30"
    assert b == base / f"h20_cliff{run_m3.CLIFF}_hold_{_hold_fp()}_end2026-06-30"
    assert run_m3._ROUTE["data_end"] is None                                  # restored when the cap ends


def test_r1_untagged_hold_label_key_ignores_the_cap(tree):
    with run_m3.capped_bars("2026-09-30"):
        assert run_m3.hold_label_dir(20, tag="", mechanics=False) ==             tree / "m3" / "labels_hold" / f"h20_cliff{run_m3.CLIFF}_hold_{_hold_fp()}"


def test_r1_cap_key_is_restored_after_an_exception(tree):
    with pytest.raises(RuntimeError):
        with run_m3.capped_bars("2026-09-30"):
            raise RuntimeError("x")
    assert run_m3._ROUTE["data_end"] is None


def test_r1_scored_name_carries_data_end_only_for_an_isolated_run():
    assert run_m3.scored_name(20, False) == "scored_b1hold_h20.parquet"
    assert run_m3.scored_name(20, True) == "scored_MECHANICS_b1hold_h20.parquet"
    assert run_m3.scored_name(20, False, tag="datafix", data_end="2026-09-30") == "scored_b1hold_h20_end2026-09-30.parquet"
    assert run_m3.scored_name(20, True, tag="chk", data_end=None) == "scored_MECHANICS_b1hold_h20.parquet"


class _Proceeded(Exception):
    pass


def _score_args(**kw):
    base = dict(horizon=20, impact=None, tune=False, score=True, report=False, end=None, first_year=None, train_years=4, val_years=1,
                max_folds=None, n_boot=2000, force=False, mechanics_check=False, tag="datafix", data_end="2026-09-30", approved=None)
    base.update(kw)
    return SimpleNamespace(**base)


@pytest.fixture
def score_probe(tree, monkeypatch):
    monkeypatch.setattr(run_m3.m3, "require_tuned_hold_params", lambda h, mech: None)
    monkeypatch.setattr(run_m3, "capped_sessions", lambda data_end=None: (_ for _ in ()).throw(_Proceeded()))
    return tree / "m3_datafix"


def test_r1_score_skip_needs_the_same_data_end(score_probe):
    score_probe.mkdir(parents=True, exist_ok=True)
    (score_probe / "scored_b1hold_h20_end2026-06-30.parquet").write_bytes(b"")
    with pytest.raises(_Proceeded):                                           # another cap's file is not reused
        run_m3.run_score(20, _score_args())
    (score_probe / "scored_b1hold_h20_end2026-09-30.parquet").write_bytes(b"")
    run_m3.run_score(20, _score_args())                                       # same cap: skipped


def test_r1_untagged_score_skip_is_unchanged(tree, monkeypatch):
    monkeypatch.setattr(run_m3.m3, "require_tuned_hold_params", lambda h, mech: None)
    monkeypatch.setattr(run_m3, "capped_sessions", lambda data_end=None: (_ for _ in ()).throw(_Proceeded()))
    (tree / "m3" / "scored_b1hold_h20.parquet").write_bytes(b"")
    run_m3.run_score(20, _score_args(tag="", data_end=None))


def test_r1_cell_reads_the_scored_file_of_its_own_cap(tree):
    out = tree / "m3_datafix"
    out.mkdir()
    pd.DataFrame({"decision_date": [SESSIONS[0]], "symbol": ["A"], "score": [1.0]}).to_parquet(out / "scored_b1hold_h20_end2026-09-30.parquet")
    got = run_m3.load_b1_scores(20, out, False, SESSIONS[-1], tag="datafix", data_end="2026-09-30")
    assert list(got["symbol"]) == ["A"]
    with pytest.raises(SystemExit):
        run_m3.load_b1_scores(20, out, False, SESSIONS[-1], tag="datafix", data_end="2026-06-30")


def test_r1_datafix_text_does_not_claim_only_the_297(tmp_path):
    text = " ".join(run_m3.datafix_lines("2026-09-30", None))
    assert "only in the input data" not in text
    assert "Differs from logs/m3_report.md in the input data: mainly 297 owner-approved" in text
    for needle in ("2026-11-11", "AASTHA", "112 dividends", "2026-09-28", "2026-09-29", "1,343", "after 2026-09-29"):
        assert needle in text, needle


def test_r1_report_reads_the_fold_report_of_its_own_cap(tree):
    out = tree / "m3_datafix"
    out.mkdir()
    (out / "fold_report_b1hold_h20_end2026-09-30.json").write_text(json.dumps([{
        "fold_id": 7, "test_start": "2020-01-01", "test_end": "2020-12-31", "rank_ic": 0.0123, "n_ic_dates": 50, "net_per_signal": 0.001,
        "n_published": 1, "n_filled": 1, "n_no_fill": 0, "n_no_data": 0}]))
    text = run_m3.report("datafix", 10, invariants=(True, "ok"), data_end="2026-09-30", approved=None)
    assert "fold 7 test 2020-01-01" in text


def test_r1_item6_header_says_terminal_values_are_not_capped():
    text = " ".join(run_m3.datafix_lines("2026-09-30", None))
    assert "terminal values are not capped at --data-end" in text
    assert "newest universe snapshot" in text and "delisted between 2026-09-30 and the refresh" in text
