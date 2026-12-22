"""ANN-1 follow-up: --provisional may hold an unfinished day, so it may never write into the normal announcements folder."""
from __future__ import annotations

import sys
from datetime import date, datetime, timezone

import pytest

from data import ingest_announcements as ing
from data import ist_clock


@pytest.fixture
def normal(tmp_path, monkeypatch):
    """A stand-in for the normal folder, a clock on 10 Mar 2031 and a fetch that must never be reached. Nothing here can touch data/ or NSE."""
    folder = tmp_path / "announcements"
    monkeypatch.setattr(ing, "ANNOUNCEMENTS_DIR", folder)
    monkeypatch.setattr(ing, "MANIFEST_PATH", tmp_path / "manifest.jsonl")
    monkeypatch.setattr(ing, "LOG_DIR", tmp_path / "logs")
    monkeypatch.setattr(ist_clock, "_utcnow", lambda: datetime(2031, 3, 10, 15, 0, tzinfo=timezone.utc))
    return folder


def _never(a, b):
    raise AssertionError("fetched: the refusal must come first")


@pytest.mark.parametrize("spelling", ["same", "dotted", "upper"])
def test_provisional_into_the_normal_folder_is_refused_however_it_is_spelled(tmp_path, normal, spelling):
    if spelling == "upper" and sys.platform != "win32":
        pytest.skip("paths are case-sensitive here")
    out = {"same": normal, "dotted": tmp_path / "x" / ".." / "announcements", "upper": tmp_path / "ANNOUNCEMENTS"}[spelling]
    with pytest.raises(ValueError, match="provisional"):
        ing.run(date(2031, 3, 10), date(2031, 3, 10), out_dir=out, manifest_path=tmp_path / "m.jsonl", master=None, fetch_fn=_never, delay=0,
                provisional=True)
    assert not normal.exists() and not (tmp_path / "m.jsonl").exists()                # nothing was created or written


def test_the_command_line_refuses_it_too(tmp_path, normal, monkeypatch):
    monkeypatch.setattr(ing, "build_symbol_master", lambda *_: None)
    monkeypatch.setattr(ing, "Fetcher", lambda: _never)
    monkeypatch.setattr(sys, "argv", ["ingest_announcements", "--provisional", "--out-dir", str(normal), "--delay", "0"])
    with pytest.raises(ValueError, match="provisional"):
        ing.main()
    assert not list(normal.glob("*"))
