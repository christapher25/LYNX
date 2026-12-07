"""TESTER edge cases for scripts/apply_corp_action_reparse.py (R21-3). Synthetic tmp_path trees only; never the real data/."""
import json

import pandas as pd
import pytest

from scripts import apply_corp_action_reparse as acr
from tests.test_apply_corp_action_reparse import (AGM, NEW, SPLIT, World, actions_frame, change, parsed,  # noqa: F401
                                                  row)

UNI = "Dividend – ₹2 Per Share (Interim)"     # en dash and rupee sign: ensure_ascii=False must round-trip
SPLIT2 = "Face Value Split Rs 10 To Rs 2"


def _world(tmp_path, extra_aaa=(), extra_changes=(), parser_extra=None):
    w = World(tmp_path)
    w.files["AAA"] = w.files["AAA"] + list(extra_aaa)
    w.changes = w.changes + list(extra_changes)
    if parser_extra:
        w.parser.mapping.update(parser_extra)
    return w.write()


def _status(w):
    return {x["symbol"]: x for x in w.summary_doc()["symbols"]}


def test_pandas_readback_after_gain_into_null_typed_column(tmp_path):
    """AAA's adjustment_factor and face_value_* columns are null-typed in Arrow (like 200+ real files). After the apply,
    pandas must read them back as floats with NaN for the untouched row, not as strings or objects."""
    w = _world(tmp_path)
    assert w.build() == 0 and w.apply() == 0
    df = pd.read_parquet(w.actions / "AAA.parquet")
    for col, want in (("adjustment_factor", 0.5), ("face_value_from", 10.0), ("face_value_to", 5.0)):
        assert pd.api.types.is_float_dtype(df[col]), (col, df[col].dtype)
        assert pd.isna(df.loc[0, col]) and df.loc[1, col] == want, col
    assert df["ratio_new"].isna().all()                                           # null stays null, never 0


def test_interrupted_run_resumes(tmp_path):
    """A run that finished AAA but not BBB (per-symbol writes are atomic): the rerun reports AAA already_applied, applies BBB."""
    w = _world(tmp_path)
    assert w.build() == 0
    doc = w.doc()
    part = dict(doc, approved=[e for e in doc["approved"] if e["symbol"] == "AAA"])
    partial = tmp_path / "partial.json"
    partial.write_text(json.dumps(part), encoding="utf-8")
    assert w.apply(approved=partial) == 0
    assert w.apply() == 0
    st = _status(w)
    assert st["AAA"]["status"] == "already_applied" and st["BBB"]["status"] == "applied"
    assert w.table("BBB")["adjustment_factor"].to_pylist()[0] is None


def test_one_symbol_with_one_applied_and_one_already_applied_entry(tmp_path):
    """Two entries in one symbol, one already at `new`: the symbol is `applied` with 1 applied and 1 already_applied."""
    w = _world(tmp_path, extra_aaa=[row("2023-07-01", SPLIT2, "split", record_date="2023-07-02")],
               extra_changes=[change("AAA", "2023-07-01", SPLIT2, None, 0.2, "gain")],
               parser_extra={SPLIT2: parsed("split", 0.2, fv_from=10.0, fv_to=2.0)})
    assert w.build(count=3) == 0
    rows = w.files["AAA"]
    rows[2].update(adjustment_factor=0.2, face_value_from=10.0, face_value_to=2.0)  # SPLIT2 row already re-parsed
    actions_frame("AAA", rows).to_parquet(w.actions / "AAA.parquet")
    assert w.apply() == 0
    a = _status(w)["AAA"]
    assert (a["status"], a["applied"], a["already_applied"]) == ("applied", 1, 1)
    assert w.table("AAA")["adjustment_factor"].to_pylist() == [None, 0.5, 0.2]


def test_unicode_subject_round_trips_through_build_and_apply(tmp_path):
    w = _world(tmp_path, extra_aaa=[row("2024-02-01", UNI, "unknown", record_date="2024-02-02")],
               extra_changes=[change("AAA", "2024-02-01", UNI, None, None, "gain")],
               parser_extra={UNI: parsed("dividend", None, div=2.0)})
    # this entry's factor stays None (a field-only change); the dividend amount moves from NaN to 2.0
    assert w.build(count=3) == 0
    assert "₹" in w.approved.read_text(encoding="utf-8")
    assert w.apply() == 0
    got = w.table("AAA").to_pylist()[2]
    assert got["raw_subject"] == UNI and got["action_type"] == "dividend" and got["dividend_amount"] == 2.0


def test_row_with_missing_ex_date_is_left_untouched(tmp_path):
    w = _world(tmp_path, extra_aaa=[row(None, "Some Undated Notice", "no_action")])
    assert w.build() == 0
    assert w.apply() == 0
    t = w.table("AAA").to_pylist()
    assert t[2]["ex_date"] is None and t[2]["raw_subject"] == "Some Undated Notice" and t[2]["adjustment_factor"] is None
    assert t[1]["adjustment_factor"] == 0.5


def test_empty_stored_file_fails_only_that_symbol(tmp_path):
    w = _world(tmp_path)
    assert w.build() == 0
    actions_frame("BBB", []).to_parquet(w.actions / "BBB.parquet")
    before = (w.actions / "BBB.parquet").read_bytes()
    assert w.apply() == 1
    st = _status(w)
    assert st["AAA"]["status"] == "applied" and st["BBB"]["status"] == "failed"
    assert "0 stored rows match" in st["BBB"]["reason"]
    assert (w.actions / "BBB.parquet").read_bytes() == before


def test_subject_differing_only_in_whitespace_is_not_matched(tmp_path):
    w = _world(tmp_path)
    assert w.build() == 0
    rows = w.files["AAA"]
    rows[1]["raw_subject"] = SPLIT + " "
    actions_frame("AAA", rows).to_parquet(w.actions / "AAA.parquet")
    before = (w.actions / "AAA.parquet").read_bytes()
    assert w.apply() == 1
    assert _status(w)["AAA"]["status"] == "failed"
    assert (w.actions / "AAA.parquet").read_bytes() == before


@pytest.mark.xfail(strict=True, reason="finding 1: apply accepts a symbol with a path separator and writes outside the actions dir")
def test_symbol_with_path_separator_is_refused(tmp_path):
    w = _world(tmp_path)
    assert w.build() == 0
    outside = tmp_path / "OUT.parquet"                                            # one level above the actions dir
    actions_frame("OUT", w.files["AAA"]).to_parquet(outside)
    doc = w.doc()
    e = dict(next(x for x in doc["approved"] if x["symbol"] == "AAA"), symbol="../OUT")
    doc["approved"] = [e]
    w.approved.write_text(json.dumps(doc), encoding="utf-8")
    before = outside.read_bytes()
    rc = w.apply()
    assert rc == 2 and outside.read_bytes() == before
