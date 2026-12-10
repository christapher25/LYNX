"""DATA-6: redacts personal data before any loguru sink sees it. install() sets a loguru patcher, which runs on every record before it reaches
any sink (those added before and after the call). Redacted: emails, phone numbers, bearer tokens, 64-hex token hashes, card-like digit runs that
pass Luhn, and the registered fields (as key=value text, JSON text, and as bound extra values). Exceptions are formatted, scrubbed and moved into
the message so no sink can print raw exception text.

R23-2a: this is the ONE scrubber. It also removes URL credentials (the user may be empty, the scheme may be glued to a word), user:pw@host,
Bearer/Basic tokens (16+ token characters), name=value / JSON pairs whose name holds a secret word, secret query values and the value of any
sensitive environment variable; a NUL is escaped as the text \\x00 (no in-band markers); and it FAILS CLOSED: any internal fault returns the
fixed text WITHHELD, never the input. scripts/run_data_refresh_daily.scrub calls it."""
from __future__ import annotations

import os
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
_SECRET_KV = re.compile(r"""(?ix)(?P<k>["']?\b(?:password|passwd|secret)["']?\s*(?:[:=]|%3[dD])\s*)(?P<v>"[^"]*(?:"|\Z)|'[^']*(?:'|\Z)|[^\s,;}&]+)""")
_BEARER = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{16,%d}" % _RUN)          # a token-like value only: "basic checks passed" stays
# Everything after "://" up to the "@" of a credential: the user may be empty (redis://:pw@host) and ANY scheme (glued to a word, or long) works, because the
# match starts at "://" itself, not at the scheme (linear: it is tried only where "://" occurs, and each try is bounded).
_URL_CRED = re.compile(r"(?<=://)[^\s/@:]{0,256}(?::[^\s/@]{0,256})?@")
_BARE_CRED = re.compile(r"(?<![\w/:.@-])([\w.-]{1,64}):[^\s/@:]{1,256}@(?=[\w.-])")                    # user:pw@host without a scheme
_URL_SECRET_QS = re.compile(r"(?i)((?:^|[\s?&;,])(?:token|key|apikey|api_key|password|passwd|secret|access_token|auth)(?:=|%3[dD]))[^&\s]+")
# name=value or "name": "value" where the name CONTAINS a secret word (client_secret, PGPASSWORD, db_password, AWS_SECRET_ACCESS_KEY, access_token)
_NAMED_SECRET = re.compile(
    r"""(?ix)(?P<k>(?<![\w.-])[\w.-]{0,64}(?:token|secret|password|passwd|passphrase|pwd|api[_-]?key|access_key|private_key|credential|authorization)[\w-]{0,64}["']?\s*(?:[=:]|%%3[dD])\s*)"""
    r"""(?P<v>(?:(?:bearer|basic)\s+)?(?:"[^"]{0,%d}"?|'[^']{0,%d}'?|[^\s,;&}]{1,%d}))""" % (_RUN, _RUN, _RUN))
# R23-2a round 3: more real secret shapes. Each is bounded; the scrub window is at most SCRUB_MAX plus the cut context.
_PEM = re.compile(r"(?s)-----BEGIN (?:[A-Z0-9]+ ){0,3}PRIVATE KEY-----.{0,%d}?(?:-----END (?:[A-Z0-9]+ ){0,3}PRIVATE KEY-----|\Z)" % _RUN)      # no END in sight: to the end
_PEM_OPEN = re.compile(r"-----BEGIN (?:[A-Z0-9]+ ){0,3}PRIVATE KEY-----")
_COOKIE = re.compile(r"""(?ix)(?P<k>\b(?:set-)?cookie["']?\s*:\s*)(?P<v>[^\r\n]{1,%d})""" % _RUN)                   # the whole header value
_AUTH_HEADER = re.compile(
    r"""(?ix)(?P<k>\bauthorization["']?\s*(?:[:=]|%%3[dD])\s*)(?P<v>digest\s+[^\r\n]{1,%d}|"[^"\r\n]{0,%d}"?|'[^'\r\n]{0,%d}'?"""
    r"""|(?:[A-Za-z][\w-]{0,30}\s+)?[^\s,;&}]{1,%d})""" % (_RUN, _RUN, _RUN, _RUN))                                   # any scheme word, then the value
_CLI_FLAG = re.compile(
    r"""(?ix)(?P<k>(?<![\w-])--(?:[\w-]{0,40}-)?(?:password|passwd|passphrase|token|secret|api-?key|credential)\s+)"""
    r"""(?P<v>"[^"\r\n]{0,%d}"?|'[^'\r\n]{0,%d}'?|[^\s-]\S{0,%d})""" % (_RUN, _RUN, _RUN))                         # --password X (not --tokens-file)
_CURL_USER = re.compile(r"""(?x)(?P<k>(?<![\w-])(?:-u|--user)\s+)(?P<v>["']?[^\s:'"]{1,64}:[^\s'"]{1,%d}["']?)""" % _RUN)   # curl -u user:password
_SENSITIVE_NAME = re.compile(r"(?i)(key|secret|token|pass|pwd|credential|auth|database_url|dsn|^lynx_)")
WITHHELD = "[line withheld: scrub failed]"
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


_UNESCAPED = {'"': re.compile(r'(?<!\\)"'), "'": re.compile(r"(?<!\\)'")}


def _close_open_quote(text: str, ctx: int) -> str:
    """text[ctx:], except that a quoted value which OPENED before ctx (an odd number of unescaped quotes of one kind earlier on the same line) is replaced
    by REDACTED up to its closing quote, or to the end of the line when it has none: the window cannot see the key in front of such a value, so it is
    treated as a secret. (An apostrophe in prose can fake an open quote: that only costs the start of one line.)"""
    window = text[ctx:]
    if ctx == 0:
        return window
    begin = text.rfind("-----BEGIN ", 0, ctx)                              # a private-key block that began before the window and has not ended
    if begin >= 0 and _PEM_OPEN.match(text, begin) and text.find("-----END ", begin, ctx) < 0:
        end = window.find("-----END ")
        if end < 0:
            return REDACTED
        close = window.find("-----", end + 9)
        return REDACTED + window[(close + 5 if close >= 0 else len(window)):]
    line_start = text.rfind("\n", 0, ctx) + 1
    before = text[line_start:ctx]
    for q, rx in _UNESCAPED.items():
        if len(rx.findall(before)) % 2 == 1:
            end = window.find("\n")
            end = len(window) if end < 0 else end
            m = rx.search(window, 0, end)
            return REDACTED + window[(m.end() if m else end):]
    return window


def _cut_tail(text: str, limit: int) -> tuple[str, str]:
    """The mirror image: scrub text[start - _CUT_BACK:] (start = len - limit), keep its last `limit` characters, and when the cut lands inside a run of
    non-whitespace drop the leading run, putting REDACTED in its place."""
    ctx = max(0, len(text) - limit - _CUT_BACK)
    w = _scrub(_close_open_quote(text, ctx))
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
    """Fail-closed front of the scrub: any internal fault returns WITHHELD, never the input."""
    try:
        return _scrub_capped(text.replace("\x00", "\\x00"))
    except Exception:                                                      # noqa: BLE001 - fail closed
        return WITHHELD


def _scrub_capped(text: str) -> str:
    """Scrub at most SCRUB_MAX characters (messages and extras keep the head only); the rest is DROPPED and replaced by "[TRUNCATED n chars]", so nothing
    unscrubbed is ever logged and the cost is bounded (the patterns are bounded too: an attacker-sized string cannot stall logging)."""
    if len(text) > SCRUB_MAX:
        kept, stand_in = _cut_head(text, SCRUB_MAX)
        return kept + stand_in + f"[TRUNCATED {len(text) - len(kept)} chars]"
    return _scrub(text)


def scrub_exception(text: str) -> str:
    """Fail-closed front of the exception scrub (see `_scrub_exception`)."""
    try:
        return _scrub_exception(text.replace("\x00", "\\x00"))
    except Exception:                                                      # noqa: BLE001 - fail closed
        return WITHHELD


def _scrub_exception(text: str) -> str:
    """Exception text over the cap keeps its head and its tail (EXC_HALF characters each, scrubbed with context, the cut rules of `_cut_head` and
    `_cut_tail` at both inner edges) with "[TRUNCATED n chars]" between them, so the final `ValueError: ...` line survives."""
    if len(text) <= SCRUB_MAX:
        return _scrub(text)
    head, head_mark = _cut_head(text, EXC_HALF)
    tail, tail_mark = _cut_tail(text, EXC_HALF)
    return head + head_mark + f"[TRUNCATED {max(0, len(text) - len(head) - len(tail))} chars]" + tail_mark + tail

def _env_pass(text: str) -> str:
    """The value of any sensitive environment variable, and the password part of a URL value."""
    for name, value in os.environ.items():
        if len(value) >= 6 and _SENSITIVE_NAME.search(name):
            text = text.replace(value, REDACTED)
            for part in re.split(r"[\s,;]", value):
                if "://" in part:
                    tail = part.split("://", 1)[1]
                    if "@" in tail:
                        cred = tail.split("@", 1)[0]
                        if len(cred) >= 4:
                            text = text.replace(cred, REDACTED)
    return text


def _scrub(text: str) -> str:
    text = _PEM.sub(REDACTED, text)
    text = _COOKIE.sub(lambda m: m.group("k") + REDACTED, text)
    text = _AUTH_HEADER.sub(lambda m: m.group("k") + REDACTED, text)
    text = _CLI_FLAG.sub(lambda m: m.group("k") + REDACTED, text)
    text = _CURL_USER.sub(lambda m: m.group("k") + REDACTED, text)
    text = _URL_CRED.sub(REDACTED + "@", text)
    text = _EMAIL.sub(REDACTED, text)                                     # before user:pw@host, so see:bob@example.com is one email
    text = _BARE_CRED.sub(lambda m: m.group(1) + ":" + REDACTED + "@", text)
    text = _BEARER.sub(lambda m: m.group(1) + " " + REDACTED, text)
    text = _NAMED_SECRET.sub(lambda m: m.group("k") + REDACTED, text)
    text = _URL_SECRET_QS.sub(lambda m: m.group(1) + REDACTED, text)
    text = _env_pass(text)
    text = _FIELD_KV.sub(lambda m: m.group("k") + REDACTED, text)
    text = _SECRET_KV.sub(lambda m: m.group("k") + REDACTED, text)
    text = _JWT.sub(REDACTED, text)
    text = _HEX64.sub(REDACTED, text)
    text = _PAYMENT_ID.sub(REDACTED, text)
    text = _CARD.sub(_card, text)
    return _PHONE.sub(REDACTED, text)


def _scrub_value(key: str, value):
    if key in PERSONAL_FIELDS or key.endswith("_email") or key in ("email", "phone", "token", "authorization"):
        return REDACTED
    if isinstance(value, str):
        return scrub(value)
    try:
        shown = repr(value)
    except Exception:                                                      # noqa: BLE001
        return REDACTED
    cleaned = scrub(shown)
    return value if cleaned == shown else cleaned                          # any type: scrubbed through its repr, kept as is when nothing is found


def _patch(record) -> None:
    try:
        _patch_record(record)
    except Exception:                                                      # noqa: BLE001 - fail closed: nothing of the record survives
        record["message"] = WITHHELD
        record["exception"] = None
        record["extra"].update({k: REDACTED for k in list(record["extra"])})


def _patch_record(record) -> None:
    msg = scrub(record["message"])
    exc = record["exception"]
    if exc is not None and exc.type is not None:
        text = "".join(traceback.format_exception(exc.type, exc.value, exc.traceback))
        msg += "\n" + scrub_exception(text).rstrip()
        record["exception"] = None
    record["message"] = msg
    record["extra"].update({k: _scrub_value(k, v) for k, v in list(record["extra"].items())})


_patch._lynx_scrubber = True                 # marks the patcher as this scrubber's, whichever copy of the module installed it


def install() -> None:
    """Install for every sink (existing and later ones). Refuses when another patcher is already configured (it would be replaced, silently)."""
    if not hasattr(logger._core, "patcher"):
        raise RuntimeError("this loguru has no core patcher attribute: the scrubber cannot check for another patcher; update api/privacy/scrubber.py")
    current = logger._core.patcher
    if current is not None and current is not _patch and not getattr(current, "_lynx_scrubber", False):      # a copy of this module imported twice is still ours
        raise RuntimeError("a loguru patcher is already configured; the scrubber will not replace it")
    logger.configure(patcher=_patch)


def uninstall() -> None:
    """Removes the scrubber's patcher (tests); another patcher is left alone."""
    current = getattr(logger._core, "patcher", None)
    if current is _patch or getattr(current, "_lynx_scrubber", False):
        logger._core.patcher = None
