"""
Agreement between two labellers on the items both labelled (R27-L0).

    python tools/labeling/agreement.py labels_AB.csv labels_CD.csv
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.labeling import label


def _score(pairs: list[tuple[str, str]]) -> dict:
    """Share of equal pairs and Cohen's kappa. Kappa is None where it is undefined (nothing to compare, or one value only)."""
    n = len(pairs)
    if not n:
        return {"n": 0, "agree": None, "kappa": None}
    agree = sum(a == b for a, b in pairs) / n
    first, second = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    chance = sum(first[k] * second[k] for k in first) / (n * n)
    return {"n": n, "agree": agree, "kappa": None if chance == 1 else (agree - chance) / (1 - chance)}


def report(first: Path, second: Path) -> dict:
    a, b = ({r["item_id"]: r for r in label.read_csv(Path(p))[1]} for p in (first, second))
    both = sorted(a.keys() & b.keys())
    events = [i for i in both if a[i]["is_event"] == "yes" and b[i]["is_event"] == "yes"]
    out = {"items": len(both), "is_event": _score([(a[i]["is_event"], b[i]["is_event"]) for i in both])}
    for field in ("event_type", "polarity", "magnitude", "horizon"):
        out[field] = _score([(a[i][field], b[i][field]) for i in events])
    overlap = [a[i]["source_span"] in b[i]["source_span"] or b[i]["source_span"] in a[i]["source_span"] for i in events]
    out["source_span_overlap"] = {"n": len(overlap), "agree": sum(overlap) / len(overlap) if overlap else None}
    return out


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("first", type=Path)
    parser.add_argument("second", type=Path)
    args = parser.parse_args(argv)
    show = lambda v: "n/a" if v is None else f"{v:.2f}"
    for name, value in report(args.first, args.second).items():
        if name == "items":
            print(f"items labelled by both: {value}")
        else:
            print(f"{name:22} n={value['n']:<4} agree={show(value['agree'])}" + (f"  kappa={show(value['kappa'])}" if "kappa" in value else ""))


if __name__ == "__main__":
    main()
