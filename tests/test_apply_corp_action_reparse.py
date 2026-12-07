"""Tests for scripts/apply_corp_action_reparse.py (R21-3): build the owner-approved re-parse file from the proposal, then apply
only the parser-derived fields of the approved rows.

Synthetic tmp_path trees and an injected parser only; the real data/ directory is never read or written.
"""
import hashlib
import json
import os
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq
import pytest

from scripts import apply_corp_action_reparse as acr
from scripts import propose_corp_action_reparse as prp

FIELDS = ["adjustment_factor"] + prp.PARSED_FIELDS
APPROVED_BY = "owner, 2026-11-16, decision A (297 price-consistent changes only)"


def parsed(action_type, factor, *, ratio_new=None, ratio_old=None, fv_from=None, fv_to=None, div=None, div_pct=None, conf="high"):
    return prp.Reparse(factor, {"action_type": action_type, "ratio_new": ratio_new, "ratio_old": ratio_old,
                                "face_value_from": fv_from, "face_value_to": fv_to, "dividend_amount": div,
                                "dividend_percent": div_pct, "parse_confidence": conf})


SPLIT = "Face Value Split Rs 10 To Rs 5"
BONUS_DEB = "Bonus Debentures 1:1"
DIV = "Dividend Rs 2 Per Share"
AGM = "Annual General Meeting"
HELD = "Split Of Something Odd"

# what today's (fake) parser says for each subject
NEW = {
    SPLIT: parsed("split", 0.5, fv_from=10.0, fv_to=5.0),
    BONUS_DEB: parsed("bonus", None, ratio_new=1.0, ratio_old=1.0, conf="low"),
    DIV: parsed("dividend", None, div=2.0),
    AGM: parsed("no_action", None),
    HELD: parsed("split", 0.1, fv_from=10.0, fv_to=1.0),
}


class FakeParser:
    def __init__(self, mapping):
        self.mapping, self.calls = dict(mapping), []

    def __call__(self, subject, face_value):
        self.calls.append((subject, face_value))
        return self.mapping[subject]


def row(ex_date, subject, action_type, factor=None, *, ratio_new=None, ratio_old=None, fv_from=None, fv_to=None, div=float("nan"),
        div_pct=None, conf="high", record_date=None):
    return {"ex_date": ex_date, "record_date": record_date, "raw_subject": subject, "action_type": action_type,
            "ratio_new": ratio_new, "ratio_old": ratio_old, "face_value_from": fv_from, "face_value_to": fv_to,
            "dividend_amount": div, "dividend_percent": div_pct, "parse_confidence": conf, "adjustment_factor": factor}


def actions_frame(symbol, rows):
    """Same column set and order as the stored files; all-None object columns become null-typed in Arrow, as in the real files."""
    n = len(rows)
    obj = lambda k: pd.Series([r[k] for r in rows], dtype=object)            # noqa: E731
    return pd.DataFrame({
        "symbol": [symbol] * n,
        "ex_date": pd.to_datetime([r["ex_date"] for r in rows]),
        "record_date": pd.to_datetime([r["record_date"] for r in rows]),
        "bc_start_date": pd.to_datetime([None] * n),
        "bc_end_date": pd.to_datetime([None] * n),
        "isin": [f"INE{symbol}01019"] * n,
        "series": ["EQ"] * n,
        "face_value": ["10"] * n,
        "raw_subject": [r["raw_subject"] for r in rows],
        "action_type": [r["action_type"] for r in rows],
        "ratio_new": obj("ratio_new"), "ratio_old": obj("ratio_old"),
        "face_value_from": obj("face_value_from"), "face_value_to": obj("face_value_to"),
        "dividend_amount": pd.Series([r["dividend_amount"] for r in rows], dtype="float64"),
        "dividend_percent": obj("dividend_percent"),
        "parse_confidence": [r["parse_confidence"] for r in rows],
        "adjustment_factor": obj("adjustment_factor"),
    })


def change(symbol, ex_date, subject, old, new, kind, check_combined="consistent", check="consistent", no_price_reason=None):
    return {"symbol": symbol, "ex_date": ex_date, "action_type": "x", "raw_subject": subject, "old_factor": old, "new_factor": new,
            "kind": kind, "combined_factor": new, "check": check, "no_price_reason": no_price_reason, "observed_ratio": None,
            "prev_date": None, "prev_close": None, "ex_session_date": None, "ex_close": None, "check_combined": check_combined,
            "same_day": False}


class World:
    def __init__(self, root: Path):
        self.root = root
        self.actions = root / "actions"
        self.actions.mkdir()
        self.proposal = root / "proposed_changes.json"
        self.approved = root / "approved.json"
        self.summary = root / "summary.json"
        self.parser = FakeParser(NEW)
        self.files = {
            "AAA": [row("2020-01-01", AGM, "no_action", record_date="2019-12-20"),
                    row("2021-05-10", SPLIT, "split", record_date="2021-05-11")],
            "BBB": [row("2022-03-01", BONUS_DEB, "bonus", 0.5, ratio_new=1.0, ratio_old=1.0, record_date="2022-03-02"),
                    row("2022-06-01", DIV, "dividend", div=2.0, record_date="2022-06-02")],
            "CCC": [row("2023-01-01", HELD, "split", record_date="2023-01-02")],
        }
        self.changes = [change("AAA", "2021-05-10", SPLIT, None, 0.5, "gain"),
                        change("BBB", "2022-03-01", BONUS_DEB, 0.5, None, "lose"),
                        change("CCC", "2023-01-01", HELD, None, 0.1, "gain", check_combined="no_price", check="no_price",
                               no_price_reason="no_adjusted_file")]

    def write(self):
        for sym, rows in self.files.items():
            actions_frame(sym, rows).to_parquet(self.actions / f"{sym}.parquet")
        self.proposal.write_text(json.dumps({"history_cutoff": "2026-09-29", "changes": self.changes}, indent=1), encoding="utf-8")
        return self

    def sha(self, path=None):
        return hashlib.sha256(Path(path or self.proposal).read_bytes()).hexdigest()

    def build(self, *, sha=None, count=2, out=None, head="deadbeef"):
        return acr.main(["build-approved", "--proposal", str(self.proposal), "--sha256", sha or self.sha(),
                         "--expect-count", str(count), "--out", str(out or self.approved)],
                        reparse=self.parser, actions_dir=self.actions, head=head)

    def apply(self, *extra, approved=None):
        return acr.main(["apply", "--approved", str(approved or self.approved), "--summary", str(self.summary), *extra],
                        actions_dir=self.actions)

    def doc(self):
        return json.loads(self.approved.read_text(encoding="utf-8"))

    def snapshot(self):
        return {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in sorted(self.actions.iterdir())}

    def table(self, sym):
        return pq.read_table(self.actions / f"{sym}.parquet")

    def summary_doc(self):
        return json.loads(self.summary.read_text(encoding="utf-8"))


@pytest.fixture
def world(tmp_path):
    return World(tmp_path).write()


@pytest.fixture
def built(world):
    assert world.build() == 0
    return world


# ---------------------------------------------------------------- build-approved

def test_build_wrong_sha_refused(world):
    assert world.build(sha="0" * 64) == 2
    assert not world.approved.exists()


def test_build_wrong_count_refused(world):
    assert world.build(count=3) == 2
    assert not world.approved.exists()


def test_build_stored_factor_differs_from_proposal_refused(world):
    world.changes[1]["old_factor"] = 0.25                                       # stored is 0.5
    world.write()
    assert world.build() == 2
    assert not world.approved.exists()


def test_build_reparsed_factor_differs_from_proposal_refused(world):
    world.parser.mapping[SPLIT] = parsed("split", 0.2, fv_from=10.0, fv_to=2.0)  # proposal says 0.5
    assert world.build() == 2
    assert not world.approved.exists()


def test_build_no_stored_row_or_duplicate_rows_refused(world, tmp_path):
    world.changes[0]["raw_subject"] = "Not Stored"
    world.write()
    assert world.build() == 2
    assert not world.approved.exists()
    (tmp_path / "w2").mkdir()
    w2 = World(tmp_path / "w2")
    w2.files["AAA"].append(dict(w2.files["AAA"][1]))
    w2.write()
    assert w2.build() == 2
    assert not w2.approved.exists()


def test_build_output_content_and_held_list(built):
    doc = built.doc()
    assert doc["approved_by"] == APPROVED_BY
    assert doc["proposal_sha256"] == built.sha()
    assert doc["generated_from_commit"] == "deadbeef"
    assert doc["history_cutoff"] == "2026-09-29"
    assert [(a["symbol"], a["ex_date"], a["raw_subject"], a["kind"]) for a in doc["approved"]] == [
        ("AAA", "2021-05-10", SPLIT, "gain"), ("BBB", "2022-03-01", BONUS_DEB, "lose")]
    a = doc["approved"][0]
    assert set(a["old"]) == set(FIELDS) and set(a["new"]) == set(FIELDS)
    assert a["new"] == {"adjustment_factor": 0.5, "action_type": "split", "ratio_new": None, "ratio_old": None, "face_value_from": 10.0,
                        "face_value_to": 5.0, "dividend_amount": None, "dividend_percent": None, "parse_confidence": "high"}
    assert a["old"]["action_type"] == "split" and a["old"]["face_value_from"] is None
    assert doc["held"] == [{"symbol": "CCC", "ex_date": "2023-01-01", "raw_subject": HELD, "new_factor": 0.1,
                            "check_combined": "no_price", "no_price_reason": "no_adjusted_file"}]
    # the stored face value goes to the parser, as in the ingester
    assert (SPLIT, "10") in built.parser.calls


def test_build_null_stays_null_never_zero(built):
    text = built.approved.read_text(encoding="utf-8")
    assert "NaN" not in text
    aaa, bbb = built.doc()["approved"]
    assert aaa["old"]["adjustment_factor"] is None and aaa["old"]["dividend_amount"] is None
    assert bbb["old"]["adjustment_factor"] == 0.5
    assert bbb["new"]["adjustment_factor"] is None and bbb["new"]["ratio_new"] == 1.0


def test_build_is_deterministic(built, tmp_path):
    second = tmp_path / "second.json"
    assert built.build(out=second) == 0
    assert second.read_bytes() == built.approved.read_bytes()


def test_build_selects_on_check_combined_not_check(world):
    world.changes[0]["check"] = "inconsistent"                                  # combined consistent -> approved
    world.changes[2]["check"] = "consistent"                                    # combined no_price -> held
    world.write()
    assert world.build() == 0
    doc = world.doc()
    assert [a["symbol"] for a in doc["approved"]] == ["AAA", "BBB"]
    assert [h["symbol"] for h in doc["held"]] == ["CCC"]


def test_build_is_read_only_on_actions(world):
    before = world.snapshot()
    assert world.build() == 0
    assert world.snapshot() == before


# ---------------------------------------------------------------- apply

def test_apply_changes_only_listed_fields_of_listed_rows(built):
    before = {s: built.table(s) for s in built.files}
    assert built.apply() == 0
    for sym in built.files:
        old, new = before[sym], built.table(sym)
        assert new.num_rows == old.num_rows and new.schema.names == old.schema.names
        for name in old.schema.names:
            if name not in FIELDS:
                assert new.schema.field(name).type == old.schema.field(name).type, (sym, name)
                assert new[name].equals(old[name]), (sym, name)
    # untouched rows: every listed cell equal (a null-typed column may become typed; null stays null)
    for sym, i in (("AAA", 0), ("BBB", 1), ("CCC", 0)):
        o, n = before[sym].to_pylist()[i], built.table(sym).to_pylist()[i]
        assert all(prp._same(n[f], o[f]) for f in FIELDS), (sym, i)
    # listed rows: exactly the new values
    got = built.table("AAA").to_pylist()[1]
    assert got["adjustment_factor"] == 0.5 and got["face_value_from"] == 10.0 and got["face_value_to"] == 5.0
    assert got["action_type"] == "split" and got["parse_confidence"] == "high" and got["ratio_new"] is None
    s = built.summary_doc()
    assert s["approved_sha256"] == built.sha(built.approved)
    assert {x["symbol"]: x["status"] for x in s["symbols"]} == {"AAA": "applied", "BBB": "applied"}


def test_apply_lose_sets_factor_null_not_zero(built):
    assert built.apply() == 0
    t = built.table("BBB")
    assert t["adjustment_factor"].to_pylist()[0] is None
    assert pd.isna(t.to_pandas().loc[0, "adjustment_factor"])
    assert t.to_pylist()[0]["parse_confidence"] == "low"


def test_apply_second_run_is_noop(built):
    assert built.apply() == 0
    after_first = built.snapshot()
    assert built.apply() == 0
    assert built.snapshot() == after_first
    s = built.summary_doc()
    assert {x["symbol"]: x["status"] for x in s["symbols"]} == {"AAA": "already_applied", "BBB": "already_applied"}
    assert s["counts"]["already_applied"] == 2 and s["counts"]["applied"] == 0


def test_apply_value_matching_neither_fails_symbol_file_untouched(built):
    rows = built.files["AAA"]
    rows[1]["face_value_from"] = 20.0                                           # old None, new 10.0 -> neither
    actions_frame("AAA", rows).to_parquet(built.actions / "AAA.parquet")
    aaa_before = (built.actions / "AAA.parquet").read_bytes()
    assert built.apply() == 1                                                   # one symbol failed
    assert (built.actions / "AAA.parquet").read_bytes() == aaa_before
    assert built.table("BBB")["adjustment_factor"].to_pylist()[0] is None       # the other symbol still applied
    st = {x["symbol"]: x for x in built.summary_doc()["symbols"]}
    assert st["AAA"]["status"] == "failed" and st["AAA"]["reason"]
    assert st["BBB"]["status"] == "applied"


def test_apply_mix_of_old_and_new_fails(built):
    rows = built.files["AAA"]
    rows[1]["adjustment_factor"] = 0.5                                          # factor already new, face values still old
    actions_frame("AAA", rows).to_parquet(built.actions / "AAA.parquet")
    before = (built.actions / "AAA.parquet").read_bytes()
    assert built.apply() == 1
    assert (built.actions / "AAA.parquet").read_bytes() == before


def test_apply_duplicate_rows_fail_symbol(built):
    rows = built.files["AAA"] + [dict(built.files["AAA"][1])]
    actions_frame("AAA", rows).to_parquet(built.actions / "AAA.parquet")
    before = (built.actions / "AAA.parquet").read_bytes()
    assert built.apply() == 1
    assert (built.actions / "AAA.parquet").read_bytes() == before


def test_apply_missing_row_or_file_fails_symbol(built):
    (built.actions / "AAA.parquet").unlink()
    assert built.apply() == 1
    st = {x["symbol"]: x["status"] for x in built.summary_doc()["symbols"]}
    assert st == {"AAA": "failed", "BBB": "applied"}


def test_apply_dry_run_leaves_every_file_identical(built):
    before = built.snapshot()
    assert built.apply("--dry-run") == 0
    assert built.snapshot() == before                                           # bytes, mtimes, and no temp file left
    s = built.summary_doc()
    assert s["dry_run"] is True
    assert {x["symbol"]: x["status"] for x in s["symbols"]} == {"AAA": "applied", "BBB": "applied"}


def test_apply_dry_run_tolerates_locked_temp_cleanup(built, monkeypatch):
    """Seen on the real run: Windows refused to delete the dry-run check file (WinError 32). That file is outside data/ and
    the check has already passed, so the symbol must not fail."""
    import tempfile
    real = tempfile.TemporaryDirectory

    class Locked(real):
        def __init__(self, *a, ignore_cleanup_errors=False, **kw):
            super().__init__(*a, ignore_cleanup_errors=ignore_cleanup_errors, **kw)
            self._ignore = ignore_cleanup_errors

        def __exit__(self, *exc):
            super().__exit__(*exc)
            if not self._ignore:
                raise PermissionError(32, "The process cannot access the file because it is being used by another process")

    monkeypatch.setattr(acr.tempfile, "TemporaryDirectory", Locked)
    assert built.apply("--dry-run") == 0
    assert {x["symbol"]: x["status"] for x in built.summary_doc()["symbols"]} == {"AAA": "applied", "BBB": "applied"}


def test_apply_never_applies_held(built):
    before = (built.actions / "CCC.parquet").read_bytes()
    assert built.apply() == 0
    assert (built.actions / "CCC.parquet").read_bytes() == before
    assert "CCC" not in {x["symbol"] for x in built.summary_doc()["symbols"]}


@pytest.mark.parametrize("mutate", ["duplicate", "in_both", "malformed", "missing_field"])
def test_apply_invalid_file_refused_nothing_written(built, mutate):
    doc = built.doc()
    if mutate == "duplicate":
        doc["approved"].append(dict(doc["approved"][0]))
    elif mutate == "in_both":
        a = doc["approved"][0]
        doc["held"].append({"symbol": a["symbol"], "ex_date": a["ex_date"], "raw_subject": a["raw_subject"], "new_factor": 0.5,
                            "check_combined": "no_price", "no_price_reason": None})
    elif mutate == "malformed":
        doc["approved"] = "nope"
    else:
        del doc["approved"][0]["new"]["parse_confidence"]
    built.approved.write_text(json.dumps(doc), encoding="utf-8")
    before = built.snapshot()
    assert built.apply() == 2
    assert built.snapshot() == before
    assert not built.summary.exists()


def test_apply_in_code_verification_keeps_original_on_difference(built, monkeypatch):
    """If the built table differs from the original anywhere outside the listed cells, the symbol fails and the file stays."""
    real = acr._build_table

    def bad(stored, df):
        df = df.copy()
        df["record_date"] = pd.Timestamp("2000-01-01")
        return real(stored, df)

    monkeypatch.setattr(acr, "_build_table", bad)
    before = built.snapshot()
    assert built.apply() == 1
    assert built.snapshot() == before
    assert not any(p.suffix == ".tmp" for p in built.actions.iterdir())


# ---- R21-6 item 2 -----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("bad", ["../AAA", "..", ".", "sub/AAA", "sub\AAA", "C:AAA", "C:\AAA", "/AAA", "AAA/"])
def test_r21_6_symbol_that_is_not_a_plain_file_stem_is_refused(built, bad):
    doc = built.doc()
    doc["approved"][0]["symbol"] = bad
    built.approved.write_text(json.dumps(doc), encoding="utf-8")
    before = built.snapshot()
    assert built.apply() == 2
    assert built.snapshot() == before and not built.summary.exists()


@pytest.mark.parametrize("ok", ["M&M", "BAJAJ-AUTO", "AAA"])
def test_r21_6_plain_symbols_are_accepted_by_load_approved(built, ok):
    doc = built.doc()
    doc["approved"][0]["symbol"] = ok
    built.approved.write_text(json.dumps(doc), encoding="utf-8")
    assert acr.load_approved(built.approved)["approved"][0]["symbol"] == ok


NUMERIC = [f for f in acr.FIELDS if f not in ("action_type", "parse_confidence")]


def _null_typed_original():
    import pyarrow as pa
    cols = {"symbol": pa.array(["AAA"], pa.string())}
    cols.update({f: pa.nulls(1, pa.null()) for f in acr.FIELDS})
    return pa.table(cols)


def _written(tmp_path, values: dict):
    import pyarrow as pa
    cols = {"symbol": pa.array(["AAA"], pa.string())}
    for f in acr.FIELDS:
        v = values.get(f)
        cols[f] = pa.array([v]) if v is not None else pa.nulls(1, pa.null())
    p = tmp_path / "w.parquet"
    pq.write_table(pa.table(cols), p)
    return p


def _want(values):
    return {0: {f: values.get(f) for f in acr.FIELDS}}


@pytest.mark.parametrize("field, value", [("adjustment_factor", "0.5"), ("ratio_new", "1"), ("dividend_amount", "2.0"),
                                          ("action_type", 1), ("parse_confidence", 0.5)])
def test_r21_6_null_typed_column_written_with_the_wrong_type_fails(tmp_path, field, value):
    with pytest.raises(acr.SymbolFailed):
        acr._check_written(_written(tmp_path, {field: value}), _null_typed_original(), _want({field: value}))


@pytest.mark.parametrize("field, value", [("adjustment_factor", 0.5), ("ratio_new", 1.0), ("action_type", "split"),
                                          ("parse_confidence", "high")])
def test_r21_6_null_typed_column_written_with_the_right_type_passes(tmp_path, field, value):
    acr._check_written(_written(tmp_path, {field: value}), _null_typed_original(), _want({field: value}))


def test_r21_6_null_typed_column_left_null_passes(tmp_path):
    acr._check_written(_written(tmp_path, {}), _null_typed_original(), {})
