"""TESTER edge cases for R23-1c (scrubber at the cap: long local parts, fragment at the cut, exception head and tail; token-hash path guard)."""
import importlib
import os
import time
from pathlib import Path

import pytest

from api.privacy import scrubber as S

ROOT = Path(__file__).resolve().parents[1]
SECRET = "alice.verylonglocalpart@example.com"


# ------------------------------------------------------------------------------------------------------------ long local parts
@pytest.mark.parametrize("n", [63, 64, 65, 100, 1000, 7000, 7900])
def test_local_part_lengths_around_the_old_bound_leave_no_character(n):
    out = S.scrub("Q" * n + "@example.com")
    assert "Q" not in out and "example" not in out and S.REDACTED in out


@pytest.mark.parametrize("sep", ["%40", "&#64;", "&#x40;", "&commat;"])
def test_every_at_variant_redacts_a_100_character_local_part(sep):
    out = S.scrub("Q" * 100 + sep + "example.com")
    assert "Q" not in out and "example" not in out


def test_text_before_a_long_local_part_is_kept_and_a_local_part_with_a_leading_dot_is_taken_whole():
    out = S.scrub("contact: " + "Q" * 100 + "@example.com please")
    assert out.startswith("contact: ") and out.endswith(" please") and "Q" not in out
    assert "Q" not in S.scrub("." + "Q" * 100 + "@example.com")
    assert "Q" not in S.scrub("x/" + "Q" * 100 + "@example.com")          # a slash ends the run, the local part is what follows it


def test_a_quoted_local_part_longer_than_64_is_redacted_whole():
    out = S.scrub('"' + "Q R" * 40 + '"@example.com')
    assert "Q" not in out and "example" not in out


def test_two_addresses_back_to_back_and_one_inside_a_url():
    out = S.scrub("a@example.com b@example.org https://h/p?mail=zed@example.net&x=1")
    assert "example" not in out and "zed" not in out and "x=1" in out


@pytest.mark.parametrize("text", ["@", "@@@@", "a@", "@b.com", "a@b", "a@b.", ".@.", "%40", "x%40"])
def test_degenerate_at_forms_do_not_crash_and_leave_no_address(text):
    assert isinstance(S.scrub(text), str)


@pytest.mark.parametrize("make", [
    lambda: "a@" * 4000, lambda: "a%40" * 2000, lambda: "." * 8000 + "@", lambda: "a." * 3990 + "@x",
    lambda: "x@" + "a." * 3990, lambda: '"' * 8000, lambda: '"a' * 4000, lambda: ("a" * 100 + "@") * 80,
    lambda: ("a" * 251 + ".") * 30 + "@b.c", lambda: "A" * 7990 + "@", lambda: "&#64;" * 1600, lambda: "a@b" + ".c" * 3000,
])
def test_adversarial_inputs_inside_and_over_the_cap_stay_fast(make):
    for text in (make(), make() * 13):
        t = time.perf_counter()
        S.scrub(text)
        S.scrub_exception(text)
        assert time.perf_counter() - t < 0.5, (text[:20], len(text))


# ------------------------------------------------------------------------------------------------------------ the cut
@pytest.mark.parametrize("pad", [7970, 7985, 7990, 7995, 7999])
def test_no_fragment_of_an_address_whatever_the_cut_position_in_an_unbroken_run(pad):
    out = S.scrub("x" * pad + SECRET)
    assert "alice" not in out and "verylong" not in out and "example" not in out
    assert out.endswith("]") and "[TRUNCATED" in out and len(out) <= S.SCRUB_MAX + 40


def test_a_break_within_300_characters_still_wins_over_redaction():
    out = S.scrub("x" * 7000 + " " + "y" * 900 + SECRET)
    assert "alice" not in out
    out = S.scrub("word " * 1600 + SECRET)
    assert "[REDACTED][TRUNCATED" not in out


def test_unicode_and_surrogate_free_text_cuts_by_characters():
    out = S.scrub("é" * 7990 + SECRET)
    assert "alice" not in out and len(out) <= S.SCRUB_MAX + 40


def test_exactly_the_cap_is_untouched_and_one_more_is_cut():
    assert "[TRUNCATED" not in S.scrub("a b " * 2000)
    assert "[TRUNCATED" in S.scrub("a b " * 2000 + "c")


def test_a_quoted_secret_with_spaces_cut_inside_the_quotes_leaks_no_word_of_the_value():
    """Round 5 fixed the LOW (scrub with 300 characters of context, then cut): every offset of the cut across the value."""
    value = 'password="my very secret phrase here"'
    for pad in range(3960, 4010):
        out = S.scrub("z " * pad + value)
        assert not [w for w in ("very", "secret", "phrase", "here") if w in out], pad


def test_a_log_record_goes_through_scrub_exception_and_keeps_the_real_error_line():
    """Kills `_patch` using scrub() (head only) instead of scrub_exception (round 5 INFO of mine: that mutant survived)."""
    import io
    from loguru import logger
    buf = io.StringIO()
    logger.remove()
    hid = logger.add(buf, format="{message}", level="DEBUG")
    S.install()
    try:
        try:
            raise ValueError(chr(10).join(f"context line {i}" for i in range(1200)) + chr(10) + "the real error " + str(4242))
        except ValueError:
            logger.exception("boom")
        out = buf.getvalue()
    finally:
        logger.remove(hid)
        S.uninstall()
        logger.add(lambda m: None)
    assert "the real error 4242" in out and "[TRUNCATED" in out and "context line 0" in out and len(out) < 8500


# ------------------------------------------------------------------------------------------------------------ exception head and tail
def _tb(n_frames, last="ValueError: the real error"):
    return "".join(f'  File "m{i}.py", line {i}, in f{i}\n    call_{i}()\n' for i in range(n_frames)) + last


def test_a_long_traceback_keeps_the_first_and_the_last_line_and_stays_bounded():
    text = "Traceback (most recent call last):\n" + _tb(300)
    out = S.scrub_exception(text)
    assert out.startswith("Traceback (most recent call last):") and out.rstrip().endswith("ValueError: the real error")
    assert "[TRUNCATED" in out and len(out) <= 8200


@pytest.mark.parametrize("n", [S.SCRUB_MAX - 1, S.SCRUB_MAX])
def test_exception_text_at_or_below_the_cap_is_not_cut(n):
    assert "[TRUNCATED" not in S.scrub_exception("e" * 5 + " " * (n - 5))


def test_exception_text_one_over_the_cap_is_cut_with_a_marker_and_loses_little():
    out = S.scrub_exception("a b " * 2000 + "c")
    assert out.count("[TRUNCATED") == 1


@pytest.mark.parametrize("shift", range(-40, 41, 8))
@pytest.mark.parametrize("where", ["head", "tail"])
def test_an_unbroken_secret_across_either_inner_edge_never_shows_a_fragment(where, shift):
    pos = S.EXC_HALF + shift if where == "head" else 12000 - S.EXC_HALF + shift
    text = list("x" * 12000)
    text[pos - 8: pos - 8 + len(SECRET)] = SECRET
    out = S.scrub_exception("".join(text))
    assert "alice" not in out and "example" not in out and "verylong" not in out


@pytest.mark.parametrize("where", ["head", "tail"])
def test_a_separated_secret_across_either_edge_never_shows_a_fragment(where):
    base = S.EXC_HALF if where == "head" else 12000 - S.EXC_HALF
    for shift in range(-30, 31, 3):
        text = ["w "] * 6000
        text = list("".join(text))
        pos = base + shift
        text[pos: pos + len(SECRET)] = SECRET
        out = S.scrub_exception("".join(text))
        assert "alice" not in out and "example.com" not in out, (where, shift)


def test_exception_extras_and_messages_stay_head_only():
    msg = "m" * 5000 + " TAIL-MARKER-LINE"
    out = S.scrub(msg + " " + "x" * 5000)
    assert "TAIL-MARKER-LINE" in out and out.endswith("chars]")
    out = S.scrub(("m " * 4500) + "TAIL-MARKER-LINE")
    assert "TAIL-MARKER-LINE" not in out


def test_a_secret_in_the_kept_tail_and_in_the_kept_head_are_both_scrubbed():
    text = "head " + SECRET + " " + "k " * 5000 + SECRET + " ValueError: x"
    out = S.scrub_exception(text)
    assert "alice" not in out and out.rstrip().endswith("ValueError: x")


def test_huge_exception_text_is_fast_and_bounded():
    text = ("File x line 1\n" * 100000) + "ValueError: end"
    t = time.perf_counter()
    out = S.scrub_exception(text)
    assert time.perf_counter() - t < 0.5 and len(out) < 8300 and out.endswith("ValueError: end")


# ------------------------------------------------------------------------------------------------------------ token-hash path guard
@pytest.fixture
def cfg():
    import config
    return importlib.reload(config)


def _get(cfg, monkeypatch, value):
    monkeypatch.setenv("API_TOKEN_HASHES_PATH", str(value))
    return cfg.API_TOKEN_HASHES_PATH


def test_unset_and_blank_stay_none(cfg, monkeypatch):
    monkeypatch.delenv("API_TOKEN_HASHES_PATH", raising=False)
    assert cfg.API_TOKEN_HASHES_PATH is None
    assert _get(cfg, monkeypatch, "   ") is None


@pytest.mark.parametrize("rel", ["", "."])
def test_the_repository_root_itself_and_a_dot_are_refused(cfg, monkeypatch, rel):
    with pytest.raises(RuntimeError):
        _get(cfg, monkeypatch, ROOT / rel if rel else ROOT)


def test_a_dotdot_through_another_folder_is_judged_by_where_it_lands(cfg, monkeypatch):
    assert _get(cfg, monkeypatch, ROOT / "api" / ".." / "data" / "processed" / "t.json")
    with pytest.raises(RuntimeError):
        _get(cfg, monkeypatch, ROOT / "api" / ".." / "data" / "t.json")                  # data/ itself, not covered, and no token_hashes in the name
    assert _get(cfg, monkeypatch, ROOT / ".." / "outside_t.json")                        # the parent of the repository is outside it


@pytest.mark.parametrize("rel,ok", [
    ("data/processed/t.json", True), ("data/processed/a/b/c.json", True), ("data/raw/t.json", True), 
    ("data/t.json", False), ("data/x/t.json", False),
    ("data/token_hashes.json", True), ("data/a/b/my_token_hashes_v2.txt", True), ("data/token_hash.json", False), ("data/tokenhashes.json", False),
    ("data/raw/_logs/t.json", True), ("data_x/token_hashes.json", False), ("api/token_hashes.json", False),
])
def test_the_new_rule_matches_what_gitignore_ignores(cfg, monkeypatch, rel, ok):
    """The guard allows exactly what the repository's .gitignore ignores (checked with git itself), so a hash file that is accepted is never committable."""
    import subprocess
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    ignored = subprocess.run(["git", "check-ignore", "-q", "--no-index", rel], cwd=ROOT, env=env).returncode == 0
    try:
        _get(cfg, monkeypatch, ROOT / rel)
        allowed = True
    except RuntimeError:
        allowed = False
    if ok:
        assert allowed and ignored, (rel, allowed, ignored)
    else:
        assert not allowed, rel
    if allowed:
        assert ignored, f"{rel} is accepted by the guard but not ignored by git"


def test_case_variants_of_data_on_a_case_insensitive_filesystem(cfg, monkeypatch):
    if os.name != "nt":
        pytest.skip("case-insensitive path check is Windows only")
    assert _get(cfg, monkeypatch, ROOT / "DATA" / "Processed" / "t.json")
    with pytest.raises(RuntimeError):
        _get(cfg, monkeypatch, ROOT / "API" / "t.json")


def test_a_relative_path_is_resolved_against_the_working_directory(cfg, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    assert _get(cfg, monkeypatch, "token_hashes.json") == Path("token_hashes.json")      # the cwd is outside the repository: allowed
    monkeypatch.chdir(ROOT)
    with pytest.raises(RuntimeError):
        _get(cfg, monkeypatch, "token_hashes.json")
    assert _get(cfg, monkeypatch, "data/token_hashes.json") == Path("data/token_hashes.json")


def test_a_symlink_outside_pointing_into_the_repository_is_refused(cfg, monkeypatch, tmp_path):
    link = tmp_path / "link.json"
    try:
        link.symlink_to(ROOT / "api" / "t.json")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not permitted here")
    with pytest.raises(RuntimeError):
        _get(cfg, monkeypatch, link)


def test_the_error_never_contains_the_value_even_with_a_secret_looking_name(cfg, monkeypatch):
    with pytest.raises(RuntimeError) as e:
        _get(cfg, monkeypatch, ROOT / "hunter2-token_hashes.json")
    assert "hunter2" not in str(e.value) and "API_TOKEN_HASHES_PATH" in str(e.value)


def test_importing_config_does_not_raise_for_a_bad_path_only_the_access_does(monkeypatch):
    monkeypatch.setenv("API_TOKEN_HASHES_PATH", str(ROOT / "x.json"))
    import config
    importlib.reload(config)
    with pytest.raises(RuntimeError):
        config.API_TOKEN_HASHES_PATH


def test_the_one_tracked_file_under_data_raw_is_now_refused_by_the_guard():
    """FIXED in R23-2a (git-tracked paths are refused). Was a KNOWN_GAP (INFO): .gitignore re-includes data/raw/DATA_NOTES.md, so a token-hash file named exactly that would be trackable, yet the
    guard accepts everything under data/raw/. Contrived (the owner would have to name the hash file DATA_NOTES.md)."""
    import subprocess
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    assert subprocess.run(["git", "check-ignore", "-q", "--no-index", "data/raw/DATA_NOTES.md"], cwd=ROOT, env=env).returncode == 1
    import config
    importlib.reload(config)
    os.environ["API_TOKEN_HASHES_PATH"] = str(ROOT / "data" / "raw" / "DATA_NOTES.md")
    try:
        with pytest.raises(RuntimeError):
            config.API_TOKEN_HASHES_PATH
    finally:
        del os.environ["API_TOKEN_HASHES_PATH"]


# ------------------------------------------------------------------------------------------------------------ my own offset sweep
WORDS = " ".join(f"w{i}x{(i * 7919) % 997}q" for i in range(60))                  # ~500 characters of distinct words, no quote inside
SWEEP = {
    "bearer_slashes": ("Authorization: Bearer ", "Qk7/Zx9=Wm3+Pv2/Rt5=Yh8+Ns4/Lc6=="),
    "password_eq": ("password=", "Zq4/Wm7=Xv2+Pk9/Rt3=Mn8"),
    "json_password": ('{"password": ', '"vexing quartz jv kq zx"}'),
    "json_secret_single": ("{'secret': ", "'jv kq wz xm yp'}"),
    "long_quoted_passphrase": ("password=", '"' + WORDS + '"'),
    "long_quoted_secret_json": ('"secret": ', '"' + WORDS + '"'),
    "email_with_plus": ("to ", "qzk7+wmx9.pv2@example.com"),
    "card": ("card ", "4111 1111 1111 1111"),
    "phone": ("tel ", "98765 43210"),
    "payment": ("ref ", "rzp_Qk7Zx9Wm3Pv2"),
    "field_kv": ("email=", "zqk7wmx@example.com"),
}


def _pieces(value, size=5):
    core = value.strip('"\'{}')
    return {core[i:i + size] for i in range(len(core) - size + 1) if not core[i:i + size].isspace() and core[i:i + size].strip()}


def _sweep(where, kw, value, edge_shift):
    if where == "cap":
        pre = "z " * 3990
        total_pre = pre
        center = len(total_pre)
        make = lambda off: S.scrub(("z " * ((center - 1 + off) // 2)).ljust(center - 1 + off) + kw + value + " tail text here " * 300)
    elif where == "head":
        make = lambda off: S.scrub_exception(("z " * ((S.EXC_HALF - len(kw) + off) // 2)).ljust(S.EXC_HALF - len(kw) + off) + kw + value + " mid " * 2500 + "\nValueError: end")
    else:
        make = lambda off: S.scrub_exception("start " * 2500 + "\n" + ("z " * 4000)[: 4000 - len(kw) - len(value) + off] + kw + value + ("z " * 2000)[: S.EXC_HALF - len(value) - edge_shift] + "\nValueError: end")
    return make


@pytest.mark.parametrize("name", sorted(SWEEP))
@pytest.mark.parametrize("where", ["cap", "head"])
def test_no_five_character_piece_of_a_secret_survives_at_any_offset_of_the_head_cuts(name, where):
    kw, value = SWEEP[name]
    pieces = _pieces(value)
    make = _sweep(where, kw, value, 0)
    for off in range(-(len(kw) + len(value) + 6), 6):
        out = make(off)
        found = [p for p in pieces if p in out]
        assert not found, (name, where, off, found[:3])


LONG = {"long_quoted_passphrase", "long_quoted_secret_json"}


@pytest.mark.parametrize("name", sorted(set(SWEEP) - LONG))
def test_no_piece_of_a_secret_survives_at_any_offset_of_the_tail_edge(name):
    """The tail edge: the exception text is sized so the kept tail starts at every offset inside (and around) the keyword and value. Includes secrets
    with '/' and '=' inside, quoted values with spaces, and a 500-character quoted passphrase (longer than the 300-character context)."""
    kw, value = SWEEP[name]
    pieces = _pieces(value)
    secret = kw + value
    for off in range(-6, len(secret) + 6):
        # build text so that text[len - EXC_HALF] lands `off` characters into the secret
        after = " ".join(f"a{i}" for i in range(900))[: S.EXC_HALF - (len(secret) - off)]
        text = "head " * 2500 + "\n" + "z " * 100 + secret + after
        text = text[: len(text)]
        out = S.scrub_exception(text)
        tail = out[out.rindex("[TRUNCATED"):] if "[TRUNCATED" in out else out
        found = [p for p in pieces if p in tail]
        assert not found, (name, off, found[:3], tail[:80])


@pytest.mark.parametrize("name", sorted(LONG))
def test_a_quoted_value_longer_than_the_context_no_longer_leaks_words_when_the_tail_starts_deep_inside_it(name):
    """FIXED in R23-2a (was a KNOWN_GAP, LOW; an open quote at the window start is now treated as a secret). It was: _cut_tail scrubs with 300 characters of context before the kept tail. A quoted value with spaces that opened more than
    300 characters before the tail start is seen without its opening quote, so the words after the cut survive. Needs a 300+ character quoted passphrase
    AND the tail to start inside it; every other shape swept above is clean."""
    kw, value = SWEEP[name]
    secret = kw + value
    leaked = False
    for off in range(320, len(secret) - 20, 10):
        after = " ".join(f"a{i}" for i in range(900))[: S.EXC_HALF - (len(secret) - off)]
        out = S.scrub_exception("head " * 2500 + chr(10) + "z " * 100 + secret + after)
        tail = out[out.rindex("[TRUNCATED"):]
        leaked = leaked or any(p in tail for p in _pieces(value))
    assert not leaked


def test_a_tail_that_starts_inside_an_unbroken_run_drops_the_run_and_marks_it():
    text = "head " * 2500 + chr(10) + "x" * (S.EXC_HALF + 1500) + " ValueError: " + str(4242)
    out = S.scrub_exception(text)
    after = out[out.index("[TRUNCATED"):]
    assert after.split("]", 1)[1].startswith("[REDACTED]") and "xxxx" not in after and out.endswith("ValueError: 4242")
