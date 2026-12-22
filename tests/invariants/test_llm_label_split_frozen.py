"""The locked LLM test split of 2026-12-22 never changes: 20 prompt-development items, 100 test items, and the recorded hash of the split file.
A changed split after a model has seen an item would make the locked test worthless without any visible error."""
import csv
import hashlib
import json
from pathlib import Path

DOCS = Path(__file__).resolve().parents[2] / "docs" / "llm"
SPLIT_SHA256 = "465f75d6de9632177ab858a817157015d4db488d289c7f521511d0bc4d7350a4"


def test_split_file_is_the_committed_one():
    body = (DOCS / "label_split_v1.csv").read_bytes().replace(b"\r\n", b"\n")          # a Windows checkout may change line ends only
    assert hashlib.sha256(body).hexdigest() == SPLIT_SHA256
    manifest = json.loads((DOCS / "label_split_v1.json").read_text(encoding="utf-8"))
    assert manifest["sha256"]["docs/llm/label_split_v1.csv"] == SPLIT_SHA256


def test_split_is_20_development_and_100_test_items_with_no_overlap():
    rows = list(csv.DictReader((DOCS / "label_split_v1.csv").open(encoding="utf-8", newline="")))
    assert [r["split"] for r in rows] == ["tune"] * 20 + ["test"] * 100
    assert len({r["item_id"] for r in rows}) == 120
