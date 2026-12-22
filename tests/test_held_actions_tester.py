"""HELD-ACTIONS TESTER: the remaining factor the owner would apply, and where the script may write. Synthetic rows only."""
import sys

import pytest

import config
from scripts import held_actions_evidence as H
from tests.test_held_actions_evidence import _bars, _one


@pytest.mark.xfail(strict=True, reason="TESTER F1: a later action already applied inside a gap of the EQ file is divided out of the held one (SIKKO)")
def test_a_later_bonus_inside_a_gap_of_the_adjusted_file_is_not_taken_off_a_held_split():
    # split 10->1 on 27 Nov (held), bonus 1:1 on 8 Dec (applied); the share trades in BE, so the EQ-only file has no row in between
    bars = _bars([("2025-10-27", "EQ", 100.0, 100.0, 100.0, "INE000A01018"), ("2025-11-27", "BE", 10.0, 11.0, 100.0, "INE000A01026"),
                  ("2025-12-08", "BE", 5.5, 5.6, 11.0, "INE000A01026"), ("2026-02-02", "EQ", 5.0, 5.0, 5.6, "INE000A01026")])
    adjusted = bars[bars["SERIES"] == "EQ"].assign(ADJ_CLOSE=[50.0, 5.0])
    table, _ = _one("LATEB", bars, adjusted, "Face Value Split Rs.10/- To Re.1/-", "2025-11-27", held_factor=0.1)
    row = table.iloc[0]
    # either the right figure (only the split remains: 0.1) or no figure for the owner to approve
    assert row["section"] != "A" or row["remaining_factor"] == pytest.approx(0.1)


@pytest.mark.parametrize("sub", ["data", "data/processed", "data/processed/new", "logs/x", "docs/../data/y"])
def test_the_output_folder_is_refused_under_data_and_logs(tmp_path, monkeypatch, sub):
    monkeypatch.setattr(H, "ROOT", tmp_path)
    monkeypatch.setattr(config, "RAW_DATA_DIR", tmp_path / "data" / "raw")
    with pytest.raises(ValueError):
        H.check_out_dir(tmp_path / sub)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows junctions, as in the worktrees")
@pytest.mark.xfail(strict=True, reason="TESTER F3: in a worktree data/processed is a junction into the real data; the guard compares with the empty shell")
def test_the_output_folder_is_refused_through_a_worktrees_junction(tmp_path, monkeypatch):
    import _winapi
    real = tmp_path / "main" / "data" / "processed"
    real.mkdir(parents=True)
    tree = tmp_path / "tree"
    (tree / "data").mkdir(parents=True)
    _winapi.CreateJunction(str(real), str(tree / "data" / "processed"))
    monkeypatch.setattr(H, "ROOT", tree)
    monkeypatch.setattr(config, "RAW_DATA_DIR", tree / "data" / "raw")
    with pytest.raises(ValueError):
        H.check_out_dir(tree / "data" / "processed" / "out")


def test_only_the_two_report_files_are_written_by_the_script():
    source = (H.ROOT / "scripts" / "held_actions_evidence.py").read_text(encoding="utf-8")
    writes = [line.strip() for line in source.splitlines() if any(w in line for w in (".to_csv(", ".to_parquet(", ".write_text(", ".write_bytes(", "open(", ".mkdir("))]
    assert len(writes) == 3 and all(w.startswith(("out.mkdir", "table.to_csv(out /", "(out /")) for w in writes), writes


@pytest.mark.parametrize("subject", ["Bonus NCRPS 4:1"])
@pytest.mark.xfail(strict=True, reason="TESTER F2: a bonus of preference shares or debentures is counted as an equity bonus")
def test_a_bonus_that_is_not_equity_shares_has_no_factor(subject):
    assert H.feed_factor([(subject, 1)]) is None
