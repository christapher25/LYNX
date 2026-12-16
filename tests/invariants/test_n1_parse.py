"""R27-N1: parser on one real fixture per format (NSE F&O 'Change in the Constituents of Indices', 2020-03). Fixture = text pypdf 7.4.0 extracted from the
original PDF; tests/fixtures/n1/MANIFEST.json records each PDF's URL and SHA-256."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from constituents import parse as P

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "n1"


def _t(n):
    return (FIX / f"{n}.txt").read_text(encoding="utf-8")


def test_the_replacement_circular_gives_one_remove_and_one_add_with_verbatim_quotes():
    t = _t("FAOP43881")
    r = P.parse_circular(t, "https://nsearchives.nseindia.com/content/circulars/FAOP43881.pdf")
    assert r["ref"] == "NSE/FAOP/43881" and r["published"] == date(2020, 3, 16) and r["modifies"] == ["43580", "43846"]
    assert [(x["index"], x["symbol"], x["action"], x["effective_date"]) for x in r["rows"]] == [
        ("Nifty 50", "YESBANK", "remove", date(2020, 3, 19)), ("Nifty 50", "SHREECEM", "add", date(2020, 3, 19))]
    assert all(x["quote"] in t and x["symbol"] in x["quote"] and x["isin"] == "" and x["announced_at"] == date(2020, 3, 16) for x in r["rows"])
    assert r["out_of_scope"] == {"NIFTY BANK": 2}


def test_a_circular_with_only_out_of_scope_indices_returns_no_rows_but_counts_them():
    r = P.parse_circular(_t("FAOP43846"), "u")
    assert r["rows"] == [] and r["out_of_scope"] == {"NIFTY BANK": 2} and r["published"] == date(2020, 3, 13)


def test_the_manifest_names_the_source_and_hash_of_each_fixture():
    man = json.loads((FIX / "MANIFEST.json").read_text(encoding="utf-8"))
    assert set(man) == {"FAOP43846", "FAOP43881"}
    assert all(v["url"].startswith("https://nsearchives.nseindia.com/") and len(v["pdf_sha256"]) == 64 for v in man.values())


@pytest.mark.parametrize("bad, why", [      # ids are the reasons: the fixture text is long
    ("hello", "not a"), (_t("FAOP43881").replace("Download Ref No: NSE/FAOP/43881", ""), "reference"),
    (_t("FAOP43881").replace("w.e.f.", "with effect from"), "w.e.f."),
    (_t("FAOP43881").replace("NIFTY 50:", "NIFTY 50"), "silently dropped"),
    (_t("FAOP43881").replace("1 Shree Cement Ltd. SHREECEM", "Shree Cement Ltd. SHREECEM"), "silently dropped"),
], ids=["not-a-circular", "no-ref", "no-wef", "header-without-colon", "row-without-number"])
def test_anything_the_parser_cannot_read_raises_instead_of_guessing(bad, why):          # noqa: D103
    with pytest.raises(P.ParseError, match=why):
        P.parse_circular(bad, "u")


def test_two_effective_dates_in_one_circular_are_refused():
    t = _t("FAOP43881") + "\nNIFTY Bank to be effective w.e.f. April 2, 2020\n"
    with pytest.raises(P.ParseError, match="more than one effective date"):
        P.parse_circular(t, "u")


def test_pdf_text_needs_pypdf_and_text():
    pypdf = pytest.importorskip("pypdf")                  # not in base.txt yet: skips in CI until LEAD pins it
    import io
    w = pypdf.PdfWriter()
    w.add_blank_page(100, 100)
    buf = io.BytesIO()
    w.write(buf)
    with pytest.raises(P.ParseError, match="without extractable text"):
        P.pdf_text(buf.getvalue())
