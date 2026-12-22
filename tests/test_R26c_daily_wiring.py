"""R26c: the daily run uses the incremental path, and its changed-symbols file covers every symbol whose history was rescaled."""
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

from data import incremental as inc
from scripts import run_data_refresh as rdr
from scripts import run_data_refresh_daily as daily
from tests.test_R26_daily_refresh import world  # noqa: F401 - the fixture

D = date(2026, 12, 8)
INCREMENTAL = {"adjust_prices": "data.adjust_prices", "delivery": "features.blocks.delivery", "pledging": "features.blocks.pledging",
               "circuits": "features.blocks.circuits", "fno": "features.blocks.fno"}


def commands(world):
    seen = {}
    world.during.append(lambda args: seen.__setitem__(args[1], args))
    return seen


def test_the_daily_chain_runs_the_five_steps_incrementally_with_the_changed_symbols(world):
    world.add_ca("AAA")
    world.ann([(D, "Bonus", "AAA")])
    seen = commands(world)
    assert world.run() == 0
    changed = daily.changed_file()
    for name, module in INCREMENTAL.items():
        assert seen[module] == ["-m", module, "--incremental", "--day", str(D), "--changed-file", str(changed)], name
    assert inc.read_changed_file(changed, D) == {"AAA"}
    assert "--incremental" not in seen["features.blocks.breadth"] and "--incremental" not in seen["data.build_universe"]


def test_no_symbols_still_writes_the_days_changed_file(world):
    world.ann([])
    assert world.run() == 0
    assert inc.read_changed_file(daily.changed_file(), D) == frozenset()


def test_without_the_days_changed_file_the_chain_runs_in_full(tmp_path, monkeypatch):
    inc.write_changed_file(tmp_path / "c.json", D - timedelta(days=1), [])
    for path in (tmp_path / "c.json", tmp_path / "absent.json"):
        assert daily.daily_chain(D, path) == [(n, c) for n, c in rdr.downstream_commands(D) if n != "corporate_actions"]


def test_a_rerun_of_a_day_with_later_data_on_disk_runs_in_full(world):
    """The incremental path stops at D: it must never cut later rows off a file."""
    inc.write_changed_file(world.tmp / "c.json", D, [])
    (world.dirs["bhavcopy"] / f"{D + timedelta(days=2)}.parquet").write_bytes(b"x")
    assert not any("--incremental" in c for _, c in daily.daily_chain(D, world.tmp / "c.json"))
    (world.dirs["bhavcopy"] / f"{D + timedelta(days=2)}.parquet").unlink()
    assert any("--incremental" in c for _, c in daily.daily_chain(D, world.tmp / "c.json"))


@pytest.mark.parametrize("module", sorted(INCREMENTAL.values()))
def test_each_wired_module_accepts_the_flags(module):
    out = subprocess.run([sys.executable, "-m", module, "--help"], capture_output=True, text=True, cwd=str(Path(rdr.REPO_ROOT)))
    assert out.returncode == 0 and all(f in out.stdout for f in ("--incremental", "--day", "--changed-file"))
