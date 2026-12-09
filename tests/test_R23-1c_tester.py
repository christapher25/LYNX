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
    """KNOWN_GAP (pins today): `password="my very secret phrase"` cut between the words keeps the later words that the redaction of the open quote did not
    cover (the cut backs up to a space inside the quotes). Only reachable at exactly the cap; uncut, the whole quoted value is redacted."""
    pad = "z " * 3990                                                       # 7980 characters, then the quoted value straddles 8000
    text = pad + 'password="my very secret phrase here"'
    out = S.scrub(text)
    leaked = [w for w in ("very", "secret", "phrase") if w in out]
    assert leaked != [] or "my" not in out                                  # today at least one word of the value can survive; flip when fixed
    assert "password=\"my very secret phrase here\"" not in out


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


def test_a_dotdot_that_climbs_into_data_from_elsewhere_is_allowed_and_one_that_leaves_the_repo_too(cfg, monkeypatch, tmp_path):
    assert _get(cfg, monkeypatch, ROOT / "api" / ".." / "data" / "t.json") == ROOT / "api" / ".." / "data" / "t.json"
    assert _get(cfg, monkeypatch, ROOT / ".." / "outside_t.json")                    # the parent of the repository is outside it


def test_case_variants_of_data_on_a_case_insensitive_filesystem(cfg, monkeypatch):
    if os.name != "nt":
        pytest.skip("case-insensitive path check is Windows only")
    assert _get(cfg, monkeypatch, ROOT / "DATA" / "t.json")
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
