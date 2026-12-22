"""R26c: adjust_prices on the daily path equals a full rebuild. Synthetic bhavcopy and action files in tmp dirs; nothing under data/."""
import json
from datetime import date

import numpy as np
import pandas as pd
import pytest

from data import adjust_prices as ap
from data import incremental as inc

SESSIONS = [d.date() for d in pd.bdate_range("2026-01-05", "2026-02-27") if d.date() != date(2026, 1, 26)]      # a holiday gap
SYMS = ["AAA", "BBB", "CCC", "DDD", "EEE", "FFF"]


class Log:
    def __init__(self):
        self.lines = []

    def info(self, m):
        self.lines.append(("info", m))

    def warning(self, m):
        self.lines.append(("warning", m))


def bhav(day, symbols=SYMS, skip=()):
    i = SESSIONS.index(day)
    rows = []
    for k, s in enumerate(symbols):
        if (s, day) in skip:
            continue
        base = 100.0 + 10 * k + i * 0.37 + (k * 3 + i) % 5 * 0.11
        rows.append(dict(SYMBOL=s, SERIES="EQ", DATE=pd.Timestamp(day), OPEN=base, HIGH=base + 2, LOW=base - 2, CLOSE=base + 0.5, LAST=base + 0.4, PREV_CLOSE=base - 0.3,
                         VOLUME=1000.0 + 13 * i + k))
        rows.append(dict(SYMBOL=s, SERIES="BE", DATE=pd.Timestamp(day), OPEN=1.0, HIGH=1.0, LOW=1.0, CLOSE=1.0, LAST=1.0, PREV_CLOSE=1.0, VOLUME=1.0))
    return pd.DataFrame(rows)


def write_actions(actions_dir, symbol, rows):
    pd.DataFrame(rows, columns=["ex_date", "adjustment_factor", "action_type"]).assign(parse_confidence="high").to_parquet(actions_dir / f"{symbol}.parquet")


@pytest.fixture
def world(tmp_path, monkeypatch):
    b, a, o = tmp_path / "bhav", tmp_path / "actions", tmp_path / "adjusted"
    for d in (b, a, o):
        d.mkdir()
    monkeypatch.setattr(ap, "BHAVCOPY_DIR", b)
    monkeypatch.setattr(ap, "ACTIONS_DIR", a)
    monkeypatch.setattr(ap, "OUTPUT_DIR", o)
    write_actions(a, "AAA", [])
    write_actions(a, "BBB", [(pd.Timestamp("2026-02-02"), 0.5, "split")])           # an old, already applied split
    write_actions(a, "CCC", [(pd.Timestamp("2026-02-20"), 0.2, "bonus")])
    for s in ("DDD", "EEE", "FFF"):
        write_actions(a, s, [])
    return b, a, o


def put(b, days, **kw):
    for d in days:
        bhav(d, **kw).to_parquet(b / f"{d.isoformat()}.parquet")


def run_full(world, monkeypatch, tmp_path, days, out_name):
    """Runs the module's own full path (main) on a bhavcopy dir holding only `days`."""
    b, a, o = world
    stage = tmp_path / f"stage_{out_name}"
    stage.mkdir()
    for d in days:
        (stage / f"{d.isoformat()}.parquet").write_bytes((b / f"{d.isoformat()}.parquet").read_bytes())
    out = tmp_path / out_name
    monkeypatch.setattr(ap, "BHAVCOPY_DIR", stage)
    monkeypatch.setattr(ap, "OUTPUT_DIR", out)
    out.mkdir()
    ap.main([])
    monkeypatch.setattr(ap, "BHAVCOPY_DIR", b)
    monkeypatch.setattr(ap, "OUTPUT_DIR", o)
    return out


def same(dir_a, dir_b):
    fa, fb = sorted(p.name for p in dir_a.glob("*.parquet")), sorted(p.name for p in dir_b.glob("*.parquet"))
    assert fa == fb
    for n in fa:
        pd.testing.assert_frame_equal(pd.read_parquet(dir_a / n), pd.read_parquet(dir_b / n), check_exact=True)


def test_one_incremental_day_equals_a_full_rebuild(world, monkeypatch, tmp_path):
    b, a, o = world
    D = SESSIONS[30]
    put(b, SESSIONS[:31])
    prev_out = run_full(world, monkeypatch, tmp_path, SESSIONS[:30], "through_prev")
    for f in prev_out.iterdir():
        (o / f.name).write_bytes(f.read_bytes())
    r = ap.incremental_update(D, frozenset(), Log())
    assert r["appended"] == len(SYMS) and r["full"] == 0, r
    same(o, run_full(world, monkeypatch, tmp_path, SESSIONS[:31], "through_D"))
    assert inc.read_watermark(o) == D


def test_the_full_path_writes_the_watermark(world, monkeypatch, tmp_path):
    b, a, o = world
    put(b, SESSIONS[:5])
    out = run_full(world, monkeypatch, tmp_path, SESSIONS[:5], "w")
    assert inc.read_watermark(out) == SESSIONS[4]


def equivalence(world, monkeypatch, tmp_path, i, *, changed=frozenset(), skip=(), extra=None, prepare=None):
    """Full rebuild through SESSIONS[i-1], then the incremental run for SESSIONS[i]; the result must equal a full rebuild through SESSIONS[i]."""
    b, a, o = world
    put(b, SESSIONS[: i + 1], skip=skip)
    prev_out = run_full(world, monkeypatch, tmp_path, SESSIONS[:i], "prev")
    for f in prev_out.iterdir():
        (o / f.name).write_bytes(f.read_bytes())
    if prepare:
        prepare()
    log = Log()
    r = ap.incremental_update(SESSIONS[i], changed, log)
    ref = run_full(world, monkeypatch, tmp_path, SESSIONS[: i + 1], "ref")
    same(o, ref)
    return r, log


def test_a_symbol_with_a_split_on_d_takes_the_full_path_and_still_equals(world, monkeypatch, tmp_path):
    b, a, o = world
    i = SESSIONS.index(date(2026, 2, 20))
    r, _ = equivalence(world, monkeypatch, tmp_path, i)                              # CCC's bonus is ex on D and nobody told the job it changed
    assert r["reasons"] == {"CCC": "an action became reached on this day"} and r["full"] == 1 and r["appended"] == len(SYMS) - 1


def test_a_changed_symbol_is_recomputed_in_full_even_when_nothing_looks_different(world, monkeypatch, tmp_path):
    r, _ = equivalence(world, monkeypatch, tmp_path, 30, changed=frozenset({"AAA", "BBB"}))
    assert set(r["reasons"]) == {"AAA", "BBB"} and r["full"] == 2


def test_a_changed_symbol_with_a_newly_filed_action_gets_the_new_history(world, monkeypatch, tmp_path):
    b, a, o = world

    def newly():
        write_actions(a, "DDD", [(pd.Timestamp("2026-01-12"), 0.1, "split")])      # the refresh step filed a past action after the last build
    r, _ = equivalence(world, monkeypatch, tmp_path, 30, changed=frozenset({"DDD"}), prepare=newly)
    out = pd.read_parquet(world[2] / "DDD.parquet")
    assert out["ADJUSTMENT_APPLIED"].sum() == SESSIONS.index(date(2026, 1, 12)) and r["full"] == 1


def test_a_symbol_with_no_row_today_is_untouched_never_zero_filled(world, monkeypatch, tmp_path):
    d = SESSIONS[30]
    r, _ = equivalence(world, monkeypatch, tmp_path, 30, skip={("EEE", d)})
    out = pd.read_parquet(world[2] / "EEE.parquet")
    assert out["DATE"].max() < pd.Timestamp(d) and r["untouched"] == 1 and not (out.select_dtypes("number") == 0).any().any()


def test_the_first_day_after_a_holiday_gap(world, monkeypatch, tmp_path):
    i = SESSIONS.index(date(2026, 1, 27))                                            # 26 Jan is not in the calendar
    r, _ = equivalence(world, monkeypatch, tmp_path, i)
    assert r["full"] == 0


def test_a_symbol_entering_on_d_is_built_from_the_archive(world, monkeypatch, tmp_path):
    b, a, o = world
    write_actions(a, "NEW", [])
    i = 30
    all_syms = [*SYMS, "NEW"]
    for d in SESSIONS[: i + 1]:
        bhav(d, symbols=all_syms if d == SESSIONS[i] else SYMS).to_parquet(b / f"{d.isoformat()}.parquet")
    prev_out = run_full(world, monkeypatch, tmp_path, SESSIONS[:i], "prev")
    for f in prev_out.iterdir():
        (o / f.name).write_bytes(f.read_bytes())
    r = ap.incremental_update(SESSIONS[i], frozenset(), Log())
    assert r["reasons"]["NEW"] == "no adjusted file yet" and len(pd.read_parquet(o / "NEW.parquet")) == 1
    same(o, run_full(world, monkeypatch, tmp_path, SESSIONS[: i + 1], "ref"))


def test_a_symbol_that_left_keeps_its_file_untouched(world, monkeypatch, tmp_path):
    b, a, o = world
    d = SESSIONS[30]
    syms = [s for s in SYMS if s != "FFF"]
    for x in SESSIONS[:30]:
        bhav(x).to_parquet(b / f"{x.isoformat()}.parquet")
    bhav(d, symbols=syms).to_parquet(b / f"{d.isoformat()}.parquet")
    prev_out = run_full(world, monkeypatch, tmp_path, SESSIONS[:30], "prev")
    for f in prev_out.iterdir():
        (o / f.name).write_bytes(f.read_bytes())
    before = (o / "FFF.parquet").read_bytes()
    r = ap.incremental_update(d, frozenset(), Log())
    assert (o / "FFF.parquet").read_bytes() == before and r["untouched"] == 1
    same(o, run_full(world, monkeypatch, tmp_path, SESSIONS[:31], "ref"))


def test_a_rerun_does_not_append_the_day_twice(world, monkeypatch, tmp_path):
    b, a, o = world
    r1, _ = equivalence(world, monkeypatch, tmp_path, 30)
    r2 = ap.incremental_update(SESSIONS[30], frozenset(), Log())
    assert r2["appended"] == len(SYMS) and r2["full"] == 0
    same(o, tmp_path / "ref")


def test_a_gap_in_the_watermark_runs_everything_in_full_and_says_why(world, monkeypatch, tmp_path):
    b, a, o = world
    put(b, SESSIONS[:31])
    prev_out = run_full(world, monkeypatch, tmp_path, SESSIONS[:29], "prev")          # the day before D was never built
    for f in prev_out.iterdir():
        (o / f.name).write_bytes(f.read_bytes())
    log = Log()
    r = ap.incremental_update(SESSIONS[30], frozenset(), log)
    assert r["full"] == len(SYMS) and r["appended"] == 0 and all("gap" in v for v in r["reasons"].values())
    same(o, run_full(world, monkeypatch, tmp_path, SESSIONS[:31], "ref"))


def test_no_watermark_means_a_full_rebuild(world, monkeypatch, tmp_path):
    b, a, o = world
    put(b, SESSIONS[:31])
    prev_out = run_full(world, monkeypatch, tmp_path, SESSIONS[:30], "prev")
    for f in prev_out.iterdir():
        (o / f.name).write_bytes(f.read_bytes())
    (o / inc.WATERMARK).unlink()
    r = ap.incremental_update(SESSIONS[30], frozenset(), Log())
    assert r["full"] == len(SYMS) and all("no watermark" in v for v in r["reasons"].values())
    same(o, run_full(world, monkeypatch, tmp_path, SESSIONS[:31], "ref"))


def test_a_file_that_does_not_end_at_the_previous_session_takes_the_full_path_for_that_symbol(world, monkeypatch, tmp_path):
    b, a, o = world

    def damage():
        f = pd.read_parquet(o / "BBB.parquet")
        f[f["DATE"] < f["DATE"].max()].to_parquet(o / "BBB.parquet")               # one trailing row lost
    r, _ = equivalence(world, monkeypatch, tmp_path, 30, prepare=damage)
    assert "BBB" in r["reasons"] and r["full"] == 1


def test_the_changed_file_must_be_for_the_day(tmp_path):
    p = tmp_path / "c.json"
    inc.write_changed_file(p, "2026-02-12", ["B", "A", "A"])
    assert inc.read_changed_file(p, "2026-02-12") == frozenset({"A", "B"})
    with pytest.raises(ValueError):
        inc.read_changed_file(p, "2026-02-13")
    p.write_text("{")
    with pytest.raises(ValueError):
        inc.read_changed_file(p, "2026-02-12")


def test_the_cli_incremental_needs_a_day_and_a_changed_file(world):
    with pytest.raises(SystemExit):
        ap.main(["--incremental"])


def test_the_cli_adds_every_rescaled_symbol_to_the_changed_file_for_the_later_steps(world, monkeypatch, tmp_path):
    b, a, o = world
    i = SESSIONS.index(date(2026, 2, 20))                        # CCC's bonus, announced long ago, takes effect on D
    put(b, SESSIONS[: i + 1])
    for f in run_full(world, monkeypatch, tmp_path, SESSIONS[:i], "prev").iterdir():
        (o / f.name).write_bytes(f.read_bytes())
    changed = tmp_path / "changed.json"
    inc.write_changed_file(changed, SESSIONS[i], ["AAA"])
    ap.main(["--incremental", "--day", SESSIONS[i].isoformat(), "--changed-file", str(changed)])
    assert inc.read_changed_file(changed, SESSIONS[i]) == {"AAA", "CCC"}


# ------------------------------------------------------------------------------------------ round 2: files that end early are normal
def no_archive(monkeypatch):
    def boom(symbols):
        raise AssertionError(f"the archive was read for {sorted(symbols)}")
    monkeypatch.setattr(ap, "load_symbols_bhavcopy", boom)


def gone(symbol, first, last):
    """skip set: `symbol` has no rows on sessions first..last."""
    return {(symbol, d) for d in SESSIONS[first: last + 1]}


def test_a_delisted_symbol_is_untouched_and_the_archive_is_never_read(world, monkeypatch, tmp_path):
    no_archive(monkeypatch)
    r, _ = equivalence(world, monkeypatch, tmp_path, 30, skip=gone("EEE", 10, 30))
    assert r["untouched"] == 1 and r["full"] == 0 and r["reasons"] == {} and r["appended"] == len(SYMS) - 1


def test_a_suspended_symbol_that_resumes_on_d_is_appended(world, monkeypatch, tmp_path):
    no_archive(monkeypatch)
    r, _ = equivalence(world, monkeypatch, tmp_path, 30, skip=gone("EEE", 20, 29))
    assert r["full"] == 0 and r["appended"] == len(SYMS)


def test_an_action_reached_during_the_gap_is_applied_when_trading_resumes(world, monkeypatch, tmp_path):
    b, a, o = world

    def filed():                                        # filed after the last build, ex date inside the gap, and nobody listed it as changed
        write_actions(a, "EEE", [(pd.Timestamp(SESSIONS[25]), 0.5, "split")])
    r, _ = equivalence(world, monkeypatch, tmp_path, 30, skip=gone("EEE", 20, 29), prepare=filed)
    assert r["reasons"] == {"EEE": "an action became reached since the symbol's last row"} and r["full"] == 1


def test_an_action_reached_on_d_rescales_a_symbol_that_has_no_row_today(world, monkeypatch, tmp_path):
    b, a, o = world
    write_actions(a, "EEE", [(pd.Timestamp(SESSIONS[30]), 0.5, "split")])
    no_archive(monkeypatch)
    r, _ = equivalence(world, monkeypatch, tmp_path, 30, skip=gone("EEE", 20, 30))
    assert list(r["reasons"]) == ["EEE"] and r["full"] == 1


def test_a_truncated_file_still_takes_the_full_path(world, monkeypatch, tmp_path):
    b, a, o = world

    def cut():
        pd.read_parquet(o / "EEE.parquet").iloc[:-3].to_parquet(o / "EEE.parquet")
    r, _ = equivalence(world, monkeypatch, tmp_path, 30, skip=gone("EEE", 20, 30), prepare=cut)
    assert r["reasons"] == {"EEE": "the adjusted file differs from the recorded rows"} and r["full"] == 1


def test_without_a_record_the_file_is_not_trusted(world, monkeypatch, tmp_path):
    b, a, o = world
    r, _ = equivalence(world, monkeypatch, tmp_path, 30, prepare=lambda: (o / inc.ROWS).unlink())
    assert r["full"] == len(SYMS) and set(r["reasons"].values()) == {"no record of the file's rows"}


def test_a_symbol_that_never_traded_does_not_send_every_day_to_the_archive(world, monkeypatch, tmp_path):
    b, a, o = world
    write_actions(a, "NEVER", [])
    no_archive(monkeypatch)
    r, _ = equivalence(world, monkeypatch, tmp_path, 30)
    assert r["reasons"] == {} and r["untouched"] == 1


def test_the_next_day_trusts_what_the_incremental_run_recorded(world, monkeypatch, tmp_path):
    b, a, o = world
    r, _ = equivalence(world, monkeypatch, tmp_path, 30, skip=gone("EEE", 10, 31))
    put(b, SESSIONS[31:32], skip=gone("EEE", 10, 31))
    no_archive(monkeypatch)
    r = ap.incremental_update(SESSIONS[31], frozenset(), Log())
    assert r["reasons"] == {} and r["untouched"] == 1
