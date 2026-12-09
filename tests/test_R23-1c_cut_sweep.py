"""R23-1c security round: a keyed secret never leaks at ANY cut offset. The cut is swept over every offset of the secret at all three cut points: the
message cap of scrub() (8000), the head edge of scrub_exception (EXC_HALF) and its tail edge (len - EXC_HALF). Padding is whitespace only, so a keyword
glued to padding cannot fake a pass or a fail. A leak is any 4-character piece of the secret's value appearing in the output."""
import pytest

from api.privacy import scrubber as S

# (keyword part, value part). The value is built from distinct characters, with '/' '=' '+' inside, as base64 and passwords have.
CASES = {
    "bearer": ("Authorization: Bearer ", "Qk7/Zx9=Wm3+Pv2/Rt5=Yh8+Ns4/Lc6=="),
    "basic": ("Authorization: Basic ", "dXNlcjpQazc/Wm39PXZ2"),
    "password": ("password=", "Zq4/Wm7=Xv2+Pk9/Rt3="),
    "secret": ("secret: ", "Jh6/Bn2=Vc8+Mx5/Lk1"),
    "email": ("contact ", "qzk7wmx9.pv2rt5@example.com"),
    "jwt": ("token ", "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJRazdXbTM.Zx9Pv2Rt5Yh8Ns4Lc6Jh1"),
    "quoted_email": ("mail ", '"qzk7 wmx9"@example.com'),
    "pw_quoted": ("password=", '"vexing quartz phrase jv kq"'),
    "secret_single_quoted": ("secret: ", "'jv kq wz xm yp'"),
    "field_quoted": ("email=", '"zkq wvx@example.com"'),
}


def leaks(out: str, value: str) -> list[str]:
    core = value.split("@")[0].strip('"') if "@" in value else value
    return [core[i:i + 4] for i in range(len(core) - 3) if core[i:i + 4] in out]


@pytest.mark.parametrize("name", list(CASES))
def test_sanity_the_secret_is_scrubbed_whole_when_nothing_is_cut(name):
    kw, val = CASES[name]
    assert not leaks(S.scrub(f"x {kw}{val} y"), val)


def _text(name, o, where):
    """Text with the secret placed so that the cut point falls at offset o inside `kw + val` (o = 0 .. len)."""
    kw, val = CASES[name]
    secret = kw + val
    if where == "cap":                                        # scrub(): kept head = text[:8000]
        a, cut = 8000 - o, 8000
        return " " * a + secret + " " * 200
    if where == "head":                                       # scrub_exception: head edge at EXC_HALF
        return " " * (S.EXC_HALF - o) + secret + " " * 6000
    # tail edge: start = len(text) - EXC_HALF falls at offset o inside the secret
    return " " * 6000 + secret + " " * (S.EXC_HALF - len(secret) + o)


def _run(name, where, o):
    t = _text(name, o, where)
    return S.scrub(t) if where == "cap" else S.scrub_exception(t)


@pytest.mark.parametrize("where", ["cap", "head", "tail"])
@pytest.mark.parametrize("name", list(CASES))
def test_no_part_of_a_keyed_secret_leaks_at_any_offset_of_the_cut(name, where):
    kw, val = CASES[name]
    bad = {}
    for o in range(len(kw) + len(val) + 2):
        out = _run(name, where, o)
        got = leaks(out, val)
        if got:
            bad[o] = got
    assert not bad, bad


@pytest.mark.parametrize("where", ["cap", "head", "tail"])
def test_the_truncated_count_is_the_number_of_dropped_original_characters(where):
    name = "bearer"
    t = _text(name, 5, where)
    out = _run(name, where, 5)
    import re
    n = int(re.search(r"\[TRUNCATED (\d+) chars\]", out).group(1))
    if where == "tail":
        assert len(t) - 2 * S.EXC_HALF <= n <= len(t) - S.EXC_HALF     # at least the characters between the head and the tail start (more when a leading run is dropped)
    elif where == "head":
        assert 0 < n < len(t)
    else:
        assert n >= len(t) - 8000


def test_an_unterminated_quoted_value_is_redacted_to_the_end_of_the_input():
    for kw, val in [("password=", '"my very secret phrase here'), ("secret: ", "'a b c d e"), ("email=", '"zkq wvx more words')]:
        out = S.scrub(f"head {kw}{val}")
        assert "very" not in out and "b c" not in out and "wvx" not in out and "[REDACTED]" in out, out


def test_the_reported_example_leaks_nothing_at_the_head_edge():
    text = "z " * 1995 + 'password="my very secret phrase here" and more text ' + "q " * 5000
    out = S.scrub_exception(text)
    assert "very" not in out and "secret phrase" not in out


def test_a_logged_exception_goes_through_scrub_exception_end_to_end_and_keeps_the_final_line():
    import io
    from loguru import logger
    buf = io.StringIO()
    logger.remove()
    hid = logger.add(buf, format="{message}", level="DEBUG")
    S.install()
    try:
        try:
            raise ValueError("x " * 7500 + "final ValueError text")
        except ValueError:
            logger.exception("boom")
        out = buf.getvalue()
    finally:
        logger.remove(hid)
        S.uninstall()
        logger.add(lambda m: None)
    assert "[TRUNCATED" in out and out.rstrip().endswith("final ValueError text") and "ValueError: " in out.splitlines()[-1]
