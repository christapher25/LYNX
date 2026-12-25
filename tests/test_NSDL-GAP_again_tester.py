"""TESTER, fix/nsdl-gap f0fc65a: trying to break the second ask of NSDL. Fakes and temporary folders only (TEST DATA)."""
from datetime import date, datetime

import pandas as pd
import pytest

from scripts import refresh_record as rec
from scripts import run_data_refresh as rdr
from scripts import run_data_refresh_daily as daily
from test_DECIDE_GATE import D, Gated, why
from test_R26_daily_refresh import IST

NSDL = "nsdl_fpi"
MODULE = "data.ingest_nsdl_fpi"
BEFORE = date(2026, 12, 7)                       # the session before D: its figure is the late one


class Nsdl:
    """The world's NSDL ingester writing real parquet files. `figures`: what NSDL publishes now."""

    def __init__(self, world):
        self.world, self.figures = world, {"2026-12-04": 1.0}
        write = world._write_step

        def step(s, args):
            write(s, args)
            if s.name == NSDL:
                (world.dirs[NSDL] / f"{D:%Y-%m}.parquet").unlink(missing_ok=True)
                pd.DataFrame({"DATE": pd.to_datetime(list(self.figures)), "ASSET": "Equity", "ROUTE": "Sub-total",
                              "NET_CR": list(self.figures.values())}).to_parquet(world.dirs[NSDL] / f"{D:%Y-%m}.parquet")
        world._write_step = step


@pytest.fixture
def world(tmp_path, monkeypatch):
    w = Gated(tmp_path, monkeypatch)
    w.nsdl = Nsdl(w)
    monkeypatch.setattr(rec, "no_figure_days", lambda: set())

    def without(T, sessions, folder):          # the real rule on a fixed calendar (the fake bhavcopy files are not parquet)
        from features.blocks import flows
        have = flows.load_fpi_daily(folder).dropna(subset=["net_cr"])
        return None if (pd.to_datetime(have["date"]) == pd.Timestamp(BEFORE)).any() else BEFORE
    monkeypatch.setattr(rec, "day_without_figure", without)
    return w


def finished(w):
    assert w.on(D) == 0 and why() is None
    w.calls.clear(), w.child.clear()
    return w


def final(w, hour=22):
    return w.on(D, "--final-attempt", hour=hour)


def settled(w):
    """A usable record that says NSDL was asked, and the flows block built after the newest figures arrived."""
    assert why() is None and rec.read()["nsdl_final"] is True
    assert rdr.read_state().get(daily.ASKED_AGAIN) is None


class Kill(BaseException):
    pass


def kill_at(monkeypatch, world, point):
    """A stop (not an Exception: nothing may catch it) at one point of the second run. Returns the undo."""
    mp = pytest.MonkeyPatch()

    def die(*a, **k):
        raise Kill()

    def after(obj, name, when=lambda *a, **k: True):
        real = getattr(obj, name)

        def f(*a, **k):
            out = real(*a, **k)
            if when(*a, **k):
                raise Kill()
            return out
        mp.setattr(obj, name, f)

    if point == "note_written":
        after(rdr, "update_state", lambda **k: k.get(daily.ASKED_AGAIN) == str(D))
    elif point == "in_ingester":
        mp.setattr(daily, "_run_ingester", die)
    elif point == "fetched":
        after(daily, "_run_ingester")
    elif point == "checkpoint_written":
        after(rdr, "_write_checkpoint")
    elif point == "record_invalidated":
        after(rec, "invalidate")
    elif point in ("flows", "history_guard"):
        hook = lambda args: die() if world.child and world.child[-1] == point else None          # noqa: E731
        world.during.append(hook)
        mp.setattr(world, "during", world.during)
    elif point == "record_written":
        after(rec, "write")

    def undo():
        mp.undo()
        world.during.clear()
    return undo


ARRIVES = ["note_written", "in_ingester", "fetched", "checkpoint_written", "record_invalidated", "flows", "history_guard", "record_written"]


@pytest.mark.parametrize("point", ARRIVES)
def test_a_kill_anywhere_is_repaired_by_the_next_final_attempt_when_the_figure_arrives(world, monkeypatch, point):
    finished(world)
    world.nsdl.figures[str(BEFORE)] = 2.0
    undo = kill_at(monkeypatch, world, point)
    with pytest.raises(Kill):
        final(world)
    undo()
    world.child.clear()
    built = world.built
    assert final(world, 23) == 0
    settled(world)
    if point == "history_guard":          # flows was rebuilt and noted before the stop
        assert world.child == ["history_guard"]
    elif point != "record_written":
        assert "flows" in world.child and "history_guard" in world.child and world.built > built
    assert "delivery" not in world.child


@pytest.mark.parametrize("point", ["note_written", "in_ingester", "fetched", "record_written"])
def test_a_kill_anywhere_is_repaired_when_nothing_arrives(world, monkeypatch, point):
    finished(world)
    undo = kill_at(monkeypatch, world, point)
    with pytest.raises(Kill):
        final(world)
    undo()
    assert why() is None          # never invalid
    assert final(world, 23) == 0
    settled(world)


@pytest.mark.parametrize("point", ["note_written", "record_written"])
def test_after_a_kill_a_plain_run_while_nsdl_is_down_keeps_the_finished_day(world, monkeypatch, point):
    finished(world)
    undo = kill_at(monkeypatch, world, point)
    with pytest.raises(Kill):
        final(world)
    undo()
    world.fail_step = {MODULE: 1}
    world.on(D, hour=23)
    assert why() is None


def test_the_same_figures_in_a_new_file_are_nothing_new(world):
    finished(world)
    assert final(world) == 0 and world.child == [] and [c[1] for c in world.calls] == [MODULE]
    settled(world)


def test_a_revised_figure_rebuilds_the_flows_block(world):
    finished(world)
    world.nsdl.figures["2026-12-04"] = 9.0
    assert final(world) == 0 and world.child == ["flows", "history_guard"]
    settled(world)


def test_new_figures_with_one_month_failed_record_the_loss_and_rebuild(world):
    finished(world)
    world.nsdl.figures["2026-12-08"] = 3.0
    write = world._write_step

    def half(s, args):
        write(s, args)
        if s.name == NSDL:
            with open(world.manifests / f"{NSDL}.jsonl", "a", encoding="utf-8") as fh:
                fh.write('{"trade_date": "2026-11-01", "status": "failed", "error": "404"}\n')
    world._write_step = half
    assert final(world) == 0 and world.child == ["flows", "history_guard"]
    assert rec.problem(D) == (None, [NSDL]) and rec.read()["nsdl_final"] is True


@pytest.mark.parametrize("arrives", [True, False])
def test_a_record_written_by_the_weekly_run(world, arrives):
    finished(world)
    rec.write(D, "weekly", ["fii_dii"])
    (world.state_dir / rec.DAILY_CHECKPOINT).unlink(missing_ok=True)
    rdr.update_state(last_complete_day=None)
    if arrives:
        world.nsdl.figures[str(BEFORE)] = 2.0
    world.late = {"fii_dii"}          # a real loss: no capture on disk, and none to be had
    (world.dirs["fii_dii"] / f"{D}.parquet").unlink()
    assert final(world) == 0
    settled(world)
    assert world.child == (["flows", "history_guard"] if arrives else [])
    assert rec.problem(D) == (None, ["fii_dii"]) and rec.read()["job"] == ("daily" if arrives else "weekly")


@pytest.mark.parametrize("content", ['{"day": "2026-12-04", "symbols": []}', "not json", None])
def test_a_changed_symbols_file_of_another_day_broken_or_gone(world, content):
    finished(world)
    f = daily.changed_file()
    f.unlink(missing_ok=True) if content is None else f.write_text(content, encoding="utf-8")
    world.nsdl.figures[str(BEFORE)] = 2.0
    assert final(world) == 0 and world.child == ["flows", "history_guard"]
    settled(world)


@pytest.mark.parametrize("how", ["invalidated", "files changed"])
def test_new_flows_are_never_recorded_without_the_guard_run_on_them(world, how):
    """The daily checkpoint holds every step; the record no longer holds (a weekly run that failed leaves it so)."""
    finished(world)
    if how == "invalidated":
        rec.invalidate("TEST: a weekly run failed")
    else:
        (world.state_dir / rec.OUTPUT_DIRS["delivery"] / "AAA.parquet").write_bytes(b"other")
    world.nsdl.figures[str(BEFORE)] = 2.0
    assert final(world) == 0 and why() is None
    assert "flows" in world.child and "history_guard" in world.child
