"""ANN-1 follow-up TESTER: other spellings of the normal announcements folder, junctions and paths next to it."""
from __future__ import annotations

import os
import subprocess
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from data import ingest_announcements as ing
from data import ist_clock

DAY = date(2031, 3, 10)


class Fetched(Exception):
    pass


def _never(a, b):
    raise Fetched


@pytest.fixture
def normal(tmp_path, monkeypatch):
    folder = tmp_path / "announcements"
    monkeypatch.setattr(ing, "ANNOUNCEMENTS_DIR", folder)
    monkeypatch.setattr(ist_clock, "_utcnow", lambda: datetime(2031, 3, 10, 15, 0, tzinfo=timezone.utc))
    monkeypatch.chdir(tmp_path)
    return folder


def _run(tmp_path, out, **kw):
    return ing.run(DAY, DAY, out_dir=out, manifest_path=tmp_path / "m.jsonl", master=None, fetch_fn=_never, delay=0, **{"provisional": True, **kw})


def _refused(tmp_path, out):
    with pytest.raises(ValueError, match="provisional"):
        _run(tmp_path, out)


@pytest.mark.parametrize("exists", [False, True])
@pytest.mark.parametrize("spelling", ["announcements", "announcements/", "./announcements", "x/../announcements", "announcements/sub/..", "forward"])
def test_every_plain_spelling_of_the_folder_is_refused(tmp_path, normal, spelling, exists):
    if exists:
        normal.mkdir()
        (tmp_path / "x").mkdir()
    _refused(tmp_path, Path(normal.as_posix() if spelling == "forward" else spelling))
    assert not (tmp_path / "m.jsonl").exists() and normal.exists() == exists


def _link(link: Path, target: Path):
    if sys.platform == "win32":
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True)
        if r.returncode:
            pytest.skip("no junction could be made")
    else:
        os.symlink(target, link, target_is_directory=True)


def test_a_junction_to_the_folder_is_refused(tmp_path, normal):
    normal.mkdir()
    _link(tmp_path / "alias", normal)
    _refused(tmp_path, tmp_path / "alias")


def test_the_folder_is_refused_when_the_configured_path_is_itself_reached_through_a_junction(tmp_path, monkeypatch, normal):
    (tmp_path / "real").mkdir()
    _link(tmp_path / "data", tmp_path / "real")                                   # as every worktree's data/ is
    monkeypatch.setattr(ing, "ANNOUNCEMENTS_DIR", tmp_path / "data" / "announcements")
    _refused(tmp_path, tmp_path / "real" / "announcements")


@pytest.mark.parametrize("out", ["announcements_provisional", "announcements/provisional", "other"])
def test_a_folder_beside_or_below_it_is_allowed(tmp_path, normal, out):
    assert _run(tmp_path, tmp_path / out)["failed"] == 1                            # the fetch was reached, so nothing refused the folder
    assert not list(normal.glob("*.parquet"))


def test_a_finished_day_into_the_normal_folder_still_works_without_the_flag(tmp_path, normal):
    counts = ing.run(date(2031, 3, 9), date(2031, 3, 9), out_dir=normal, manifest_path=tmp_path / "m.jsonl", master=None, fetch_fn=_never,
                     delay=0)
    assert counts["failed"] == 1                                                   # the fetch was reached, so nothing refused the folder
