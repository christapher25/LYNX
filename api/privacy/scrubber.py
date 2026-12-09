"""DATA-6: redacts personal data before any loguru sink sees it. install() sets a loguru patcher, which runs on every record before it reaches
any sink (those added before and after the call). Redacted: emails, phone numbers, bearer tokens, 64-hex token hashes, card-like digit runs that
pass Luhn, and the registered fields (as key=value text, JSON text, and as bound extra values). Exceptions are formatted, scrubbed and moved into
the message so no sink can print raw exception text."""
from __future__ import annotations

import re
import traceback

from loguru import logger

from api.privacy.register import PERSONAL_FIELDS

REDACTED = "[REDACTED]"
SCRUB_MAX = 8000                                                           # characters of one message, exception text or extra value that are scrubbed
_RUN = SCRUB_MAX                                                           # token run bound: any token inside the cap is matched whole (still linear: the cap bounds the input)
_AT = r"(?:@|%40|&#0*64;|&#x0*40;|&commat;)"
_EMAIL = re.compile(r"""(?:"[^"\r\n]{1,""" + str(_RUN) + r"""}"|(?<![\w.%+'-])[\w.%+'-]{1,""" + str(_RUN) + r"""})""" + _AT + r"""[\w.-]{1,253}\.\w{2,}""",
                    re.IGNORECASE)     # the local part is taken whole from the start of its run (the lookbehind keeps the scan linear)         # \w is Unicode: local parts and IDN domains
_JWT = re.compile(r"\beyJ[A-Za-z0-9_-]{5,%d}\.[A-Za-z0-9_-]{5,%d}\.[A-Za-z0-9_-]{0,%d}" % (_RUN, _RUN, _RUN))
_BASIC = re.compile(r"(?i)\bbasic\s+[A-Za-z0-9+/=_-]{6,%d}" % _RUN)
_SECRET_KV = re.compile(r"""(?ix)(?P<k>["']?\b(?:password|passwd|secret)["']?\s*[:=]\s*)(?P<v>"[^"]*(?:"|\Z)|'[^']*(?:'|\Z)|[^\s,;}&]+)""")
_BEARER = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{1,%d}" % _RUN)
_PAYMENT_ID = re.compile(r"(?<![A-Za-z0-9])(?:pay|order|rzp|txn|cust)_[A-Za-z0-9]{6,}")      # payment-provider references (Razorpay style)
_HEX64 = re.compile(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{64}(?![0-9A-Fa-f])")
_CARD = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")
_PHONE = re.compile(r"(?<![\d.])(?:\+\d{1,3}[ -]?)?\d{5}[ -]?\d{5}(?![\d.])|(?<![\d.])\+\d{1,3}[ -]?\d{8,12}(?![\d.])")
_FIELDS = "|".join(sorted(PERSONAL_FIELDS, key=len, reverse=True))
_FIELD_KV = re.compile(r"""(?ix)(?P<k>["']?\b(?:""" + _FIELDS + r""")["']?\s*[:=]\s*)(?P<v>"[^"]*(?:"|\Z)|'[^']*(?:'|\Z)|[^,;}&\r\n]+)""")


def _luhn(digits: str) -> bool:
    total, flip = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if flip:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
        flip = not flip
    return total % 10 == 0


def _card(match: re.Match) -> str:
    digits = re.sub(r"\D", "", match.group(0))
    return REDACTED if 13 <= len(digits) <= 19 and _luhn(digits) else match.group(0)


_CUT_BACK = 300                                                            # the scrub window starts/ends this far outside the kept part, so a keyword and its value are scrubbed together


EXC_HALF = 4000                                                            # exception text over the cap keeps this many characters at each end


def _cut_head(text: str, limit: int) -> tuple[str, str]:
    """(the kept head, the stand-in for the fragment at the cut). Scrub WITH context (text[:limit + _CUT_BACK]), then keep the first `limit` characters of the
    result. If that cut lands inside a run of non-whitespace, the trailing run is dropped and REDACTED stands in for it: nothing of a keyed secret, quoted
    value or token that straddles the cut is ever logged."""
    end = limit + _CUT_BACK
    w = _scrub(text[:end])
    if len(w) > limit:
        kept, nxt = w[:limit], w[limit]
    else:
        kept, nxt = w, (text[end] if end < len(text) else " ")
    if not kept or kept[-1].isspace() or nxt.isspace():
        return kept, ""
    j = len(kept)
    while j > 0 and not kept[j - 1].isspace():
        j -= 1
    return kept[:j], REDACTED


def _cut_tail(text: str, limit: int) -> tuple[str, str]:
    """The mirror image: scrub text[start - _CUT_BACK:] (start = len - limit), keep its last `limit` characters, and when the cut lands inside a run of
    non-whitespace drop the leading run, putting REDACTED in its place."""
    ctx = max(0, len(text) - limit - _CUT_BACK)
    w = _scrub(text[ctx:])
    if len(w) > limit:
        kept, prev = w[-limit:], w[-limit - 1]
    else:
        kept, prev = w, (text[ctx - 1] if ctx > 0 else " ")
    if not kept or kept[0].isspace() or prev.isspace():
        return kept, ""
    j = 0
    while j < len(kept) and not kept[j].isspace():
        j += 1
    return kept[j:], REDACTED


def scrub(text: str) -> str:
    """Scrub at most SCRUB_MAX characters (messages and extras keep the head only); the rest is DROPPED and replaced by "[TRUNCATED n chars]", so nothing
    unscrubbed is ever logged and the cost is bounded (the patterns are bounded too: an attacker-sized string cannot stall logging)."""
    if len(text) > SCRUB_MAX:
        kept, stand_in = _cut_head(text, SCRUB_MAX)
        return kept + stand_in + f"[TRUNCATED {len(text) - len(kept)} chars]"
    return _scrub(text)


def scrub_exception(text: str) -> str:
    """Exception text over the cap keeps its head and its tail (EXC_HALF characters each, scrubbed with context, the cut rules of `_cut_head` and
    `_cut_tail` at both inner edges) with "[TRUNCATED n chars]" between them, so the final `ValueError: ...` line survives."""
    if len(text) <= SCRUB_MAX:
        return _scrub(text)
    head, head_mark = _cut_head(text, EXC_HALF)
    tail, tail_mark = _cut_tail(text, EXC_HALF)
    return head + head_mark + f"[TRUNCATED {max(0, len(text) - len(head) - len(tail))} chars]" + tail_mark + tail

def _scrub(text: str) -> str:
    text = _FIELD_KV.sub(lambda m: m.group("k") + REDACTED, text)
    text = _SECRET_KV.sub(lambda m: m.group("k") + REDACTED, text)
    text = _JWT.sub(REDACTED, text)
    text = _BASIC.sub(f"Basic {REDACTED}", text)
    text = _BEARER.sub(f"Bearer {REDACTED}", text)
    text = _HEX64.sub(REDACTED, text)
    text = _PAYMENT_ID.sub(REDACTED, text)
    text = _EMAIL.sub(REDACTED, text)
    text = _CARD.sub(_card, text)
    return _PHONE.sub(REDACTED, text)


def _scrub_value(key: str, value):
    if key in PERSONAL_FIELDS or key.endswith("_email") or key in ("email", "phone", "token", "authorization"):
        return REDACTED
    if isinstance(value, str):
        return scrub(value)
    shown = repr(value)
    cleaned = scrub(shown)
    return value if cleaned == shown else cleaned                          # any type: scrubbed through its repr, kept as is when nothing is found


def _patch(record) -> None:
    msg = scrub(record["message"])
    exc = record["exception"]
    if exc is not None and exc.type is not None:
        text = "".join(traceback.format_exception(exc.type, exc.value, exc.traceback))
        msg += "\n" + scrub_exception(text).rstrip()
        record["exception"] = None
    record["message"] = msg
    record["extra"].update({k: _scrub_value(k, v) for k, v in list(record["extra"].items())})


def install() -> None:
    """Install for every sink (existing and later ones). Refuses when another patcher is already configured (it would be replaced, silently)."""
    if not hasattr(logger._core, "patcher"):
        raise RuntimeError("this loguru has no core patcher attribute: the scrubber cannot check for another patcher; update api/privacy/scrubber.py")
    current = logger._core.patcher
    if current is not None and current is not _patch:
        raise RuntimeError("a loguru patcher is already configured; the scrubber will not replace it")
    logger.configure(patcher=_patch)


def uninstall() -> None:
    """Removes the scrubber's patcher (tests); another patcher is left alone."""
    if getattr(logger._core, "patcher", None) is _patch:
        logger._core.patcher = None
