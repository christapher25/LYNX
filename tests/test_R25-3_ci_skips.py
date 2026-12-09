"""R25-3 (TESTER's R25-1 LOW): the skip check of scripts/ci_equivalent.py counts distinct ids, reads the count from the FINAL summary line only, and
logs the allowance list's size and its diff against the merge base's list. Fake runners only."""
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


T = _load("r25_3_t", "tests/test_R25-1_ci_equivalent.py")
CI = T.CI
A, B, C = "tests/invariants/a.py::t1", "tests/invariants/b.py::t2[x]", "tests/invariants/c.py::t3"
BASE_SHA = "b" * 40
env = T.env                                                    # the fixture of the R25-1 tests


class Runner(T.FakeRunner):
    """Fake clone with an allowance file, a chosen pytest output, and a chosen merge base with its own allowance file."""

    def __init__(self, expected=(A, B), out_lines=(), final="=== 834 passed in 250s ===", base_file=None, base_ok=True, **kw):
        super().__init__(**kw)
        self.expected, self.base_file, self.base_ok = list(expected), base_file, base_ok
        self.pytest_out = "\n".join([*out_lines, final])

    def __call__(self, cmd, *, cwd=None, env=None):
        c = [str(x) for x in cmd]
        if "clone" in c:
            t = Path(c[-1])
            (t / "tests" / "invariants").mkdir(parents=True)
            (t / T.SKIP_FILE).write_text("# x\n" + "\n".join(f"{i} | needs data" for i in self.expected) + "\n", encoding="utf-8")
        if "merge-base" in c:
            self.calls.append((c, cwd, env))
            return (0, BASE_SHA + "\n") if self.base_ok else (1, "fatal: no merge base\n")
        if "show" in c and any(x.endswith(":" + T.SKIP_FILE) for x in c):
            self.calls.append((c, cwd, env))
            return (0, "# x\n" + "\n".join(f"{i} | needs data" for i in (self.base_file or [])) + "\n") if self.base_file is not None else (128, "fatal: path does not exist\n")
        return super().__call__(cmd, cwd=cwd, env=env)


def log(env):
    return next(env["log_dir"].glob("*.txt")).read_text(encoding="utf-8")


def sk(i):
    return f"{i} SKIPPED (needs data) [ 5%]"


# ---------------------------------------------------------------------------------------------------------------- distinct ids, exact count
def test_a_duplicated_skip_line_counts_once_and_the_summary_must_equal_the_distinct_count(env):
    assert T.go(env, Runner(out_lines=[sk(A), sk(A), sk(B)], final="=== 832 passed, 2 skipped in 5s ===")) == 0


def test_a_summary_that_counts_the_duplicate_twice_fails(env):
    assert T.go(env, Runner(out_lines=[sk(A), sk(A)], final="=== 832 passed, 2 skipped in 5s ===")) == 1


def test_a_summary_smaller_than_the_named_ids_fails(env):
    assert T.go(env, Runner(out_lines=[sk(A), sk(B)], final="=== 832 passed, 1 skipped in 5s ===")) == 1


def test_named_skips_with_no_skipped_count_in_the_summary_fail(env):
    assert T.go(env, Runner(out_lines=[sk(A)], final="=== 833 passed in 5s ===")) == 1


# ---------------------------------------------------------------------------------------------------------------- the final line only
def test_a_skipped_count_printed_earlier_in_the_output_is_ignored(env):
    r = Runner(out_lines=["some test printed: 99 skipped", sk(A)], final="=== 833 passed, 1 skipped in 5s ===")
    assert T.go(env, r) == 0


def test_a_final_line_with_no_skipped_count_means_zero_whatever_came_before(env):
    assert T.go(env, Runner(out_lines=["a test printed 5 skipped"], final="=== 834 passed in 5s ===")) == 0


def test_the_count_is_read_from_the_last_nonempty_line_even_with_trailing_blank_lines(env):
    r = Runner(out_lines=["noise 7 skipped", sk(A)], final="=== 833 passed, 1 skipped in 5s ===\n\n")
    assert T.go(env, r) == 0


# ---------------------------------------------------------------------------------------------------------------- the allowance list in the log
def test_the_log_gives_the_size_of_the_allowance_list_and_its_diff_against_the_merge_base(env):
    r = Runner(expected=[A, B, C], base_file=[A, "tests/invariants/old.py::gone"])
    T.go(env, r)
    text = log(env)
    assert "allowance list: 3 entries" in text and "merge base " + BASE_SHA[:10] in text
    assert f"added since the merge base: {B}" in text and f"added since the merge base: {C}" in text
    assert "removed since the merge base: tests/invariants/old.py::gone" in text
    merge_base_call = [c for c, _, _ in r.calls if "merge-base" in c][0]
    assert merge_base_call[-2:] == [T.SHA, "main"] or merge_base_call[-1] == "main"


def test_an_unchanged_allowance_list_says_so(env):
    T.go(env, Runner(expected=[A, B], base_file=[A, B]))
    assert "allowance list: 2 entries" in log(env) and "unchanged since the merge base" in log(env)


def test_an_unavailable_merge_base_is_logged_and_now_fails_closed(env):          # R25-6: was 'not fatal'
    assert T.go(env, Runner(base_ok=False)) == 1
    assert "merge base unavailable" in log(env)


def test_a_merge_base_without_the_file_counts_every_entry_as_added(env):
    T.go(env, Runner(expected=[A, B], base_file=None))
    text = log(env)
    assert "no allowance file at the merge base" in text and f"added since the merge base: {A}" in text
