"""Forward amendment 6 (owner, 2026-12-23): from 3 August 2026 a mark on a stock with no fixed band counts only after a raw move of 9.85% or
more; the forward log refuses while a mark's band status is unknown. Made-up data in temporary folders only."""
import importlib.util
import subprocess
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from data import incremental as inc
from features.blocks import circuits as cc
from scripts import compare_circuit_rebuild as cmp
from scripts import refresh_record as rec
from scripts import run_data_refresh as rdr
from scripts import run_forward_log as rfl
from scripts import verify_stage10_circuits as v10
from vanta import forward_log as fl

SESSIONS = [d.date() for d in pd.bdate_range("2026-07-20", "2026-08-28")]
START = date(2026, 8, 3)
FIRST = SESSIONS.index(START)
D = pd.Timestamp("2026-08-05")


def one(day=D, side="H", no_band=True, high=101.0, low=99.0, prev=100.0, prices=True, listed=True):
    """One stock, one session, one raw mark: the built mark of that side."""
    sessions = [d for d in SESSIONS]
    previous = sessions[sessions.index(day.date()) - 1]
    bands = pd.DataFrame([{"DATE": pd.Timestamp(previous), "BAND_PCT": np.nan if no_band else 10.0, "IS_NO_BAND": no_band}])
    if not listed:
        bands = bands.iloc[0:0]
    hits = pd.DataFrame([{"DATE": day, "HIT": side}])
    px = pd.DataFrame([{"DATE": day, "HIGH": high, "LOW": low, "PREV_CLOSE": prev}]) if prices else None
    out = cc.compute_circuit_features([day], bands, hits, {day}, sessions, prices=px)
    return out["hit_upper_circuit" if side == "H" else "hit_lower_circuit"].iloc[0]


# ------------------------------------------------------------------------------------------------------------------ the rule
@pytest.mark.parametrize("side,price,kept", [("H", 109.84, 0.0), ("H", 109.85, 1.0), ("H", 110.0, 1.0),
                                             ("L", 90.16, 0.0), ("L", 90.15, 1.0), ("L", 90.0, 1.0)])
def test_a_no_band_mark_counts_from_a_move_of_985(side, price, kept):
    assert one(side=side, **{"high" if side == "H" else "low": price}) == kept


@pytest.mark.parametrize("prev", [100.0, 20.0, 37.4, 1234.5, 3.0])
def test_a_move_of_exactly_985_is_kept_whatever_the_price(prev):
    assert one(high=round(prev * 1.0985, 6), prev=prev) == 1.0 and one(side="L", low=round(prev * 0.9015, 6), prev=prev) == 1.0


@pytest.mark.parametrize("side,prev,price", [("H", 940.0, 1032.59), ("H", 1100.0, 1208.35), ("L", 20.0, 18.03), ("L", 40.0, 36.06)])
def test_exact_985_moves_that_a_bare_float_comparison_drops(side, prev, price):
    assert one(side=side, prev=prev, **{"high" if side == "H" else "low": price}) == 1.0


def test_the_upper_mark_reads_the_high_and_the_lower_mark_the_low():
    assert one(high=101.0, low=80.0) == 0.0 and one(side="L", high=120.0, low=99.0) == 0.0


def test_the_rule_starts_on_3_august():
    assert one(day=pd.Timestamp("2026-07-31")) == 1.0 and one(day=pd.Timestamp("2026-08-03")) == 0.0


def test_a_fixed_band_or_an_unknown_band_keeps_the_mark():
    assert one(no_band=False) == 1.0 and one(listed=False) == 1.0


@pytest.mark.parametrize("bad", [dict(prev=np.nan), dict(prev=0.0), dict(prev=-5.0), dict(high=np.nan)])
def test_a_missing_or_impossible_price_keeps_the_mark(bad):
    assert one(**bad) == 1.0


def test_leaving_the_prices_out_is_refused_only_where_a_mark_must_be_judged():
    with pytest.raises(ValueError, match="raw prices"):
        one(prices=False)
    assert one(prices=False, no_band=False) == 1.0 and one(prices=False, day=pd.Timestamp("2026-07-31")) == 1.0


def test_two_price_rows_for_one_date_are_refused():
    bands = pd.DataFrame([{"DATE": pd.Timestamp("2026-08-04"), "BAND_PCT": np.nan, "IS_NO_BAND": True}])
    px = pd.DataFrame([{"DATE": D, "HIGH": 101.0, "LOW": 99.0, "PREV_CLOSE": 100.0}] * 2)
    with pytest.raises(ValueError, match="price row"):
        cc.compute_circuit_features([D], bands, pd.DataFrame([{"DATE": D, "HIT": "H"}]), {D}, SESSIONS, prices=px)


# ------------------------------------------------------------------------------------------------- the block on disk
# AAA: no band, small moves (marks removed from 3 Aug). BBB: no band, a 12% move every day (kept). CCC: fixed band, small moves (kept).
SYMS = ["AAA", "BBB", "CCC"]


def lay_out(w, upto):
    for s in SYMS:
        days = SESSIONS[: upto + 1]
        big = 12.0 if s == "BBB" else 1.0
        pd.DataFrame({"SYMBOL": s, "DATE": [pd.Timestamp(d) for d in days], "HIGH": 100.0 + big, "LOW": 100.0 - big,
                      "PREV_CLOSE": 100.0}).to_parquet(w / "adjusted" / f"{s}.parquet")
    for d in SESSIONS[: upto + 1]:
        stamp = pd.Timestamp(d)
        pd.DataFrame([{"DATE": stamp, "SYMBOL": s, "SERIES": "EQ", "BAND_PCT": 10.0 if s == "CCC" else np.nan,
                       "IS_NO_BAND": s != "CCC"} for s in SYMS]).to_parquet(w / "bands" / f"{d}.parquet")
        pd.DataFrame([{"DATE": stamp, "SYMBOL": s, "SERIES": "EQ", "HIT": h} for s in SYMS for h in "HL"]).to_parquet(w / "hits" / f"{d}.parquet")
        pd.DataFrame([{"SYMBOL": s, "SERIES": "EQ", "PREV_CLOSE": 100.0, "HIGH": 100.0 + (12.0 if s == "BBB" else 1.0),
                       "LOW": 100.0 - (12.0 if s == "BBB" else 1.0)} for s in SYMS]).to_parquet(w / "bhav" / f"{d}.parquet")


@pytest.fixture
def block(tmp_path, monkeypatch):
    for n in ("adjusted", "bands", "hits", "bhav", "features"):
        (tmp_path / n).mkdir()
    monkeypatch.setattr(cc, "ADJUSTED_PRICES_DIR", tmp_path / "adjusted")
    monkeypatch.setattr(cc, "SEC_LIST_DIR", tmp_path / "bands")
    monkeypatch.setattr(cc, "PRICE_BAND_HITS_DIR", tmp_path / "hits")
    monkeypatch.setattr(cc, "CIRCUIT_FEATURES_DIR", tmp_path / "features")
    monkeypatch.setattr(cc, "CIRCUIT_FEATURES_CHECKPOINT", tmp_path / "ckpt.json")
    monkeypatch.setattr(cc, "trading_sessions", lambda: list(SESSIONS))
    monkeypatch.setattr("signals.indicators.list_universe_symbols", lambda: list(SYMS))
    return tmp_path


def build(w, upto):
    lay_out(w, upto)
    cc.run_circuits_pipeline(resume=False, list_orphans_only=True)


def built(symbol, folder=None):
    return pd.read_parquet((folder or cc.CIRCUIT_FEATURES_DIR) / f"{symbol}.parquet")


def equals_a_full_rebuild(w, monkeypatch):
    before = {s: built(s) for s in SYMS}
    cc.run_circuits_pipeline(resume=False, list_orphans_only=True)
    for s in SYMS:
        pd.testing.assert_frame_equal(before[s], built(s), check_exact=True)


@pytest.mark.parametrize("i", [FIRST - 1, FIRST, FIRST + 7])
def test_the_daily_append_equals_the_full_rebuild(block, monkeypatch, i):
    build(block, i - 1)
    lay_out(block, i)
    r = cc.run_circuits_incremental(SESSIONS[i])
    assert r["full"] == 0 and r["appended"] == len(SYMS)
    last = built("AAA").iloc[-1]
    assert last["hit_upper_circuit"] == (1.0 if i < FIRST else 0.0) and built("BBB").iloc[-1]["hit_upper_circuit"] == 1.0
    assert built("CCC").iloc[-1]["hit_lower_circuit"] == 1.0
    again = cc.run_circuits_incremental(SESSIONS[i])          # a rerun of the day appends, and finds its own prices
    assert again["full"] == 0
    equals_a_full_rebuild(block, monkeypatch)


def test_a_re_served_past_price_takes_that_symbol_down_the_full_path(block, monkeypatch):
    build(block, FIRST + 5)
    lay_out(block, FIRST + 6)
    path = block / "adjusted" / "AAA.parquet"
    x = pd.read_parquet(path)
    x.loc[x["DATE"] == pd.Timestamp(SESSIONS[FIRST + 2]), "HIGH"] = 111.0          # no corporate action: nothing else would tell the block
    x.to_parquet(path)
    r = cc.run_circuits_incremental(SESSIONS[FIRST + 6])
    assert list(r["reasons"]) == ["AAA"] and "raw prices" in r["reasons"]["AAA"] and r["appended"] == 2
    assert built("AAA").set_index("date").loc[pd.Timestamp(SESSIONS[FIRST + 2]), "hit_upper_circuit"] == 1.0
    equals_a_full_rebuild(block, monkeypatch)


def test_a_price_changed_before_3_august_changes_nothing(block):
    build(block, FIRST + 5)
    lay_out(block, FIRST + 6)
    path = block / "adjusted" / "AAA.parquet"
    x = pd.read_parquet(path)
    x.loc[x["DATE"] == pd.Timestamp(SESSIONS[2]), "HIGH"] = 150.0
    x.to_parquet(path)
    assert cc.run_circuits_incremental(SESSIONS[FIRST + 6])["full"] == 0


def test_a_record_without_the_prices_rebuilds_in_full_once(block):
    build(block, FIRST + 5)
    record = inc.read_inputs(cc.CIRCUIT_FEATURES_DIR)
    record.pop("prices")
    inc.write_inputs(cc.CIRCUIT_FEATURES_DIR, record)
    lay_out(block, FIRST + 6)
    assert cc.run_circuits_incremental(SESSIONS[FIRST + 6])["full"] == len(SYMS)
    lay_out(block, FIRST + 7)
    assert cc.run_circuits_incremental(SESSIONS[FIRST + 7])["full"] == 0


def test_the_counts_are_apart_by_side_and_window_and_a_day_without_a_list_is_never_a_zero(block):
    lay_out(block, FIRST + 5)
    only_upper = block / "hits" / f"{SESSIONS[FIRST + 1]}.parquet"
    pd.DataFrame([{"DATE": pd.Timestamp(SESSIONS[FIRST + 1]), "SYMBOL": "AAA", "SERIES": "EQ", "HIT": "H"}]).to_parquet(only_upper)
    (block / "hits" / f"{SESSIONS[FIRST + 4]}.parquet").unlink()
    cc.run_circuits_pipeline(resume=False, list_orphans_only=True)
    got = cc.verdict_mark_counts(SESSIONS, SESSIONS[FIRST + 2], SESSIONS[FIRST + 5])          # only AAA's marks are removed
    assert got == {"before_first_judged_week": {"upper": 2, "lower": 1, "no_list": 0},          # never before 3 August
                   "judged_weeks": {"upper": 3, "lower": 3, "no_list": 1}}
    assert cc.verdict_mark_counts(SESSIONS, SESSIONS[0], "2026-07-31")["judged_weeks"] == {"upper": 0, "lower": 0, "no_list": 0}


def test_the_count_refuses_to_answer_from_no_files(block):
    lay_out(block, FIRST)
    with pytest.raises(ValueError, match="no built circuit file"):
        cc.verdict_mark_counts(SESSIONS, SESSIONS[0], SESSIONS[FIRST])


def test_the_real_data_side_hands_the_verdict_that_count(block):
    build(block, FIRST + 5)
    got = rfl.M4Provider(block / "work").circuit_marks_removed(SESSIONS, SESSIONS[FIRST], SESSIONS[FIRST + 5])
    assert got["judged_weeks"] == {"upper": 6, "lower": 6, "no_list": 0}


@pytest.mark.parametrize("answer", ["counts", "fails", "none"])
def test_the_verdict_rows_carry_the_count_and_its_failure_changes_nothing(tmp_path, monkeypatch, answer):
    weeks = [pd.Timestamp("2027-01-08")]
    sessions = pd.bdate_range("2027-01-04", "2027-03-31")
    rows = pd.DataFrame({"symbol": ["S1"], "y_net": [0.01], "exit_kind": ["HORIZON"], "cost_entry": [0.001], "impact_rt": [0.001]})

    class Log:
        def require_clean(self):
            pass

        def counted_weeks(self):
            return weeks

        def _of(self, *a, **kw):
            return [1]

        def read_outcome(self, w, h):
            return rows.copy()

        def pending_symbols(self, w, h):
            return []

    class Provider:
        def sessions(self):
            return sessions

        def adjusted_last_date(self):
            return sessions[-1]

    seen = []

    def count(self, got_sessions, first, last):
        seen.append((first, last))
        if answer == "fails":
            raise OSError("disk")
        return {"judged_weeks": {"upper": 1}}

    if answer != "none":
        Provider.circuit_marks_removed = count
    monkeypatch.setattr(fl, "COUNTED_WEEKS_NEEDED", 1)
    out = fl.verdict_rows(Log(), Provider(), 20)
    pd.testing.assert_frame_equal(out["line1"], rows)
    assert out["unresolved"] == 0 and len(out["line2"]) == 1
    if answer == "counts":
        assert out["circuit_marks_removed"] == {"judged_weeks": {"upper": 1}}
        assert seen == [(weeks[0], sessions[sessions.get_indexer(weeks)[0] + 21])]
    else:
        assert "not_available" in out["circuit_marks_removed"]


# ------------------------------------------------------------------------------------------------- the comparison script
def old_and_new(w, monkeypatch, upto=FIRST + 5):
    """old: built without the rule; new: with it."""
    lay_out(w, upto)
    with monkeypatch.context() as m:
        m.setattr(cc, "NO_BAND_RULE_FROM", pd.Timestamp("2100-01-01"))
        m.setattr(cc, "CIRCUIT_FEATURES_DIR", w / "old")
        (w / "old").mkdir()
        cc.run_circuits_pipeline(resume=False, list_orphans_only=True)
    cc.run_circuits_pipeline(resume=False, list_orphans_only=True)
    return w / "old", w / "features", w / "bhav"


def test_the_comparison_passes_on_the_rule_and_writes_nothing(block, monkeypatch, capsys):
    old, new, bhav = old_and_new(block, monkeypatch)
    stamps = {p: p.stat().st_mtime_ns for p in block.rglob("*") if p.is_file()}
    wrong, counts = cmp.compare(old, new, bhav)
    assert wrong == [] and counts == {"removed": {"upper": 6, "lower": 6}, "kept": {"upper": 6, "lower": 6}}
    assert cmp.main(["--old", str(old), "--new", str(new), "--bhavcopy", str(bhav)]) == 0 and "PASSED" in capsys.readouterr().out
    assert stamps == {p: p.stat().st_mtime_ns for p in block.rglob("*") if p.is_file()}


def edit(folder, symbol, day, column, value):
    path = folder / f"{symbol}.parquet"
    x = pd.read_parquet(path)
    x.loc[x["date"] == pd.Timestamp(day), column] = value
    x.to_parquet(path)


@pytest.mark.parametrize("symbol,day,column,value,message", [
    ("BBB", SESSIONS[FIRST], "hit_upper_circuit", 0.0, "does not show a move under"),
    ("CCC", SESSIONS[FIRST], "hit_upper_circuit", 0.0, "not a no-band row"),
    ("AAA", SESSIONS[FIRST - 1], "hit_upper_circuit", 0.0, "before 2026-08-03"),
    ("AAA", SESSIONS[FIRST], "hit_upper_circuit", 1.0, "still there"),
    ("AAA", SESSIONS[FIRST], "hit_lower_circuit", np.nan, "not from 1 to 0"),
    ("AAA", SESSIONS[FIRST], "price_band_pct", 5.0, "column other than"),
])
def test_the_comparison_fails_on_any_other_change(block, monkeypatch, symbol, day, column, value, message):
    old, new, bhav = old_and_new(block, monkeypatch)
    edit(new, symbol, day, column, value)
    assert any(message in line for line in cmp.compare(old, new, bhav)[0])


def test_the_comparison_fails_on_a_missing_file_or_an_empty_old_folder(block, monkeypatch):
    old, new, bhav = old_and_new(block, monkeypatch)
    (new / "CCC.parquet").unlink()
    assert any("same files" in line for line in cmp.compare(old, new, bhav)[0])
    (block / "empty").mkdir()
    assert cmp.compare(block / "empty", new, bhav)[0]


def test_the_comparison_fails_when_the_old_folder_is_the_new_one(block, monkeypatch, capsys):
    old, new, bhav = old_and_new(block, monkeypatch)
    for same in (new, new / ".." / new.name):
        wrong, _ = cmp.compare(same, new, bhav)
        assert len(wrong) == 1 and "same folder" in wrong[0]
    assert cmp.main(["--old", str(new), "--new", str(new), "--bhavcopy", str(bhav)]) == 1 and "PASSED" not in capsys.readouterr().out


def test_the_comparison_fails_when_nothing_was_removed(block, monkeypatch):
    old, new, bhav = old_and_new(block, monkeypatch)
    (block / "after").mkdir()
    for p in new.glob("*.parquet"):
        (block / "after" / p.name).write_bytes(p.read_bytes())          # a copy made after the rebuild
    wrong, counts = cmp.compare(block / "after", new, bhav)
    assert wrong == ["no mark was removed: --old must be the copy made before the rebuild"] and sum(counts["removed"].values()) == 0


# ------------------------------------------------------------------------------------------------- the Stage 10 check's own rule
def test_the_verify_script_rebuilds_the_same_marks_from_the_raw_files(block, monkeypatch):
    build(block, FIRST + 5)
    monkeypatch.setattr(v10, "SEC_LIST_DIR", block / "bands")
    monkeypatch.setattr(v10, "BHAVCOPY_DIR", block / "bhav")
    v10.marks_the_rule_removes.cache_clear()
    sessions = pd.DatetimeIndex(pd.to_datetime(SESSIONS))
    bands, (hits, hit_days) = cc.load_band_files(block / "bands"), cc.load_hit_files(block / "hits")
    for s in SYMS:
        feats = built(s)
        expected = v10.independent_expected(bands[bands["SYMBOL"] == s], hits[hits["SYMBOL"] == s], hit_days, sessions,
                                            pd.DatetimeIndex(feats["date"]), s)
        assert v10.recompute_violations(feats, expected) == 0
    assert v10.marks_the_rule_removes(sessions[FIRST], sessions[FIRST - 1]) == {"H": {"AAA", "CCC"} - {"CCC"}, "L": {"AAA"}}
    v10.marks_the_rule_removes.cache_clear()


@pytest.mark.parametrize("prev,high,low", [(940.0, 1032.59, 847.41), (20.0, 21.97, 18.03), (40.0, 43.94, 36.06), (1100.0, 1208.35, 991.65)])
def test_the_two_checkers_keep_an_exact_985_move_too(tmp_path, monkeypatch, prev, high, low):
    for n in ("bands", "bhav"):
        (tmp_path / n).mkdir()
    day, before = pd.Timestamp("2026-08-05"), pd.Timestamp("2026-08-04")
    pd.DataFrame([{"SYMBOL": "AAA", "SERIES": "EQ", "IS_NO_BAND": True}]).to_parquet(tmp_path / "bands" / "2026-08-04.parquet")
    pd.DataFrame([{"SYMBOL": "AAA", "SERIES": "EQ", "PREV_CLOSE": prev, "HIGH": high, "LOW": low}]).to_parquet(tmp_path / "bhav" / "2026-08-05.parquet")
    monkeypatch.setattr(v10, "SEC_LIST_DIR", tmp_path / "bands")
    monkeypatch.setattr(v10, "BHAVCOPY_DIR", tmp_path / "bhav")
    v10.marks_the_rule_removes.cache_clear()
    assert v10.marks_the_rule_removes(day, before) == {"H": frozenset(), "L": frozenset()}
    v10.marks_the_rule_removes.cache_clear()
    moves = cmp.Moves(tmp_path / "bhav")
    assert moves.under(day, "AAA", "upper") is False and moves.under(day, "AAA", "lower") is False


# ------------------------------------------------------------------------------------------------- the forward log's question
@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setattr(rdr, "state_dir", lambda: tmp_path)
    monkeypatch.setattr(rec, "missing_sessions", lambda upto: [])
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    monkeypatch.setattr(rec, "ROOT", repo)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    for name, sub in rec.INPUT_DIRS.items():
        (tmp_path / sub).mkdir(parents=True)
        if name != "circuits":
            (tmp_path / sub / "AAA.parquet").write_bytes(name.encode())
    return tmp_path


def marks(state, *rows):
    """rows: (date, upper, lower, band status missing). Writes the circuit file and the record of a finished run over it."""
    pd.DataFrame([{"date": pd.Timestamp(d), "hit_upper_circuit": u, "hit_lower_circuit": low, "is_missing_circuit_band": m}
                  for d, u, low, m in rows]).to_parquet(state / rec.OUTPUT_DIRS["circuits"] / "AAA.parquet")
    rec.write(date(2026, 8, 28), "daily", ["fii_dii"])


def commit(state, text):
    repo = state / "repo"
    (repo / rec.ACKNOWLEDGED).write_text(text, encoding="utf-8")
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "core.hooksPath=none"]
    subprocess.run([*git, "add", rec.ACKNOWLEDGED], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "ack"], check=True)


def test_a_mark_of_unknown_band_status_refuses_and_names_the_day(state):
    marks(state, ("2026-08-05", 1.0, 0.0, True), ("2026-08-07", 0.0, 1.0, True), ("2026-08-06", 1.0, 0.0, False))
    why, lost = rec.problem()
    assert "2026-08-05, 2026-08-07" in why and "2026-08-06" not in why and rec.ACKNOWLEDGED in why and lost == []


def test_unmarked_rows_and_days_before_3_august_do_not_refuse(state):
    marks(state, ("2026-07-31", 1.0, 1.0, True), ("2026-08-05", 0.0, 0.0, True), ("2026-08-06", np.nan, np.nan, True),
          ("2026-08-07", 1.0, 0.0, False))
    assert rec.problem() == (None, ["fii_dii"])


def test_the_committed_line_lets_that_day_pass_and_is_noted(state):
    marks(state, ("2026-08-03", 1.0, 0.0, True))
    commit(state, "# head\n2026-08-03 NSE never published the list\n")
    assert rec.problem() == (None, ["fii_dii", "band list unknown 2026-08-03"])
    marks(state, ("2026-08-03", 1.0, 0.0, True), ("2026-08-04", 0.0, 1.0, True))
    why = rec.problem()[0]
    assert "2026-08-04" in why and "2026-08-03" not in why


def test_an_uncommitted_line_or_one_without_a_reason_counts_for_nothing(state):
    marks(state, ("2026-08-03", 1.0, 0.0, True))
    commit(state, "2026-08-03\n# 2026-08-03 commented out\n")
    assert rec.problem()[0]
    (state / "repo" / rec.ACKNOWLEDGED).write_text("2026-08-03 not committed\n", encoding="utf-8")
    assert rec.problem()[0]


def test_circuit_files_that_cannot_be_read_refuse(state):
    (state / rec.OUTPUT_DIRS["circuits"] / "AAA.parquet").write_bytes(b"not parquet")
    rec.write(date(2026, 8, 28), "daily")
    assert "cannot be checked" in rec.problem()[0]


def test_the_shipped_acknowledgement_file_acknowledges_nothing_and_is_in_the_watched_code():
    text = (Path(rec.__file__).resolve().parents[1] / rec.ACKNOWLEDGED).read_text(encoding="utf-8")
    assert all(line.startswith("#") or not line.strip() for line in text.splitlines())
    assert rec.ACKNOWLEDGED.split("/")[0] in fl.WATCHED_CODE


def test_a_late_decide_is_still_recorded_as_missed_while_the_question_is_refused(tmp_path):
    spec = importlib.util.spec_from_file_location("r24_core_for_amend6", Path(__file__).with_name("test_R24-1_forward_log.py"))
    A = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(A)
    w = A.make_world(tmp_path)

    class Refusing(A.FakeProvider):
        def require_refresh(self, day=None, at_least=False):
            raise fl.Refused("circuit mark(s) with an unknown band status")

    w["clock"].set("2027-01-11 09:00:01")
    with pytest.raises(fl.LateRefused):
        A.run_decide(w, Refusing())
    assert w["log"].blocks()[-1]["kind"] == "missed"


def test_stage_11_expects_exactly_the_removed_marks_to_be_gone(block, monkeypatch):
    from scripts import verify_stage11 as v11
    lay_out(block, FIRST + 1)
    for module, name, folder in ((v11, "PRICE_BAND_HITS_DIR", "hits"), (v10, "SEC_LIST_DIR", "bands"), (v10, "BHAVCOPY_DIR", "bhav")):
        monkeypatch.setattr(module, name, block / folder)
    monkeypatch.setattr(v11, "trading_sessions", lambda: list(SESSIONS))
    v10.marks_the_rule_removes.cache_clear()
    assert v11.raw_hit_day(pd.Timestamp(SESSIONS[FIRST])) == (True, {"BBB", "CCC"}, {"BBB", "CCC"})
    assert v11.raw_hit_day(pd.Timestamp(SESSIONS[FIRST - 1])) == (True, set(SYMS), set(SYMS))
    v10.marks_the_rule_removes.cache_clear()
