"""N1 parser for the 'Change in the Constituents of Indices' circular (NSE F&O department, format seen 2020-03).

Works on the text pypdf extracts from the PDF. One row per company per index section, with a verbatim quote (a contiguous slice of the text,
from the end of the title line to the end of the company row). ISIN is not in the document: parse leaves it empty and a separate, loud step resolves it.
Out-of-scope indices (e.g. NIFTY Bank) are counted, not returned. Nothing is guessed: a section the parser cannot read raises.
"""
from __future__ import annotations

import re
from datetime import date, datetime

TITLE = "Change in the Constituents of Indices"
SCOPE = {"NIFTY 50": "Nifty 50", "NIFTY NEXT 50": "Nifty Next 50", "NIFTY 100": "Nifty 100", "NIFTY 200": "Nifty 200", "NIFTY 500": "Nifty 500",
         "NIFTY MIDCAP 150": "Nifty Midcap 150", "NIFTY SMALLCAP 250": "Nifty Smallcap 250"}
OUT_OF_SCOPE = {"NIFTY BANK", "NIFTY FINANCIAL SERVICES", "NIFTY MIDCAP SELECT", "NIFTY MID SELECT", "NIFTY IT"}      # indices of these notices that N1 does not build
_DATE = r"([A-Z][a-z]+\s+\d{1,2},\s+\d{4})"
_PUBLISHED = re.compile(r"Date\s*:\s*" + _DATE)
_REF = re.compile(r"Download Ref No:\s*(\S+)")
_WEF = re.compile(r"w\.e\.f\.?\s+(?:[A-Z][a-z]+day,\s+)?" + _DATE)
_SECTION = re.compile(r"^(NIFTY[^:\n]*):\s*$", re.M | re.I)
_BLOCK = re.compile(r"The following compan(?:y|ies) (?:is|are) being (excluded|included):\s*\n\s*Sr\. No\.\s+Company Name\s+Symbol\s*\n((?:\s*\d+\s+.+\n?)+)", re.I)
_ROW = re.compile(r"^\s*(\d+)\s+(.+?)\s+([A-Z0-9][A-Z0-9&\-]*)\s*$")


class ParseError(ValueError):
    pass


def _d(s: str) -> date:
    return datetime.strptime(re.sub(r"\s+", " ", s), "%B %d, %Y").date()


def parse_circular(text: str, source_url: str) -> dict:
    """{'ref', 'published', 'rows': [...], 'out_of_scope': {index: n_rows}, 'modifies': [...]}. Raises ParseError on anything unreadable."""
    if TITLE not in text:
        raise ParseError("not a 'Change in the Constituents of Indices' circular")
    ref, pub = _REF.search(text), _PUBLISHED.search(text)
    if not ref or not pub:
        raise ParseError("reference number or publication date not found")
    published = _d(pub.group(1))
    body_start = text.index(TITLE) + len(TITLE)
    wefs = {_d(m.group(1)) for m in _WEF.finditer(text, body_start)}
    if not wefs:
        raise ParseError("no 'w.e.f.' effective date")
    if len(wefs) > 1:
        raise ParseError(f"more than one effective date in one circular ({sorted(wefs)}): not guessing which index each belongs to")
    effective = wefs.pop()
    sections = list(_SECTION.finditer(text, body_start))
    if not sections:
        raise ParseError("no index section found")
    rows, out_of_scope, n_blocks = [], {}, 0
    for n, sec in enumerate(sections):
        end = sections[n + 1].start() if n + 1 < len(sections) else len(text)
        index_key = re.sub(r"\s+", " ", sec.group(1).strip()).upper()
        if index_key not in SCOPE and index_key not in OUT_OF_SCOPE:
            raise ParseError(f"unknown index heading {sec.group(1)!r}: neither an N1 index nor a known out-of-scope one (not guessing which)")
        blocks = list(_BLOCK.finditer(text, sec.end(), end))
        if not blocks:
            raise ParseError(f"section {sec.group(1)!r} has no readable excluded/included block")
        n_blocks += len(blocks)
        for b in blocks:
            action = "remove" if b.group(1).lower() == "excluded" else "add"
            lines = [ln for ln in b.group(2).split("\n") if ln.strip()]
            for ln in lines:
                m = _ROW.match(ln)
                if not m:
                    raise ParseError(f"unreadable company row {ln!r}")
                if index_key not in SCOPE:
                    out_of_scope[index_key] = out_of_scope.get(index_key, 0) + 1
                    continue
                row_end = b.start(2) + b.group(2).index(ln) + len(ln)
                rows.append({"index": SCOPE[index_key], "symbol": m.group(3), "company": m.group(2).strip(), "isin": "", "effective_date": effective,
                             "action": action, "source_url": source_url, "quote": text[body_start:row_end].strip(), "announced_at": published,
                             "notice_id": ref.group(1), "supersedes": ""})
    stated = len(re.findall(r"The following compan(?:y|ies) (?:is|are) being (?:excluded|included)", text[body_start:], re.I))
    if stated != n_blocks:
        raise ParseError(f"{stated} excluded/included statements in the text but {n_blocks} readable blocks: something would be silently dropped")
    modifies = re.findall(r"modification to Exchange circular number ([\d ,and]+?) dated", text)
    mods = sorted(set(re.findall(r"\b\d{5}\b", " ".join(modifies))))
    for r in rows:
        r["supersedes"] = ",".join(mods)
    return {"ref": ref.group(1), "published": published, "rows": rows, "out_of_scope": out_of_scope, "modifies": mods}


def pdf_text(pdf_bytes: bytes) -> str:
    """Text of a PDF via pypdf (owner-approved pin 7.4.0). Raises if it yields no text."""
    import io

    import pypdf
    text = "\n".join(p.extract_text() or "" for p in pypdf.PdfReader(io.BytesIO(pdf_bytes)).pages)
    if not text.strip():
        raise ParseError("PDF without extractable text")
    return text
