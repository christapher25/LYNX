"""R23-1c: the scrubber at the cap. An over-long local part is redacted whole, the cut never leaves a fragment, and exception text keeps head and tail."""
import time

import pytest

from api.privacy import scrubber

HALF = 4000


# ---------------------------------------------------------------------------------------------------------------- 1. long local parts
@pytest.mark.parametrize("at", ["@", "%40", "&#64;", "&#x40;", "&commat;"])
@pytest.mark.parametrize("n", [65, 100, 1000, 7900])
def test_a_local_part_of_any_length_inside_the_cap_is_redacted_whole(at, n):
    out = scrubber.scrub("mail " + "L" * n + at + "example.com done")
    assert "L" not in out.replace("[REDACTED]", "") and out.startswith("mail [REDACTED]") and out.endswith("done")


def test_the_run_is_taken_whole_even_when_it_has_dots_and_pluses():
    out = scrubber.scrub("to " + "a.b+c" * 30 + "@example.com.")
    assert "a.b" not in out and "[REDACTED]" in out


def test_ordinary_addresses_still_work_and_text_around_them_is_kept():
    assert scrubber.scrub("x bob@example.com y") == "x [REDACTED] y"
    assert scrubber.scrub("see:bob@example.com,") == "see:[REDACTED],"


def test_a_long_run_with_no_at_is_left_alone_and_fast():
    t = time.perf_counter()
    out = scrubber.scrub("L" * 7000)
    assert out == "L" * 7000 and time.perf_counter() - t < 0.05


# ---------------------------------------------------------------------------------------------------------------- 2. the cut
def test_no_fragment_of_an_address_at_the_cut():
    out = scrubber.scrub("x" * 7985 + "alice.verylonglocalpart@example.com more")
    assert "alice" not in out and "verylong" not in out and "[TRUNCATED" in out


def test_the_trailing_unbroken_run_is_replaced_by_the_marker_then_the_truncated_marker():
    out = scrubber.scrub("hello " + "q" * 9000)
    assert out.startswith("hello [REDACTED][TRUNCATED ") and "q" not in out


def test_a_cut_that_finds_a_separator_keeps_the_text_before_it():
    out = scrubber.scrub("word " * 1700)
    assert out.startswith("word word") and "REDACTED" not in out and "[TRUNCATED" in out


# ---------------------------------------------------------------------------------------------------------------- 3. exception text
def _tb():
    return "Traceback (most recent call last):\n" + '  File "x.py", line 1, in f\n    call()\n' * 400 + "ValueError: the real error"


def test_a_long_traceback_keeps_head_tail_and_the_real_error_line():
    tb = _tb()
    assert len(tb) > 15_000
    out = scrubber.scrub_exception(tb)
    assert out.startswith("Traceback (most recent call last):") and out.endswith("ValueError: the real error")
    assert out.count("[TRUNCATED") == 1 and len(out) <= 8200


def test_short_exception_text_is_scrubbed_but_not_cut():
    out = scrubber.scrub_exception("ValueError: bad mail bob@example.com")
    assert out == "ValueError: bad mail [REDACTED]"


def test_messages_keep_the_head_only():
    out = scrubber.scrub("head " + "word " * 5000 + "TAILMARK")
    assert "TAILMARK" not in out and out.count("[TRUNCATED") == 1


def test_head_and_tail_are_each_scrubbed():
    text = "a@example.com " + "pad " * 3000 + "z@example.com"
    out = scrubber.scrub_exception(text)
    assert "example.com" not in out and out.count("[REDACTED]") >= 2


@pytest.mark.parametrize("sep", ["", " "])
@pytest.mark.parametrize("edge", ["head", "tail"])
@pytest.mark.parametrize("shift", [-30, -10, -1, 0, 1, 10, 30])
def test_a_secret_straddling_either_inner_edge_is_never_logged(edge, sep, shift):
    secret = "straddle.person@example.com"
    n = 12_000
    pos = HALF if edge == "head" else n - HALF
    filler = ("w" if sep == "" else "w ")
    left = (filler * n)[: max(0, pos + shift - len(secret) // 2)]
    text = left + secret + (filler * n)[: n - len(left) - len(secret)]
    out = scrubber.scrub_exception(text)
    for frag in ("straddle", "person", "@example", "example.com", "traddle.p", "erson@"):
        assert frag not in out, (frag, edge, sep, shift)


def test_a_traceback_in_a_log_record_ends_with_the_real_error(tmp_path):
    import io
    from loguru import logger
    buf = io.StringIO()
    logger.remove()
    hid = logger.add(buf, format="{message}", level="DEBUG")
    scrubber.install()
    try:
        try:
            raise ValueError("x" * 20_000 + " the real error")
        except ValueError:
            logger.exception("boom")
        out = buf.getvalue()
    finally:
        logger.remove(hid)
        scrubber.uninstall()
        logger.add(lambda m: None)
    assert "the real error" in out and len(out) < 9_000


# ---------------------------------------------------------------------------------------------------------------- timing
@pytest.mark.parametrize("text", ["a" * 100_000 + "@", "%40" * 40_000, "4" * 100_000, "@" + "a." * 40_000, "Bearer " + "a" * 100_000,
                                  "eyJ" + "a" * 100_000, "L" * 100_000 + "@example.com", "ab" * 50_000],
                         ids=["at", "pct40", "digits", "dots", "bearer", "jwt", "longlocal", "ab"])
def test_the_hundred_thousand_character_cases_stay_under_50_ms(text):
    scrubber.scrub(text)                                                         # warm
    t = time.perf_counter()
    scrubber.scrub(text)
    scrubber.scrub_exception(text)
    assert time.perf_counter() - t < 0.1                                        # two calls, 50 ms each


def test_a_token_fragment_at_the_start_of_the_tail_is_redacted_not_kept():
    """The tail starts inside an unbroken run with no separator within the cut-back window: the fragment (the end of a 64-hex hash, which the hash
    pattern cannot recognise any more) must not be logged."""
    n = 12_000
    start = n - HALF
    token = "9f3a1c" * 11 + "ab"                                                 # 66 hex characters: its last 44 fall inside the tail
    run = token + "k" * 400
    left = ("w " * n)[: start - 22]
    right = ("w " * n)[: n - len(left) - len(run)]
    text = left + run + right
    assert text[start - 1] != " " and len(text) == n
    out = scrubber.scrub_exception(text)
    assert token[30:] not in out and "9f3a1c9f3a1c" not in out and "[REDACTED]" in out
    assert out.endswith("w") or out.endswith("w ")
