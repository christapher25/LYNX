"""R26c TESTER: crashes between writes, a damaged row record, and late changes to old input files. Synthetic data only."""
import json

import pandas as pd
import pytest

from data import adjust_prices as ap
from data import incremental as inc
from features.blocks import delivery as dv
from tests import test_R26c_delivery_incremental as D
from tests.test_R26c_adjust_incremental import SESSIONS, SYMS, Log, put, run_full, same, world, write_actions  # noqa: F401

SPLIT = SESSIONS.index(__import__("datetime").date(2026, 2, 20))          # CCC's bonus, announced long ago, takes effect


def _start(world, monkeypatch, tmp_path, i, **kw):
    """Bhavcopy through i on disk, adjusted files as a full rebuild through i-1 left them; returns the full rebuild through i."""
    b, a, o = world
    put(b, SESSIONS[: i + 1], **kw)
    for f in run_full(world, monkeypatch, tmp_path, SESSIONS[:i], "prev").iterdir():
        (o / f.name).write_bytes(f.read_bytes())
    return run_full(world, monkeypatch, tmp_path, SESSIONS[: i + 1], "ref")


def _cli(world, tmp_path, i, symbols=("AAA",)):
    changed = tmp_path / "changed.json"
    if not changed.exists():
        inc.write_changed_file(changed, SESSIONS[i], list(symbols))
    ap.main(["--incremental", "--day", SESSIONS[i].isoformat(), "--changed-file", str(changed)])
    return inc.read_changed_file(changed, SESSIONS[i])


class Crash(Exception):
    pass


@pytest.mark.parametrize("survive", range(len(SYMS)))
def test_a_crash_after_any_number_of_files_then_a_rerun_equals_the_full_rebuild(world, monkeypatch, tmp_path, survive):
    ref = _start(world, monkeypatch, tmp_path, SPLIT)
    real, count = ap.write_parquet_atomic, []

    def dying(frame, path):
        if len(count) == survive:
            raise Crash
        count.append(path)
        real(frame, path)
    monkeypatch.setattr(ap, "write_parquet_atomic", dying)
    with pytest.raises(Crash):
        _cli(world, tmp_path, SPLIT)
    monkeypatch.setattr(ap, "write_parquet_atomic", real)
    monkeypatch.setattr(ap, "load_symbols_bhavcopy", lambda s: (_ for _ in ()).throw(AssertionError(f"archive read for {sorted(s)}")))
    assert "CCC" in _cli(world, tmp_path, SPLIT)                              # the later steps still hear of the rescaled history
    monkeypatch.undo()                                                        # `same` needs no patch; the fixture's folders are read by path
    same(tmp_path / "adjusted", ref)


@pytest.mark.parametrize("target", ["write_rows", "write_watermark", "write_changed_file"])
def test_a_crash_at_any_of_the_closing_writes_then_a_rerun_equals_and_still_lists_the_split(world, monkeypatch, tmp_path, target):
    ref = _start(world, monkeypatch, tmp_path, SPLIT)
    inc.write_changed_file(tmp_path / "changed.json", SESSIONS[SPLIT], ["AAA"])
    real = getattr(inc, target)
    monkeypatch.setattr(inc, target, lambda *a, **k: (_ for _ in ()).throw(Crash()))
    with pytest.raises(Crash):
        _cli(world, tmp_path, SPLIT)
    monkeypatch.setattr(inc, target, real)
    assert "CCC" in _cli(world, tmp_path, SPLIT)
    same(world[2], ref)


@pytest.mark.parametrize("damage", [b"", b"{", b"[1, 2]", b"null", b"\xff\xfe\x00", b'{"AAA": "x", "BBB": [1], "CCC": null, "DDD": [0, null]}'])
def test_a_damaged_row_record_rebuilds_and_never_appends_blindly(world, monkeypatch, tmp_path, damage):
    ref = _start(world, monkeypatch, tmp_path, 30)
    (world[2] / inc.ROWS).write_bytes(damage)
    r = ap.incremental_update(SESSIONS[30], frozenset(), Log())
    assert r["appended"] == 0 and r["full"] == len(SYMS), r
    same(world[2], ref)
    assert set(json.loads((world[2] / inc.ROWS).read_text())) == set(SYMS)      # and the record is whole again


@pytest.mark.xfail(strict=True, reason="R26c TESTER F1: adjust_prices does not notice a changed old bhavcopy file")
def test_a_corrected_old_bhavcopy_file_reaches_the_adjusted_history(world, monkeypatch, tmp_path):
    b = world[0]
    _start(world, monkeypatch, tmp_path, 30)
    f = b / f"{SESSIONS[10].isoformat()}.parquet"
    old = pd.read_parquet(f)
    old.loc[old.SERIES == "EQ", "CLOSE"] += 1.0                               # re-ingested with a correction
    old.to_parquet(f)
    ref = run_full(world, monkeypatch, tmp_path, SESSIONS[:31], "corrected")
    ap.incremental_update(SESSIONS[30], frozenset(), Log())
    same(world[2], ref)


@pytest.mark.xfail(strict=True, reason="R26c TESTER F1: delivery does not notice a delivery file that arrives late for an earlier day")
def test_a_delivery_file_that_arrives_late_fills_its_own_day(tmp_path, monkeypatch):
    for name in ("adjusted", "delivery", "features"):
        (tmp_path / name).mkdir()
    for attr, value in (("ADJUSTED_PRICES_DIR", "adjusted"), ("DELIVERY_DIR", "delivery"), ("DELIVERY_FEATURES_DIR", "features"),
                        ("DELIVERY_FEATURES_CHECKPOINT", "ck.json")):
        monkeypatch.setattr(dv, attr, tmp_path / value)
    monkeypatch.setattr(dv, "list_universe_symbols", lambda: list(D.SYMS))
    late = tmp_path / "delivery" / f"{D.SESSIONS[39].isoformat()}.parquet"
    D.lay_out(tmp_path, 39)
    late.unlink()                                                             # not there on its day
    dv.run_delivery_pipeline(resume=False, list_orphans_only=True)
    D.lay_out(tmp_path, 40)                                                   # day 40 arrives, and so does day 39's file
    dv.run_delivery_incremental(D.SESSIONS[40], frozenset())
    D.same(dv.DELIVERY_FEATURES_DIR, D.reference(tmp_path, monkeypatch, 40))
