"""GUARD-LATE-ROW, TESTER: a listed late row (cutoff < ex_date <= B, added after the snapshot) must be accepted when the adjusted prices and
features are exactly what it implies, and must excuse nothing else. Production-code world of R20-13; synthetic data only."""
import importlib.util
import json
from pathlib import Path

import pandas as pd
import pytest

from scripts import history_guard as hg

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("r20_13_world_glr", ROOT / "tests" / "test_R20-13_future_actions.py")
W = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(W)

LATE = "2026-10-12"                                  # CUTOFF 09-29 < LATE <= B 10-16
LATER = pd.bdate_range("2026-08-03", "2026-10-30")   # L after B


def _entry(sym="SPLT", ex=LATE, kind="split", factor=10.0):
    return {"symbol": sym, "ex_date": ex, "action_type": kind, "adjustment_factor": factor}


def _rows(*entries):
    out = {}
    for e in entries:
        out.setdefault(e["symbol"], []).append((e["ex_date"], e["adjustment_factor"], e["action_type"]))
    return out


def _verify(g, listed):
    path = g.root / "expected.json"
    path.write_text(json.dumps({"history_cutoff": W.CUTOFF, "actions": listed}))
    return g.verify(expected=hg.load_expected(path))


def _world(tmp_path):
    g = W.G(tmp_path)
    g.build(W.ALL)
    g.snapshot()
    return g


def _apply(g, *entries, dates=W.ALL):
    g.build(dates, extra_actions=_rows(*entries))


def _tamper(g, path, col, date_col, factor=1 + 1e-6, i=10):
    def fn(d):
        idx = d.index[(pd.to_datetime(d[date_col]) <= pd.Timestamp(W.CUTOFF)) & d[col].notna() & (d[col] != 0)]
        d[col] = d[col].astype("float64")
        d.loc[idx[min(i, len(idx) - 1)], col] *= factor
    g.edit(path, fn)


def _failed(rep, prefix):
    assert [f for f in rep.failures if f.startswith(prefix)], f"no failure for {prefix}; failures={rep.failures} allowed={rep.allowed}"


# ------------------------------------------------------------------------------------------------- the right correction passes
@pytest.mark.parametrize("factor,kind", [(10.0, "split"), (0.5, "bonus"), (0.2, "split")])
@pytest.mark.parametrize("dates", [W.ALL, LATER], ids=["L=B", "L>B"])
def test_right_late_correction_passes(tmp_path, factor, kind, dates):
    g = _world(tmp_path)
    e = _entry(kind=kind, factor=factor)
    _apply(g, e, dates=dates)
    rep = _verify(g, [e])
    assert rep.failures == [], rep.failures
    assert [l for l in rep.allowed if l.startswith("adjusted:SPLT")]


@pytest.mark.parametrize("ex", ["2026-09-30", "2026-10-16"], ids=["cutoff+1", "on-B"])
def test_right_late_correction_passes_at_the_boundaries(tmp_path, ex):
    g = _world(tmp_path)
    e = _entry(ex=ex)
    _apply(g, e)
    rep = _verify(g, [e])
    assert rep.failures == [], rep.failures


def test_late_row_beside_a_genuinely_new_split_of_the_same_stock_passes(tmp_path):
    g = _world(tmp_path)
    e = _entry()
    g.events["SPLT"].append(("2026-10-20", 0.5, "split"))          # after B: the ordinary new-action rule, not listed
    _apply(g, e, dates=LATER)
    rep = _verify(g, [e])
    assert rep.failures == [], rep.failures


def test_two_late_rows_of_two_stocks_pass(tmp_path):
    g = _world(tmp_path)
    a, b = _entry(), _entry("BONS", "2026-10-05", "bonus", 0.5)
    _apply(g, a, b)
    rep = _verify(g, [a, b])
    assert rep.failures == [], rep.failures


# ------------------------------------------------------------------------------------------------- it hides nothing: prices
@pytest.mark.parametrize("col", ["ADJ_OPEN", "ADJ_HIGH", "ADJ_LOW", "ADJ_CLOSE", "ADJ_VOLUME"])
def test_one_wrong_adjusted_value_fails(tmp_path, col):
    g = _world(tmp_path)
    e = _entry()
    _apply(g, e)
    _tamper(g, g.adjusted / "SPLT.parquet", col, "DATE", 1.01)
    _failed(_verify(g, [e]), "adjusted:SPLT")


@pytest.mark.parametrize("col", ["OPEN", "CLOSE", "VOLUME"])
def test_changed_raw_column_fails(tmp_path, col):
    g = _world(tmp_path)
    e = _entry()
    _apply(g, e)
    _tamper(g, g.adjusted / "SPLT.parquet", col, "DATE", 2.0)
    _failed(_verify(g, [e]), "adjusted:SPLT")


def test_the_factor_applied_twice_fails(tmp_path):
    g = _world(tmp_path)
    e = _entry()
    _apply(g, e)
    g.edit(g.adjusted / "SPLT.parquet", lambda d: d.__setitem__("ADJ_CLOSE", d["ADJ_CLOSE"] * 10.0))
    _failed(_verify(g, [e]), "adjusted:SPLT")


@pytest.mark.parametrize("other", ["BONS", "OTHR"])
def test_another_stocks_prices_are_not_excused(tmp_path, other):
    g = _world(tmp_path)
    e = _entry()
    _apply(g, e)
    _tamper(g, g.adjusted / f"{other}.parquet", "ADJ_CLOSE", "DATE")
    _failed(_verify(g, [e]), f"adjusted:{other}")


# ------------------------------------------------------------------------------------------------- it hides nothing: actions
@pytest.mark.parametrize("unlisted", [
    _entry(kind="bonus"),                                       # same date and factor, other type: applied twice
    _entry(factor=0.5, kind="bonus"),                           # same date, other factor
    _entry(ex="2026-10-05"),                                    # same factor, other date
    _entry(ex="2026-09-15", factor=0.5, kind="bonus"),          # before the cutoff
], ids=["same-date-and-factor", "same-date", "same-factor", "pre-cutoff"])
def test_an_unlisted_second_row_applied_to_the_prices_fails(tmp_path, unlisted):
    g = _world(tmp_path)
    e = _entry()
    _apply(g, e, unlisted)
    rep = _verify(g, [e])
    assert rep.failures, rep.allowed


def test_the_same_row_twice_in_the_file_fails(tmp_path):
    g = _world(tmp_path)
    e = _entry()
    _apply(g, e, e)
    _failed(_verify(g, [e]), "corporate_actions:SPLT")


@pytest.mark.parametrize("wrong", [_entry(factor=0.1), _entry(ex="2026-10-13"), _entry(kind="bonus"), _entry(sym="BONS")],
                         ids=["factor", "date", "type", "symbol"])
def test_a_list_entry_that_does_not_match_the_row_fails(tmp_path, wrong):
    g = _world(tmp_path)
    _apply(g, _entry())
    rep = _verify(g, [wrong])
    assert rep.failures, rep.allowed


def test_an_unlisted_late_row_still_fails(tmp_path):
    g = _world(tmp_path)
    _apply(g, _entry())
    _failed(_verify(g, []), "adjusted:SPLT")


def test_a_listed_dividend_excuses_no_price_change(tmp_path):
    g = _world(tmp_path)
    e = _entry(kind="dividend", factor=None)
    _apply(g, e)
    _tamper(g, g.adjusted / "SPLT.parquet", "ADJ_CLOSE", "DATE")
    _failed(_verify(g, [e]), "adjusted:SPLT")


def test_a_listed_entry_given_twice_is_not_accepted(tmp_path):
    g = _world(tmp_path)
    e = _entry()
    _apply(g, e)
    try:
        rep = _verify(g, [e, e])
    except ValueError:
        return
    assert rep.failures, rep.allowed


def test_unknown_last_price_date_admits_nothing(tmp_path):
    g = _world(tmp_path)
    e = _entry()
    _apply(g, e)
    _tamper(g, g.adjusted / "SPLT.parquet", "ADJ_CLOSE", "DATE")
    path = g.root / "expected.json"
    path.write_text(json.dumps({"history_cutoff": W.CUTOFF, "actions": [e]}))
    _failed(g.verify(raw=False, expected=hg.load_expected(path)), "adjusted:SPLT")


@pytest.mark.xfail(strict=True, reason="LOW, known: a pre-cutoff approved entry still exempts the symbol's ADJ_* unchecked (older design)")
def test_a_second_entry_dated_before_the_cutoff_does_not_reopen_the_prices(tmp_path):
    """Older design: a pre-cutoff approved entry exempts ADJ_* unchecked. With a late row beside it, is the symbol still unchecked?"""
    g = _world(tmp_path)
    late, early = _entry(), _entry(ex="2026-09-15", factor=0.5, kind="bonus")
    _apply(g, late, early)
    _tamper(g, g.adjusted / "SPLT.parquet", "ADJ_CLOSE", "DATE", 1.5)
    _failed(_verify(g, [late, early]), "adjusted:SPLT")


# ------------------------------------------------------------------------------------------------- it hides nothing: features
@pytest.mark.parametrize("block,col", [("fno", "fut_oi"), ("fno", "fut_oi_ratio_20d"), ("delivery", "delivery_qty_ratio_20d"),
                                       ("delivery", "delivery_pct"), ("fno", None)])
@pytest.mark.parametrize("sym", ["SPLT", "OTHR"])
def test_a_wrong_feature_value_fails(tmp_path, block, col, sym):
    g = _world(tmp_path)
    e = _entry()
    _apply(g, e)
    path = g.features / block / f"{sym}.parquet"
    if col is None:                                            # any numeric column that the split must not move
        df = pd.read_parquet(path)
        col = next(c for c in df.select_dtypes("number").columns if c not in hg.FACTOR_DERIVED_COLUMNS["features_fno"]
                   and ((df[c].fillna(0) != 0) & (pd.to_datetime(df["date"]) <= pd.Timestamp(W.CUTOFF))).any())
    _tamper(g, path, col, "date", 1.01, i=40)
    _failed(_verify(g, [e]), f"features_{block}:{sym}")


# ------------------------------------------------------------------------------------------------- listed but not yet reached
def test_a_listed_row_after_the_last_price_date_excuses_nothing(tmp_path):
    g = _world(tmp_path)
    e = _entry(ex="2026-12-01")
    _apply(g, e)
    rep = _verify(g, [e])
    assert rep.failures == [], rep.failures
    _tamper(g, g.adjusted / "SPLT.parquet", "ADJ_CLOSE", "DATE")
    _failed(_verify(g, [e]), "adjusted:SPLT")
