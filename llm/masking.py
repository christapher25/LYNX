"""Name masking (LLM_PREREG section 5): the announcing company's name, ticker and ISIN become [COMPANY]; other companies from the symbol master
become [OTHER_1], [OTHER_2] ... in order of first appearance. Word-boundary, case-insensitive, longest name first. The map is kept so a span taken
from the masked text is mapped back to the original words."""
from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class MaskedText:
    text: str                                              # what the model sees
    original: str                                          # the announcement as published
    replacements: tuple = ()                               # (masked_start, masked_end, original_start, original_end, placeholder)
    others: dict = field(default_factory=dict)             # placeholder -> the master name that matched first


def _norm(name: str) -> str:
    """A name with any run of whitespace (spaces, tabs, newlines, no-break spaces) as one space, lower case: the key a match is looked up by."""
    return " ".join(name.split()).lower()


def _loose(name: str) -> str:
    """The name as a pattern in which every gap between words matches any run of whitespace, so a name wrapped over a line still matches."""
    return r"[\s\u00a0]+".join(re.escape(w) for w in name.split())


def _pattern(names):
    ordered = sorted({" ".join(n.split()) for n in names if n and n.strip()}, key=lambda n: (-len(n), n.lower()))
    if not ordered:
        return None
    return re.compile(r"(?<![\w])(?:" + "|".join(_loose(n) for n in ordered) + r")(?![\w])", re.IGNORECASE)


def mask(text: str, company_names, other_names=()) -> MaskedText:
    """company_names: the announcing company's name(s), ticker and ISIN. other_names: every other name of the symbol master. A name in both
    lists belongs to the announcing company. One pass over the text with the longest name first, so "Alpha Industries Limited" is not eaten by
    "Alpha Industries"."""
    own = {_norm(n): "[COMPANY]" for n in company_names if n and n.strip()}
    others = {_norm(n): n for n in other_names if n and n.strip() and _norm(n) not in own}
    pat = _pattern(list(own) + list(others))
    if pat is None:
        return MaskedText(text, text)
    out, repl, numbering, seen = [], [], {}, {}
    pos = masked_len = 0
    for m in pat.finditer(text):
        key = _norm(m.group(0))
        if key in own:
            token = "[COMPANY]"
        else:
            if key not in numbering:
                numbering[key] = f"[OTHER_{len(numbering) + 1}]"
                seen[numbering[key]] = others[key]
            token = numbering[key]
        before = text[pos:m.start()]
        out.append(before)
        masked_len += len(before)
        repl.append((masked_len, masked_len + len(token), m.start(), m.end(), token))
        out.append(token)
        masked_len += len(token)
        pos = m.end()
    out.append(text[pos:])
    return MaskedText("".join(out), text, tuple(repl), seen)


def unmask_span(masked: MaskedText, span: str):
    """The span as it reads in the original announcement, or None when it does not occur in the masked text. The first occurrence in the
    masked text decides; the original words under each placeholder are put back from the replacement map."""
    if not span:
        return None
    start = masked.text.find(span)
    if start < 0:
        return None
    end = start + len(span)
    for m_start, m_end, o_start, o_end, _ in masked.replacements:
        if m_start < end and m_end > start and (m_start < start or m_end > end):
            return None                                    # the span cuts a placeholder in half: not a stretch of the original
    pieces, cursor = [], start
    for m_start, m_end, o_start, o_end, _ in masked.replacements:
        if m_end <= start or m_start >= end:
            continue
        pieces.append(masked.text[cursor:m_start])
        pieces.append(masked.original[o_start:o_end])
        cursor = m_end
    pieces.append(masked.text[cursor:end])
    return "".join(pieces)
