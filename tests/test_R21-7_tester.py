"""TESTER edge cases for R21-7 (the NOT PRE-REGISTERED nofutoi diagnostic in scripts/run_m3.py). tmp_path only; heavy steps stubbed."""
import json

import numpy as np
import pandas as pd
import pytest

import config
from scripts import run_m3
from tests.test_run_m3_nofutoi import ALL_COLS, SESSIONS, _args, _go, tree  # noqa: F401  (tree is a fixture)


def _acts(ca, sym, ex, f):
    pd.DataFrame({"ex_date": ex, "adjustment_factor": f}).to_parquet(ca / f"{sym}.parquet")


def _panel(rows):
    return pd.DataFrame(rows, columns=["decision_date", "symbol", "fut_oi"]).assign(decision_date=lambda d: pd.to_datetime(d["decision_date"]))


# ---------------------------------------------------------------------------------------------------------------- scaled share
def test_action_on_the_decision_date_does_not_count(tmp_path):
    """Backward adjustment scales rows strictly before the ex-date: a decision on the ex-date itself is not scaled by it."""
    _acts(tmp_path, "AAA", pd.to_datetime(["2020-06-01"]), [0.5])
    got = run_m3.fut_oi_scaling(_panel([("2020-06-01", "AAA", 1.0), ("2020-05-29", "AAA", 1.0)]), tmp_path)
    assert got["n_scaled"] == 1


def test_an_earlier_and_a_later_action_still_count(tmp_path):
    """Any later action scales the row, also when an earlier one exists (not only rows before the first action)."""
    _acts(tmp_path, "AAA", pd.to_datetime(["2019-01-01", "2021-01-01"]), [0.2, 0.5])
    got = run_m3.fut_oi_scaling(_panel([("2020-03-06", "AAA", 1.0), ("2021-02-05", "AAA", 1.0), ("2018-06-01", "AAA", 1.0)]), tmp_path)
    assert got["n_scaled"] == 2 and got["n_with_fut_oi"] == 3


def test_factor_one_and_missing_factor_do_not_count_whatever_their_dtype(tmp_path):
    pd.DataFrame({"ex_date": pd.to_datetime(["2021-01-01", "2021-01-01", "2021-01-01"]),
                  "adjustment_factor": pd.array(["1", None, "1.0"], dtype="object")}).to_parquet(tmp_path / "AAA.parquet")
    pd.DataFrame({"ex_date": pd.to_datetime(["2021-01-01"]), "adjustment_factor": pd.array(["0.5"], dtype="object")}).to_parquet(
        tmp_path / "BBB.parquet")
    got = run_m3.fut_oi_scaling(_panel([("2020-03-06", "AAA", 1.0), ("2020-03-06", "BBB", 1.0)]), tmp_path)
    assert got["n_scaled"] == 1                                                     # BBB only: a factor stored as text still counts


def test_undated_factor_row_is_ignored(tmp_path):
    _acts(tmp_path, "AAA", pd.to_datetime([None, "2019-01-01"]), [0.5, 0.5])
    got = run_m3.fut_oi_scaling(_panel([("2020-03-06", "AAA", 1.0)]), tmp_path)
    assert got["n_scaled"] == 0


def test_no_fut_oi_values_gives_nan_shares_without_error(tmp_path):
    _acts(tmp_path, "AAA", pd.to_datetime(["2021-01-01"]), [0.5])
    got = run_m3.fut_oi_scaling(_panel([("2020-03-06", "AAA", np.nan)]), tmp_path)
    assert got["n_with_fut_oi"] == 0 and got["n_scaled"] == 0 and np.isnan(got["share_of_rows_with_fut_oi"])
    assert got["share_of_all_rows"] == 0.0


def test_scaling_is_read_only_on_the_actions_dir(tmp_path):
    _acts(tmp_path, "AAA", pd.to_datetime(["2021-01-01"]), [0.5])
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    run_m3.fut_oi_scaling(_panel([("2020-03-06", "AAA", 1.0)]), tmp_path)
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before


# ---------------------------------------------------------------------------------------------------------------- the feature list
def test_model_columns_keeps_order_and_does_not_touch_its_input():
    cols = list(ALL_COLS)
    got = run_m3.model_columns(cols, "nofutoi")
    assert cols == ALL_COLS
    assert got == [c for c in ALL_COLS if c != "fut_oi"]


def test_datafix_and_untagged_accept_a_panel_without_fut_oi():
    """Only nofutoi refuses a panel without fut_oi; the other runs are as before."""
    cols = [c for c in ALL_COLS if c != "fut_oi"]
    assert run_m3.model_columns(cols, "datafix") == cols and run_m3.model_columns(cols, "") == cols


class _Stop(Exception):
    pass


def _probe_fit_and_score(monkeypatch, tree, tag, data_end):
    """run_score up to scoring: both the fit and the score functions must get the same column list."""
    monkeypatch.setattr(run_m3.m3, "require_tuned_hold_params", lambda h, mech: None)
    monkeypatch.setattr(run_m3, "capped_sessions", lambda data_end=None: SESSIONS)
    d = pd.Timestamp("2020-03-06")
    df = pd.DataFrame({"decision_date": [d, d], "symbol": ["AAA", "BBB"], "label_end_date": d, "y_net": 0.0, "fill_status": "FILLED",
                       "liquidity_rank": [1.0, 2.0]})
    monkeypatch.setattr(run_m3, "load_candidates", lambda sessions: df)
    monkeypatch.setattr(run_m3, "build_hold_labels", lambda cands, h, sessions, terminal: df)
    monkeypatch.setattr(run_m3, "load_terminal_values", lambda: {})
    monkeypatch.setattr(run_m3, "_apply_impact", lambda x, impact: x)
    monkeypatch.setattr(run_m3, "_make_folds", lambda *a: [type("F", (), {"test_start": d, "embargo": 4})()])
    panel = df[["decision_date", "symbol"]].assign(**{c: 1.0 for c in ALL_COLS})
    monkeypatch.setattr(run_m3, "feature_panel", lambda *a, **k: (panel, list(ALL_COLS)))
    monkeypatch.setattr(config, "CORPORATE_ACTIONS_DIR", tree / "no-actions")
    seen = {}
    monkeypatch.setattr(run_m3.bl, "make_fit_fn", lambda p, cols, *a, **k: seen.setdefault("fit", list(cols)))

    def score(p, cols, *a, **k):
        seen["score"] = list(cols)
        raise _Stop()
    monkeypatch.setattr(run_m3.bl, "make_score_fn", score)
    with pytest.raises(_Stop):
        run_m3.run_score(20, _args(score=True, tag=tag, data_end=data_end))
    return seen


def test_nofutoi_scores_on_the_same_columns_it_fits(tree, monkeypatch):
    seen = _probe_fit_and_score(monkeypatch, tree, "nofutoi", "2026-09-30")
    assert seen["fit"] == seen["score"] == [c for c in ALL_COLS if c != "fut_oi"]


@pytest.mark.parametrize("tag, data_end", [("", None), ("datafix", "2026-09-30")])
def test_untagged_and_datafix_score_on_every_column(tree, monkeypatch, tag, data_end):
    seen = _probe_fit_and_score(monkeypatch, tree, tag, data_end)
    assert seen["fit"] == seen["score"] == ALL_COLS


# ---------------------------------------------------------------------------------------------------------------- the report
def test_three_way_matches_each_cell_by_arm_horizon_and_impact(tmp_path):
    orig = tmp_path / "orig.csv"
    fix = tmp_path / "fix.csv"
    pd.DataFrame([_go(0.301, arm="a"), _go(0.302, arm="b"), _go(0.303, arm="a", h=60), _go(0.304, arm="a", impact="zero", judged=False)]
                 ).to_csv(orig, index=False)
    pd.DataFrame([_go(0.401, arm="a"), _go(0.402, arm="b"), _go(0.403, arm="a", h=60)]).to_csv(fix, index=False)
    tbl = pd.DataFrame([_go(0.501, arm="a"), _go(0.502, arm="b", go=True), _go(0.504, arm="a", impact="zero", judged=False)])
    text = "\n".join(run_m3.three_way_lines(tbl, orig, fix))
    assert "| a | 20 | floor | judged | 0.301 / 0.401 / 0.501 |" in text
    assert "| b | 20 | floor | judged | 0.302 / 0.402 / 0.502 |" in text
    assert "| a | 60 | floor | judged | 0.303 / 0.403 / not run |" in text
    assert "| a | 20 | zero | NOT JUDGED | 0.304 / not run / 0.504 |" in text
    rows = [l for l in text.splitlines() if l.startswith("| b | 20 | floor")]
    assert rows and rows[0].endswith(f"| {run_m3._tf(False)} / {run_m3._tf(False)} / {run_m3._tf(True)} |"), rows


def test_three_way_reads_and_never_writes_the_other_tables(tmp_path):
    orig, fix = tmp_path / "orig.csv", tmp_path / "fix.csv"
    pd.DataFrame([_go(0.301)]).to_csv(orig, index=False)
    pd.DataFrame([_go(0.401)]).to_csv(fix, index=False)
    b = (orig.read_bytes(), fix.read_bytes())
    run_m3.three_way_lines(pd.DataFrame([_go(0.501)]), orig, fix)
    assert (orig.read_bytes(), fix.read_bytes()) == b


def test_importance_is_listed_when_a_fold_report_holds_it(tmp_path):
    d = tmp_path / "m3_datafix"
    d.mkdir()
    (d / "fold_report_b1hold_h20_end2026-09-30.json").write_text(json.dumps(
        [{"fold_id": 0, "feature_importance_fut_oi": 12.5}, {"fold_id": 1, "rank_ic": 0.01}]))
    text = "\n".join(run_m3.nofutoi_extra_lines(tmp_path / "out", "2026-09-30", [d]))
    assert "m3_datafix/fold_report_b1hold_h20_end2026-09-30.json fold 0: feature_importance_fut_oi 12.5" in text
    assert "fold 1" not in text and "Not available" not in text


def test_scaling_line_per_horizon_says_when_a_score_was_not_run(tmp_path):
    out = tmp_path / "m3_nofutoi"
    out.mkdir()
    (out / "fut_oi_scaling_b1hold_h60_end2026-09-30.json").write_text(json.dumps(
        {"n_rows": 10, "n_with_fut_oi": 4, "n_scaled": 1, "share_of_rows_with_fut_oi": 0.25, "share_of_all_rows": 0.1}))
    text = "\n".join(run_m3.nofutoi_extra_lines(out, "2026-09-30", []))
    assert "h=60: 1 of 4 candidate rows with a fut_oi value (0.250)" in text
    assert "h=5:" in text and "h=20:" in text and text.count("not found (score not run)") == 2


def test_nofutoi_report_is_written_only_to_its_own_path(tree):
    assert run_m3.report_path("nofutoi") != run_m3.report_path("datafix") != run_m3.report_path("")
    assert run_m3.report_path("nofutoi").name == "m3_report_nofutoi.md"


@pytest.mark.xfail(strict=True, reason="R21-7 LOW: an action dated after the last price date (SPAL, KAPSTON ex 2026-12-10) is not applied "
                                       "to adjusted prices after R20-13, so it scales no fut_oi; fut_oi_scaling still counts it")
def test_an_action_not_yet_reached_does_not_count(tmp_path):
    _acts(tmp_path, "AAA", pd.to_datetime(["2099-01-01"]), [0.2])
    got = run_m3.fut_oi_scaling(_panel([("2020-03-06", "AAA", 1.0)]), tmp_path)
    assert got["n_scaled"] == 0
