"""TESTER edge cases for R21-6 (refresh 'recovered' vs 'vanished'; plain-stem symbols and null-typed column types in the reparse apply;
paper log refuses stale adjusted prices). Everything under tmp_path; the real paper log is never read or written."""
from datetime import date

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from data import ingest_corporate_actions as ing
from scripts import apply_corp_action_reparse as rep
from tests.test_ingest_corporate_actions import NEW_2026, OLD_2026, _flaky, env, seed  # noqa: F401
from tests.test_paper_log import STALE, T_FRI, _Main

FROM = date(2026, 9, 1)


# ------------------------------------------------------------------------------------------------ item 1
def test_recovered_only_in_the_last_round_counts_as_recovered(env, monkeypatch):
    seed(env, "AAA", {2026: OLD_2026})
    _flaky(env, monkeypatch, {("AAA", 2026): NEW_2026}, {("AAA", 2026): 2})        # fails pass 1 and retry 1, ok in retry 2
    monkeypatch.setattr(ing, "_retry_wait", lambda s: None)
    s = ing.run_refresh(FROM)
    assert s["recovered"] == ["AAA"] and s["vanished"] == [] and s["failed"] == [] and s["first_pass_failed"] == ["AAA"]


def test_one_recovered_one_vanished_are_kept_apart_and_vanished_is_not_retried_again(env, monkeypatch):
    seed(env, "AAA", {2026: OLD_2026})
    seed(env, "BBB", {2026: OLD_2026})
    fake = _flaky(env, monkeypatch, {("AAA", 2026): NEW_2026, ("BBB", 2026): NEW_2026}, {("AAA", 2026): 1, ("BBB", 2026): 1})
    waits = []

    def wait(seconds):
        waits.append(seconds)
        if len(waits) == 1:
            (env.out / "BBB.parquet").unlink()
    monkeypatch.setattr(ing, "_retry_wait", wait)
    s = ing.run_refresh(FROM)
    assert s["recovered"] == ["AAA"] and s["vanished"] == ["BBB"] and s["failed"] == []
    assert waits == [60]                                                           # nothing left to retry after round 1
    assert not (env.out / "BBB.parquet").exists()                                  # never recreated


def test_vanished_symbol_keeps_exit_code_zero(env, monkeypatch):
    seed(env, "AAA", {2026: OLD_2026})
    _flaky(env, monkeypatch, {("AAA", 2026): NEW_2026}, {("AAA", 2026): 1})
    monkeypatch.setattr(ing, "_retry_wait", lambda s: (env.out / "AAA.parquet").unlink())
    assert ing.cli(["--refresh-from", "2026-09-01"]) == 0


# ------------------------------------------------------------------------------------------------ item 2
@pytest.mark.parametrize("sym", ["AAA:B", r"\\srv\share", "C:", "AAA/", "./AAA", "sub/../AAA"])
def test_more_non_stems_are_refused(sym):
    assert not rep._plain_stem(sym)


@pytest.mark.parametrize("sym", ["..AAA", "AAA..", "M&M", "ÄBC", "BAJAJ-AUTO", "A.B"])
def test_real_looking_stems_are_accepted(sym):
    assert rep._plain_stem(sym)


def _null_original():
    names = rep.FIELDS
    return pa.table({n: pa.array([None], type=pa.null()) for n in names} | {"other": pa.array(["x"])})


def _write(tmp_path, cols):
    names = rep.FIELDS
    arrays = {}
    for n in names:
        arrays[n] = cols.get(n, pa.array([None], type=pa.null()))
    arrays["other"] = pa.array(["x"])
    f = tmp_path / "w.parquet"
    pq.write_table(pa.table(arrays), f)
    return f


def _want(**vals):
    return {n: vals.get(n) for n in rep.FIELDS}


def test_numeric_field_written_as_int_is_refused(tmp_path):
    f = _write(tmp_path, {"ratio_new": pa.array([2], type=pa.int64())})
    with pytest.raises(rep.SymbolFailed):
        rep._check_written(f, _null_original(), {0: _want(ratio_new=2.0)})


def test_float32_and_large_string_are_accepted(tmp_path):
    f = _write(tmp_path, {"ratio_new": pa.array([2.0], type=pa.float32()),
                          "action_type": pa.array(["split"], type=pa.large_string())})
    rep._check_written(f, _null_original(), {0: _want(ratio_new=2.0, action_type="split")})


def test_text_field_written_as_number_is_refused(tmp_path):
    f = _write(tmp_path, {"parse_confidence": pa.array([1.0])})
    with pytest.raises(rep.SymbolFailed):
        rep._check_written(f, _null_original(), {0: _want(parse_confidence=1.0)})


# ------------------------------------------------------------------------------------------------ item 3 (tmp dirs only)
def test_an_empty_adjusted_file_does_not_hide_staleness(tmp_path, monkeypatch):
    w = _Main(tmp_path, monkeypatch, price_end=STALE)
    pd.DataFrame({"SYMBOL": pd.Series([], dtype=str), "DATE": pd.Series([], dtype="datetime64[ns]")}).to_parquet(
        tmp_path / "adjusted" / "AAA.parquet")
    rc, msgs = w.run("--stage", "decide")
    assert rc == 3 and any("adjusted prices end 2026-11-27, before the decision date 2026-12-04" in m for m in msgs)


def test_a_different_recorded_date_does_not_excuse_t(tmp_path, monkeypatch):
    w = _Main(tmp_path, monkeypatch, price_end=STALE)
    monkeypatch.setattr(w.rpl.P, "read_decisions", lambda d: pd.DataFrame({"decision_date": [pd.Timestamp("2026-11-27")], "horizon": [20]}))
    rc, _ = w.run("--stage", "decide")
    assert rc == 3 and not {"ensure_model", "load_model", "candidates"} & set(w.calls)


def test_prices_past_t_are_current(tmp_path, monkeypatch):
    w = _Main(tmp_path, monkeypatch, price_end=pd.Timestamp("2026-12-11"))
    rc, _ = w.run("--stage", "decide")
    assert rc == 0 and ("decide", False) in w.calls


def test_one_day_before_t_is_refused(tmp_path, monkeypatch):
    w = _Main(tmp_path, monkeypatch, price_end=T_FRI - pd.Timedelta(days=1), other_end=T_FRI - pd.Timedelta(days=1))
    rc, msgs = w.run("--stage", "models")
    assert rc == 3 and "ensure_model" not in w.calls


def test_check_with_stale_prices_creates_no_log_dir(tmp_path, monkeypatch):
    w = _Main(tmp_path, monkeypatch, price_end=STALE)
    rc, _ = w.run("--check")
    assert rc == 3 and not w.log_dir.exists()
