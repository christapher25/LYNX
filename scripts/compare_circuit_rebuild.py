"""Forward amendment 6, read-only: the proof before a new history-guard baseline. Compares the circuit files kept from before the rebuild
with the rebuilt ones and passes only if, for every symbol:

  - the two folders hold the same files, and each file the same rows, dates, columns and types;
  - every column except hit_upper_circuit and hit_lower_circuit is identical;
  - every changed cell is dated 2026-08-03 or later, goes from 1 to 0, is on a row of a no-band stock (is_no_band == 1), and the day's raw
    move in the bhavcopy (high against PREV_CLOSE for upper, low for lower) is under 9.85%;
  - no mark the rule should remove is left;
  - at least one mark was removed, and the two folders are not one and the same (a copy made after the rebuild would prove nothing).

It does not import the rule from features/blocks/circuits.py. It writes nothing.

Usage: python -m scripts.compare_circuit_rebuild --old <the copy of data/processed/features/circuits made before the rebuild>
Exit 0 passed, 1 failed (the first failures are printed).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import BHAVCOPY_DIR, CIRCUIT_FEATURES_DIR  # noqa: E402

FROM = pd.Timestamp("2026-08-03")
SIDES = {"hit_upper_circuit": "upper", "hit_lower_circuit": "lower"}


class Moves:
    """Was the day's raw move of a stock under 9.85%? True, False, or None when the bhavcopy cannot say."""

    def __init__(self, folder: Path):
        self.folder, self.days = Path(folder), {}

    def under(self, day: pd.Timestamp, symbol: str, side: str) -> bool | None:
        if day not in self.days:
            path = self.folder / f"{day:%Y-%m-%d}.parquet"
            frame = pd.DataFrame(columns=["SYMBOL", "SERIES", "PREV_CLOSE", "HIGH", "LOW"])
            if path.exists():
                frame = pd.read_parquet(path, columns=list(frame.columns))
            self.days[day] = frame[frame["SERIES"] == "EQ"].drop_duplicates("SYMBOL").set_index("SYMBOL")
        frame = self.days[day]
        if symbol not in frame.index:
            return None
        prev = float(frame.at[symbol, "PREV_CLOSE"])
        extreme = float(frame.at[symbol, "HIGH" if side == "upper" else "LOW"])
        if not prev > 0 or np.isnan(extreme):
            return None
        # in ten-thousandths of the previous close
        return bool(extreme * 10_000 < prev * 10_985 - 1e-6) if side == "upper" else bool(extreme * 10_000 > prev * 9_015 + 1e-6)


def compare(old_dir: Path, new_dir: Path, bhavcopy_dir: Path) -> tuple[list[str], dict]:
    """(what is wrong, counts {"removed": {upper, lower}, "kept": {upper, lower}} of no-band marks from 3 August 2026)."""
    old = {p.name: p for p in Path(old_dir).glob("*.parquet")}
    new = {p.name: p for p in Path(new_dir).glob("*.parquet")}
    counts = {"removed": {"upper": 0, "lower": 0}, "kept": {"upper": 0, "lower": 0}}
    wrong: list[str] = []
    if Path(old_dir).exists() and Path(new_dir).exists() and Path(old_dir).samefile(new_dir):
        return [f"--old and --new are the same folder ({new_dir}): nothing is compared"], counts
    if not old:
        return [f"no circuit file in {old_dir}"], counts
    if set(old) != set(new):
        wrong.append(f"the folders do not hold the same files: only old {sorted(set(old) - set(new))[:5]}, only new {sorted(set(new) - set(old))[:5]}")
    moves = Moves(bhavcopy_dir)
    for name in sorted(set(old) & set(new)):
        symbol = Path(name).stem
        a, b = pd.read_parquet(old[name]), pd.read_parquet(new[name])
        if list(a.columns) != list(b.columns) or len(a) != len(b) or list(a.dtypes) != list(b.dtypes):
            wrong.append(f"{symbol}: columns, types or row count differ")
            continue
        other = [c for c in a.columns if c not in SIDES]
        if not a[other].equals(b[other]):
            wrong.append(f"{symbol}: a column other than the two marks differs ({[c for c in other if not a[c].equals(b[c])]})")
            continue
        for column, side in SIDES.items():
            before, after = a[column].to_numpy(float), b[column].to_numpy(float)
            changed = ~((before == after) | (np.isnan(before) & np.isnan(after)))
            for i in np.flatnonzero(changed):
                day, where = b["date"].iloc[i], f"{symbol} {b['date'].iloc[i].date()} {side}"
                if not (before[i] == 1.0 and after[i] == 0.0):
                    wrong.append(f"{where}: changed from {before[i]} to {after[i]}, not from 1 to 0")
                elif day < FROM:
                    wrong.append(f"{where}: changed before 2026-08-03")
                elif b["is_no_band"].iloc[i] != 1.0:
                    wrong.append(f"{where}: changed on a row that is not a no-band row")
                elif moves.under(day, symbol, side) is not True:
                    wrong.append(f"{where}: removed although the bhavcopy does not show a move under 9.85%")
                else:
                    counts["removed"][side] += 1
            left = (after == 1.0) & (b["is_no_band"].to_numpy(float) == 1.0) & (b["date"] >= FROM).to_numpy()
            for i in np.flatnonzero(left):
                day = b["date"].iloc[i]
                if moves.under(day, symbol, side) is True:
                    wrong.append(f"{symbol} {day.date()} {side}: a mark the rule should remove is still there")
                else:
                    counts["kept"][side] += 1
    if not sum(counts["removed"].values()):
        wrong.append("no mark was removed: --old must be the copy made before the rebuild")
    return wrong, counts


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Forward amendment 6: compare the circuit files before and after the rebuild (read-only)")
    ap.add_argument("--old", required=True, help="the folder copied before the rebuild")
    ap.add_argument("--new", default=str(CIRCUIT_FEATURES_DIR))
    ap.add_argument("--bhavcopy", default=str(BHAVCOPY_DIR))
    args = ap.parse_args(argv)
    wrong, counts = compare(Path(args.old), Path(args.new), Path(args.bhavcopy))
    for side in ("upper", "lower"):
        print(f"no-band {side} marks from 2026-08-03: removed {counts['removed'][side]}, kept {counts['kept'][side]}")
    for line in wrong[:40]:
        print(f"FAIL  {line}")
    print(f"FAILED: {len(wrong)} problem(s)" if wrong else "PASSED: only no-band marks from 2026-08-03 without a 9.85% move changed")
    return 1 if wrong else 0


if __name__ == "__main__":
    raise SystemExit(main())
