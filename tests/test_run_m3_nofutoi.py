"""R21-7: the NOT PRE-REGISTERED `nofutoi` diagnostic. Same as the datafix re-run except that the raw fut_oi level is left out of the
model's feature list (the three fut_oi ratio columns stay). Untagged and datafix runs are unchanged. Everything under tmp_path; the heavy
steps are stubbed."""
import hashlib
import inspect
import json
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

import config
from scripts import run_m1, run_m1b, run_m3

SESSIONS = pd.bdate_range("2019-01-01", "2020-12-31")
SHARED = ("m3", "m1b", "m1", "m2", "baselines")
ALL_COLS = ["mom_20d", "fut_oi", "fut_oi_chg_1d", "fut_oi_chg_5d", "fut_oi_ratio_20d", "delivery_pct", "rsi_14"]


@pytest.fixture
def tree(tmp_path, monkeypatch):
    root = tmp_path / "processed"
    for d in SHARED:
        (root / d).mkdir(parents=True)
    monkeypatch.setattr(config, "PROCESSED_DATA_DIR", root)
    monkeypatch.setattr(config, "LOG_DIR", tmp_path / "logs")
    monkeypatch.setattr(run_m3, "M3_DIR", root / "m3")
    monkeypatch.setattr(run_m1b, "M1B_DIR", root / "m1b")
    monkeypatch.setattr(run_m1, "M1_DIR", root / "m1")
    monkeypatch.setattr(run_m1b, "M1_DIR", root / "m1")
    monkeypatch.setattr(run_m1b, "FORCE", False)
    monkeypatch.setitem(run_m3._ROUTE, "tag", "")
    monkeypatch.setitem(run_m3._ROUTE, "mechanics", False)
    monkeypatch.setitem(run_m3._ROUTE, "data_end", None)
    return root


def _args(**kw):
    base = dict(horizon=20, impact=None, tune=False, score=False, report=False, end=None, first_year=None, train_years=4, val_years=1,
                max_folds=None, n_boot=2000, force=False, mechanics_check=False, tag="nofutoi", data_end="2026-09-30", approved=None)
    base.update(kw)
    return SimpleNamespace(**base)


# ---------------------------------------------------------------------------------------------------------------- the feature list
def test_exactly_one_column_is_dropped_and_the_three_ratio_columns_stay():
    got = run_m3.model_columns(ALL_COLS, "nofutoi")
    assert set(ALL_COLS) - set(got) == {"fut_oi"} and len(got) == len(ALL_COLS) - 1
    for c in ("fut_oi_chg_1d", "fut_oi_chg_5d", "fut_oi_ratio_20d"):
        assert c in got
    assert got == [c for c in ALL_COLS if c != "fut_oi"]                    # order kept


@pytest.mark.parametrize("tag", ["", "datafix", "chk"])
def test_untagged_datafix_and_other_tags_keep_every_column(tag):
    assert run_m3.model_columns(ALL_COLS, tag) == ALL_COLS


def test_a_panel_without_fut_oi_is_refused_for_nofutoi():
    with pytest.raises(SystemExit):
        run_m3.model_columns([c for c in ALL_COLS if c != "fut_oi"], "nofutoi")


class _Captured(Exception):
    pass


def _score_probe(monkeypatch, tree, tag, data_end):
    """Stub run_score up to the model fit and capture the feature columns the model is given."""
    monkeypatch.setattr(run_m3.m3, "require_tuned_hold_params", lambda h, mech: None)
    monkeypatch.setattr(run_m3, "capped_sessions", lambda data_end=None: SESSIONS)
    d = pd.Timestamp("2020-03-06")
    df = pd.DataFrame({"decision_date": [d, d], "symbol": ["AAA", "BBB"], "label_end_date": d, "y_net": 0.0, "fill_status": "FILLED",
                       "liquidity_rank": [1.0, 2.0]})
    monkeypatch.setattr(run_m3, "load_candidates", lambda sessions: df)
    monkeypatch.setattr(run_m3, "build_hold_labels", lambda cands, h, sessions, terminal: df)
    monkeypatch.setattr(run_m3, "load_terminal_values", lambda: {})
    monkeypatch.setattr(run_m3, "_apply_impact", lambda x, impact: x)
    monkeypatch.setattr(run_m3, "_make_folds", lambda *a: [SimpleNamespace(test_start=d, embargo=4)])
    panel = df[["decision_date", "symbol"]].assign(**{c: 1.0 for c in ALL_COLS})
    monkeypatch.setattr(run_m3, "feature_panel", lambda *a, **k: (panel, list(ALL_COLS)))
    monkeypatch.setattr(config, "CORPORATE_ACTIONS_DIR", tree / "no-actions")
    seen = {}

    def fit(p, cols, *a, **k):
        seen["fit"] = list(cols)
        raise _Captured()
    monkeypatch.setattr(run_m3.bl, "make_fit_fn", fit)
    with pytest.raises(_Captured):
        run_m3.run_score(20, _args(score=True, tag=tag, data_end=data_end))
    return seen["fit"]


def test_nofutoi_score_fits_without_fut_oi(tree, monkeypatch):
    cols = _score_probe(monkeypatch, tree, "nofutoi", "2026-09-30")
    assert "fut_oi" not in cols and {"fut_oi_chg_1d", "fut_oi_chg_5d", "fut_oi_ratio_20d"} <= set(cols)
    assert json.loads((tree / "m3_nofutoi" / "fut_oi_scaling_b1hold_h20_end2026-09-30.json").read_text())["n_rows"] == 2


@pytest.mark.parametrize("tag, data_end", [("", None), ("datafix", "2026-09-30")])
def test_untagged_and_datafix_score_fit_every_column(tree, monkeypatch, tag, data_end):
    assert _score_probe(monkeypatch, tree, tag, data_end) == ALL_COLS
    assert not list(tree.rglob("fut_oi_scaling_*.json"))


# ---------------------------------------------------------------------------------------------------------------- paths and rules
def test_path_isolation(tree):
    assert run_m3.out_dir_for("nofutoi") == tree / "m3_nofutoi"
    assert run_m3.isolated("nofutoi", False)
    assert run_m3.scored_name(20, False, "nofutoi", "2026-09-30") == "scored_b1hold_h20_end2026-09-30.parquet"
    assert run_m3.route_inputs("nofutoi", False) == tree / "m3_nofutoi" / "inputs"
    assert run_m1b.M1B_DIR == run_m1.M1_DIR == run_m1b.M1_DIR == tree / "m3_nofutoi" / "inputs"
    assert run_m3.report_path("nofutoi") == config.LOG_DIR / "m3_report_nofutoi.md"
    with run_m3.capped_bars(None):
        pass
    assert run_m3.hold_label_dir(20, "nofutoi", False).parent == tree / "m3_nofutoi" / "labels_hold"


def test_untagged_and_datafix_paths_are_unchanged(tree):
    assert run_m3.out_dir_for("") == tree / "m3" and run_m3.out_dir_for("datafix") == tree / "m3_datafix"
    assert run_m3.scored_name(20, False, "", None) == "scored_b1hold_h20.parquet"
    assert run_m3.scored_name(20, False, "datafix", "2026-09-30") == "scored_b1hold_h20_end2026-09-30.parquet"
    assert run_m3.report_path("") == run_m3.REPORT_PATH and run_m3.report_path("datafix") == config.LOG_DIR / "m3_report_datafix.md"
    assert run_m3.hold_label_dir(20, "", False).parent == run_m3.M3_DIR / "labels_hold"


def test_feature_cache_key_code_is_unchanged():
    """The panel cache key and builder are byte-identical to main d0113c3, so untagged and datafix caches stay valid."""
    src = inspect.getsource(run_m3._features_key) + inspect.getsource(run_m3.feature_panel)
    assert hashlib.sha256(src.encode()).hexdigest() == FEATURE_CACHE_CODE_SHA256


@pytest.mark.parametrize("kw, ok", [
    (dict(score=True), True),
    (dict(score=True, end="2026-09-30"), True),
    (dict(impact="floor"), True),
    (dict(score=True, data_end=None), False),                    # --data-end required, as for datafix
    (dict(tune=True), False),                                    # no re-tuning
    (dict(score=True, end="2026-10-30"), False),                 # --end after --data-end
    (dict(score=True, first_year=2012), False),                  # the fold schedule stays fixed
])
def test_argument_rules(kw, ok):
    a = _args(**kw)
    if ok:
        run_m3.check_args(a)
    else:
        with pytest.raises(SystemExit):
            run_m3.check_args(a)


# ---------------------------------------------------------------------------------------------------------------- scaled share
def test_fut_oi_scaling_counts_rows_scaled_by_an_action_after_the_decision_date(tmp_path):
    ca = tmp_path / "ca"
    ca.mkdir()
    pd.DataFrame({"ex_date": pd.to_datetime(["2020-06-01", "2019-01-01"]), "adjustment_factor": [0.5, 0.2]}).to_parquet(ca / "AAA.parquet")
    pd.DataFrame({"ex_date": pd.to_datetime(["2020-06-01"]), "adjustment_factor": [np.nan]}).to_parquet(ca / "BBB.parquet")   # no factor
    pd.DataFrame({"ex_date": pd.to_datetime(["2020-06-01"]), "adjustment_factor": [1.0]}).to_parquet(ca / "DDD.parquet")      # factor 1
    d1, d2 = pd.Timestamp("2020-03-06"), pd.Timestamp("2020-06-05")
    panel = pd.DataFrame({"decision_date": [d1, d2, d1, d1, d1, d1], "symbol": ["AAA", "AAA", "BBB", "CCC", "DDD", "AAA"],
                          "fut_oi": [1.0, 1.0, 1.0, 1.0, 1.0, np.nan]})
    got = run_m3.fut_oi_scaling(panel, ca)
    assert got["n_rows"] == 6 and got["n_with_fut_oi"] == 5 and got["n_scaled"] == 1       # AAA at d1 only (ex 2020-06-01 > d1)
    assert got["share_of_rows_with_fut_oi"] == pytest.approx(1 / 5) and got["share_of_all_rows"] == pytest.approx(1 / 6)


# ---------------------------------------------------------------------------------------------------------------- the report
def _go(fdr, go=False, judged=True, impact="floor", h=20, arm="a"):
    return {"impact": impact, "arm": arm, "horizon": h, "judged": judged, "go_all": go, "c1": True, "c2": True, "c2_fdr": fdr, "c3": True,
            "c3_worst_year_fdr": 0.45, "c4": True, "c4_publication_rate": 0.4, "c5": False, "c5_diff": -0.001, "c5_ci_lo": -0.01,
            "c5_ci_hi": 0.008}


def test_report_label_wording_and_three_columns(tree):
    pd.DataFrame([_go(0.301), _go(0.211, judged=False, impact="zero")]).to_csv(tree / "m3" / "m3_go_table.csv", index=False)
    (tree / "m3_datafix").mkdir()
    pd.DataFrame([_go(0.322)]).to_csv(tree / "m3_datafix" / "m3_go_table.csv", index=False)
    out = tree / "m3_nofutoi"
    out.mkdir()
    (out / "fut_oi_scaling_b1hold_h20_end2026-09-30.json").write_text(json.dumps(
        {"n_rows": 100, "n_with_fut_oi": 80, "n_scaled": 8, "share_of_rows_with_fut_oi": 0.1, "share_of_all_rows": 0.08}))
    orig_bytes = (tree / "m3" / "m3_go_table.csv").read_bytes()
    text = run_m3.report("nofutoi", 10, invariants=(True, "ok"), data_end="2026-09-30", approved=None)
    assert text.splitlines()[0] == "# NOT PRE-REGISTERED: diagnostic only, changes no verdict"
    head = text[:4000]
    assert "fut_oi" in head and "fut_oi_chg_1d, fut_oi_chg_5d and fut_oi_ratio_20d stay" in head
    assert "docs/vanta/M3_PREREG.md is unchanged" in head
    assert "## Original, datafix and nofutoi (NOT PRE-REGISTERED)" in text
    assert "| arm | h | impact | judged | c2 FDR original / datafix / nofutoi |" in text
    assert "0.301 / 0.322 / " in text                                       # the three columns, original and datafix read back
    assert "0.211 / not run / " in text                                     # a cell the datafix run does not have
    assert "datafix against nofutoi is the clean comparison (same data, one column removed)" in text
    assert "original against nofutoi also contains the data corrections" in text
    assert "removes its legitimate information together with the leak" in text and "only loosely" in text
    assert "h=20: 8 of 80 candidate rows with a fut_oi value (0.100)" in text
    assert "feature importance" in text and "not stored" in text
    assert (tree / "m3" / "m3_go_table.csv").read_bytes() == orig_bytes      # the original table is only read


def test_report_says_when_the_datafix_table_is_missing(tree):
    pd.DataFrame([_go(0.301)]).to_csv(tree / "m3" / "m3_go_table.csv", index=False)
    text = run_m3.report("nofutoi", 10, invariants=(True, "ok"), data_end="2026-09-30", approved=None)
    assert "m3_datafix" in text and "not found" in text


def test_untagged_and_datafix_reports_have_no_nofutoi_wording(tree):
    for tag in ("", "datafix"):
        text = run_m3.report(tag, 10, invariants=(True, "ok"), data_end="2026-09-30" if tag else None, approved=None)
        assert "NOT PRE-REGISTERED" not in text and "nofutoi" not in text


def test_prereg_and_original_report_are_not_touched_by_the_module():
    src = inspect.getsource(run_m3)
    assert "M3_PREREG.md\").write" not in src and "REPORT_PATH.write" not in src


# computed from main d0113c3's run_m3._features_key and run_m3.feature_panel
FEATURE_CACHE_CODE_SHA256 = "78af494ecf483afc3af449a7d91a76601aba2fc7dfd822549c1d3ec5707be5da"
