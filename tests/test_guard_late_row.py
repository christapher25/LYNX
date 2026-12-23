"""GUARD-LATE-ROW: a listed correction dated after the guard's cutoff is checked like a new action; it excuses nothing by itself.

The world: a split dated cutoff < ex <= B (the baseline's last price date). The raw prices moved on the day, but the action file lacked
the row when the baseline was taken. It is added afterwards, listed in --expected-changes, and the prices and features are rebuilt."""
import importlib.util
import json
from pathlib import Path

import pandas as pd
import pytest

from scripts import history_guard as hg
from tests.test_history_guard import _entry

ROOT = Path(__file__).resolve().parents[1]


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tests" / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


W = _load("glr_r20_13", "test_R20-13_future_actions.py")
D = _load("glr_r20_15", "test_R20-15_guard_new_actions.py")
EX = "2026-10-05"                                       # cutoff 2026-09-29 < EX <= B (2026-10-16)


class Hidden(W.G):
    hidden = True

    def write_actions(self):
        super().write_actions()
        if self.hidden:
            path = self.actions / "SPLT.parquet"
            frame = pd.read_parquet(path)
            frame[pd.to_datetime(frame["ex_date"]) != pd.Timestamp(EX)].to_parquet(path)


def late_world(tmp_path, extra=()):
    g = Hidden(tmp_path)
    g.events["SPLT"].append((EX, 0.5, "split"))
    g.events["SPLT"].extend(extra)
    g.build(W.ALL, extra_actions=D.BONS_ANNOUNCED)
    g.snapshot()
    g.hidden = False
    g.build(W.ALL, extra_actions=D.BONS_ANNOUNCED)
    return g


def verify(g, tmp_path, entries):
    path = tmp_path / "expected.json"
    path.write_text(json.dumps({"history_cutoff": "2026-09-29", "actions": entries}), encoding="utf-8")
    return g.verify(expected=hg.load_expected(path))


LISTED = [_entry("SPLT", EX, "split", 0.5)]


def test_the_right_late_correction_passes_with_prices_and_fut_oi_reproduced(tmp_path):
    report = verify(late_world(tmp_path), tmp_path, LISTED)
    assert report.failures == []
    splt = [a for a in report.allowed if "SPLT" in a]
    assert any("adjusted" in a and "reproduced exactly" in a for a in splt), splt
    assert any("features_fno" in a and "fut_oi" in a for a in splt), splt
    assert not any("adjusted" in a and "owner-approved correction" in a for a in splt), splt


def test_one_wrong_adjusted_close_fails(tmp_path):
    g = late_world(tmp_path)
    D._wrong_adj(g, "SPLT", "ADJ_CLOSE", 0.05)
    assert any(f.startswith("adjusted:SPLT") for f in verify(g, tmp_path, LISTED).failures)


def test_a_halved_adjusted_history_fails(tmp_path):
    g = late_world(tmp_path)
    path = g.sources().adjusted_dir / "SPLT.parquet"
    frame = pd.read_parquet(path)
    frame["ADJ_CLOSE"] = frame["ADJ_CLOSE"] * 0.5
    frame.to_parquet(path)
    assert any(f.startswith("adjusted:SPLT") for f in verify(g, tmp_path, LISTED).failures)


def test_an_unlisted_second_row_of_the_same_date_fails(tmp_path):
    g = late_world(tmp_path, extra=[(EX, 0.8, "bonus")])
    assert any(f.startswith("adjusted:SPLT") for f in verify(g, tmp_path, LISTED).failures)


@pytest.mark.parametrize("factor", [0.5, None])
def test_an_entry_listed_twice_is_refused(tmp_path, factor):
    entry = _entry("SPLT", EX, "split", factor)
    path = tmp_path / "expected.json"
    path.write_text(json.dumps({"history_cutoff": "2026-09-29", "actions": [entry, dict(entry)]}), encoding="utf-8")
    with pytest.raises(ValueError, match="listed twice"):
        hg.load_expected(path)
