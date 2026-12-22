"""data/corporate_action_parser.py — v2, fixes based on real NSE data"""

import re
from dataclasses import dataclass
from enum import Enum


class ActionType(str, Enum):
    BONUS = "bonus"
    SPLIT = "split"
    DIVIDEND = "dividend"
    RIGHTS = "rights"
    BUYBACK = "buyback"
    NO_ACTION = "no_action"   # AGM/book-closure notices — no price impact
    UNKNOWN = "unknown"


@dataclass
class ParsedAction:
    action_type: ActionType
    raw_subject: str
    ratio_new: float | None = None
    ratio_old: float | None = None
    face_value_from: float | None = None
    face_value_to: float | None = None
    dividend_amount: float | None = None
    dividend_percent: float | None = None
    parse_confidence: str = "high"


_BONUS_RATIO = re.compile(r"bonus.*?(\d+)\s*(?::|for|/)\s*(\d+)", re.IGNORECASE)

# Face-value split: "[From] Rs|Re[.] <n> ... To Rs|Re[.] <n>". "from" is optional; Rs, Rs., Re and Re. are all accepted for each
# amount; "/-", "Per Share" and trailing text are tolerated. Real wordings: "From Rs 10/- Per Share To Re 1/- Per Share",
# "Fv Split Rs.10/- To Rs.2/", "Face Value Split Rs 10 To Rs 5", "Fv Split Rs.5/- To Rs.1/Rd Date Revised".
_SPLIT_FACE_VALUE = re.compile(
    r"\b(?:rs|re)\.?\s*(\d+(?:\.\d+)?)\s*/?-?\s*.*?\bto\s+(?:rs|re)\.?\s*(\d+(?:\.\d+)?)",
    re.IGNORECASE,
)
# The original, stricter pattern ("from rs N ... to rs N"). It is tried FIRST over the whole subject so that every subject that parsed
# before parses identically (a dividend "Rs 1.35" ahead of "Split From Rs 10 To Rs 2" must not become the "from" value); the wider
# pattern above is then searched only AFTER the split keyword, for the same reason.
_SPLIT_FROM_TO = re.compile(
    r"from\s+rs\.?\s*(\d+(?:\.\d+)?)\s*/?-?\s*.*?to\s+rs\.?\s*(\d+(?:\.\d+)?)",
    re.IGNORECASE,
)
_SPLIT_KEYWORD = re.compile(r"split|sub-?\s*division", re.IGNORECASE)

# A "bonus" that is not an equity bonus (debentures, preference shares, warrants, NCDs, bonds): the equity shares outstanding do
# not change, so it must never carry a price factor. "bond" / "pref" match whole words only (not "Bondada", not "Prefecture").
_NON_EQUITY_BONUS = re.compile(r"debenture|preference|warrant|\bpref\b|\bncds?\b|\bbonds?\b|ncrps|\bdeb\d*\b", re.IGNORECASE)

# CA-COMBINED. NSE's short forms: "Bon 5:1" for a bonus ("Bond" is not one); "Fv Splt", "Fv Spl-Rs10tore1", "Spl-Rs10 To Rs2" and
# "Fv Rs10tors5" for a face-value split. A bare "Spl" is usually a special dividend, so it counts only with "Rs a to".
_BON = re.compile(r"\bbon(?![a-z])", re.IGNORECASE)
_BON_RATIO = re.compile(r"\bbon(?![a-z]).*?(\d+)\s*(?::|for|/)\s*(\d+)", re.IGNORECASE)
_CHANGE_NAMED = re.compile(
    r"split|splt|sub-?\s*division|\bfv\s*(?:spl|sp\b|r[se]\.?\s*\d+(?:\.\d+)?\s*to)|\bspl\b\W*r[se]\W*\d+(?:\.\d+)?\s*/?-?\s*to",
    re.IGNORECASE,
)
# "Agm/Spl/Bon-1:1": beside a bonus this may be a split that states no ratio -> no factor rather than half of one
_BARE_SPL = re.compile(r"\bspl\b(?!\W*(?:int\W*)?div)", re.IGNORECASE)
_GLUED_TO = re.compile(r"(\d)\s*to\s*(?=r[se]|\.?\d)", re.IGNORECASE)
_PLAIN_TO = re.compile(r"\br[se]\.?\s*(\d+(?:\.\d+)?)\s*/?-?\s*(?:per\s*share\s*)?\bto\b\s*(?:r[se]\.?)?\s*(\d*\.?\d+)", re.IGNORECASE)
_NO_RUPEE_TO = re.compile(r"from\s+(\d+(?:\.\d+)?)\s*/-?\s*to\s+(?:face\s*value\s*)?(\d+(?:\.\d+)?)\s*/-", re.IGNORECASE)

# Rs./Re., optional missing space, decimal optional, "Per Sh"/"Per Share"/"Pr Shr" all accepted
_DIVIDEND_RUPEE = re.compile(
    r"(?:div|divided).*?r[se]\.?\s*(\d+(?:\.\d+)?)\s*/?-?\s*(?:per\s*sh|pr\s*shr)",
    re.IGNORECASE,
)
# fallback: rupee amount present anywhere after div/divided, no "per share" required
_DIVIDEND_RUPEE_LOOSE = re.compile(
    r"(?:div|divided).*?r[se]\.?\s*(\d+(?:\.\d+)?)", re.IGNORECASE
)

_DIVIDEND_PERCENT = re.compile(r"(?:div|divided).*?(\d+(?:\.\d+)?)\s*%", re.IGNORECASE)

_RIGHTS_RATIO = re.compile(r"rights.*?(\d+)\s*(?::|for|/)\s*(\d+)", re.IGNORECASE)

# Pure administrative notices — no dividend/bonus/split attached
_NO_ACTION_PATTERNS = (
    re.compile(r"^\s*annual\s*general\s*meeting\s*$", re.IGNORECASE),
    re.compile(r"^\s*agm\s*$", re.IGNORECASE),
    re.compile(r"^\s*agm\s+bc\s+revised\s*$", re.IGNORECASE),
    re.compile(r"^\s*annual\s*book\s*closure\s*$", re.IGNORECASE),
)


def _is_no_action(text: str) -> bool:
    stripped = re.sub(r"\s+", " ", text).strip()
    return any(p.match(stripped) for p in _NO_ACTION_PATTERNS)


def _face_values(text: str) -> tuple[float, float] | None:
    """(from, to) of the face-value change in the subject. The older patterns are tried first, so what parsed before parses the same."""
    m = _SPLIT_FROM_TO.search(text)
    if m is None:
        k = _SPLIT_KEYWORD.search(text)
        m = _SPLIT_FACE_VALUE.search(text, k.end()) if k else None
    if m is None:
        spaced = _GLUED_TO.sub(r"\1 To ", text)
        k = _CHANGE_NAMED.search(text)
        start = k.start() if k else 0
        m = _SPLIT_FACE_VALUE.search(spaced, start) or _PLAIN_TO.search(spaced, start) or _NO_RUPEE_TO.search(spaced, start)
    return (float(m.group(1)), float(m.group(2))) if m else None


def _usable(values: tuple[float, float] | None) -> bool:
    return values is not None and values[0] > 0 and values[1] > 0 and values[0] != values[1]


def _parse_dividend(subject: str, text: str, face_val_at_record: str | None) -> ParsedAction:
    m = _DIVIDEND_RUPEE.search(text)
    if not m:
        m = _DIVIDEND_RUPEE_LOOSE.search(text)
    if m:
        return ParsedAction(
            ActionType.DIVIDEND, subject,
            dividend_amount=float(m.group(1)), parse_confidence="high",
        )

    m_pct = _DIVIDEND_PERCENT.search(text)
    if m_pct:
        pct = float(m_pct.group(1))
        amount = None
        if face_val_at_record:
            try:
                amount = round(float(face_val_at_record) * pct / 100, 4)
            except ValueError:
                pass
        return ParsedAction(
            ActionType.DIVIDEND, subject,
            dividend_percent=pct, dividend_amount=amount,
            parse_confidence="high" if amount is not None else "low",
        )

    return ParsedAction(ActionType.DIVIDEND, subject, parse_confidence="low")


def _kept_dividend(subject: str, text: str, lower: str, face_val_at_record: str | None) -> tuple[float | None, float | None]:
    """(amount, percent) for a notice that is now read as a split or bonus but used to be read as a dividend; (None, None) otherwise."""
    earlier = ("bonus", "split", "sub-division", "subdivision", "rights", "buyback", "buy back", "demerger", "scheme of", "arrangement")
    if "div" not in lower or any(w in lower for w in earlier):
        return None, None
    d = _parse_dividend(subject, text, face_val_at_record)
    return d.dividend_amount, d.dividend_percent


def parse_subject(subject: str, face_val_at_record: str | None = None) -> ParsedAction:
    text = subject.strip()
    lower = text.lower()

    if _is_no_action(text):
        return ParsedAction(ActionType.NO_ACTION, subject, parse_confidence="high")

    change = _CHANGE_NAMED.search(text) is not None
    reduction = "capital reduction" in lower          # with it on the same day, the net share count is not in the text
    consolidation = "consolidat" in lower

    if "bonus" in lower or _BON.search(text):
        m = _BONUS_RATIO.search(text) or _BON_RATIO.search(text)
        if m is None:
            return ParsedAction(ActionType.BONUS, subject, parse_confidence="low")
        usable = _NON_EQUITY_BONUS.search(text) is None and not reduction
        change = change or consolidation
        values = _face_values(text) if change else None
        # a face-value change named beside the bonus must be readable too: a factor is both halves or nothing
        if (change and not _usable(values)) or (not change and _BARE_SPL.search(text)):
            usable = False
        amount, percent = _kept_dividend(subject, text, lower, face_val_at_record)
        return ParsedAction(
            ActionType.BONUS, subject, dividend_amount=amount, dividend_percent=percent,
            ratio_new=float(m.group(1)), ratio_old=float(m.group(2)),
            face_value_from=values[0] if values else None, face_value_to=values[1] if values else None,
            parse_confidence="high" if usable else "low",
        )

    # a consolidation is read only when its two face values are: without them the notice stays what it was
    if change or (consolidation and not reduction and _usable(_face_values(text))):
        values = _face_values(text)
        amount, percent = _kept_dividend(subject, text, lower, face_val_at_record)
        return ParsedAction(
            ActionType.SPLIT, subject,
            face_value_from=values[0] if values else None, face_value_to=values[1] if values else None,
            dividend_amount=amount, dividend_percent=percent,
            # high only for two positive, different face values; anything else is never guessed into a factor
            parse_confidence="high" if _usable(values) and not reduction else "low",
        )

    if "rights" in lower:
        m = _RIGHTS_RATIO.search(text)
        if m:
            return ParsedAction(
                ActionType.RIGHTS, subject,
                ratio_new=float(m.group(1)), ratio_old=float(m.group(2)),
                parse_confidence="high",
            )
        return ParsedAction(ActionType.RIGHTS, subject, parse_confidence="low")

    if "buyback" in lower or "buy back" in lower:
        return ParsedAction(ActionType.BUYBACK, subject, parse_confidence="high")

    if "demerger" in lower or "scheme of" in lower or "arrangement" in lower:
        # Company-specific ratio, not expressible from subject text alone —
        # correctly unparseable, never guess.
        return ParsedAction(ActionType.UNKNOWN, subject, parse_confidence="failed")

    if "div" in lower:  # catches div, dividend, divided (typo variant seen in real data)
        return _parse_dividend(subject, text, face_val_at_record)

    return ParsedAction(ActionType.UNKNOWN, subject, parse_confidence="failed")


def adjustment_factor(action: ParsedAction) -> float | None:
    if action.parse_confidence in ("failed", "low"):
        return None
    if action.action_type == ActionType.BONUS:
        if action.ratio_new is not None and action.ratio_old is not None:
            split = action.face_value_to / action.face_value_from if action.face_value_from and action.face_value_to else 1.0
            return action.ratio_old / (action.ratio_old + action.ratio_new) * split
        return None
    if action.action_type == ActionType.SPLIT:
        if action.face_value_from and action.face_value_to:
            return action.face_value_to / action.face_value_from
        return None
    return None


if __name__ == "__main__":
    cases = [
        ("Dividend - Rs 6 Per Share", "10"),
        ("Dividend-Rs.7.5/- Per Sh.", "10"),
        ("Agm/Dividend-500%", "1"),
        ("Bonus 1:1", None),
        ("Face Value Split (Sub-Division) - From Rs 10/- Per Share To Rs 2/- Per Share", None),
        ("Something Totally Unrecognized XYZ", None),
        ("Annual General Meeting", None),
        (" Annual General Meeting", None),
        ("Agm", None),
        ("Agm/Div-Rs.1.50 Per Share", "10"),
        ("Agm/Div-Rs.1.50/- Per Sh", "10"),
        ("Agm/Div.-Re.1/- Per Share", "10"),
        ("Int Div-Rs.2/- Per Share", "10"),
        ("2nd Int Div-Rs.2/- Pr Shr", "10"),
        ("1st Int Div-Rs1.20 Per Shpurpose Revised", "10"),
        ("Int Div-Re.0.50 Per Sh   Purpose Revised", "10"),
        ("Demerger", None),
        (" Scheme Of Arrangement & Reconstruction", None),
        ("Agm                      Bc Revised", None),
        (" Annual General Meeting/Divided - Rs 35/- Per Share", "10"),
        ("Agm/Div-Int-200%+Fin-200%", "10"),
    ]
    for subj, fv in cases:
        r = parse_subject(subj, fv)
        print(f"{r.parse_confidence:7s} {r.action_type.value:10s} {subj!r} -> amt={r.dividend_amount} pct={r.dividend_percent}")