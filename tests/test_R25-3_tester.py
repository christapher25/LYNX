"""TESTER edge cases for R25-3 (ci_equivalent skip accounting: distinct ids, final-line count, allowance diff). Fake runners only."""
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


T1 = _load("r25_3_tester_base", "tests/test_R25-1_tester.py")
CI, LISTED, _skip_run, _lines = T1.CI, T1.LISTED, T1._skip_run, T1._lines


def test_the_count_comes_from_the_final_line_and_equals_the_distinct_named_ids(tmp_path):
    ok = _lines(LISTED) + "\n=== 864 passed, 3 skipped in 20s ==="
    assert _skip_run(tmp_path, ok, name="a")[0] == 0
    dup = _lines(LISTED) + "\n" + "tests/invariants/test_a.py::test_one SKIPPED (stray) [ 90%]" + "\n=== 864 passed, 4 skipped in 20s ==="
    assert _skip_run(tmp_path, dup, name="b")[0] == 1                       # 4 counted, 3 distinct named: the old false pass is closed
    fewer = _lines(LISTED) + "\n=== 864 passed, 2 skipped in 20s ==="
    assert _skip_run(tmp_path, fewer, name="c")[0] == 1                      # more named than counted fails too


def test_an_earlier_line_that_says_n_skipped_cannot_move_the_count(tmp_path):
    out = "tests/invariants/test_c.py::test_x[3 skipped rows] PASSED [ 10%]\n=== 867 passed in 20s ==="
    assert _skip_run(tmp_path, out, listed=set(), name="a")[0] == 0
    mid = _lines(LISTED) + "\nnote: 99 skipped\n=== 864 passed, 3 skipped in 20s ==="
    assert _skip_run(tmp_path, mid, name="b")[0] == 0


def test_a_line_after_the_summary_from_stderr_no_longer_changes_the_count(tmp_path):          # R25-5: was INFO (the run failed)
    """INFO. The runner concatenates stdout and stderr; any exit-time line after pytest's summary (a ResourceWarning, a plugin message) becomes the
    'final line', the count reads 0 and a run with listed skips fails. Safe, but it will confuse: take the last line that looks like a summary."""
    out = _lines(LISTED) + "\n=== 864 passed, 3 skipped in 20s ===\nException ignored in: <something>"
    assert _skip_run(tmp_path, out)[0] == 0


def test_a_run_in_which_only_the_listed_skips_ran_does_not_pass(tmp_path):
    """LOW. With every test but the listed skips removed (a deleted directory, a `collect_ignore`, an `-k` in the committed config) the run is
    '3 skipped', exit 0, collect-only '3 tests collected', and every check passes: nothing was tested. Require passed > 0 and passed + skipped +
    xfailed + xpassed = collected, or a committed minimum of collected tests."""
    out = _lines(LISTED) + "\n=== 3 skipped in 1s ==="
    code, _ = _skip_run(tmp_path, out)
    assert code == 1


class Runner:
    def __init__(self, merge_base, show):
        self.merge_base, self.show, self.calls = merge_base, show, []

    def __call__(self, cmd, *, cwd=None, env=None):
        self.calls.append(list(map(str, cmd)))
        if "merge-base" in cmd:
            return self.merge_base
        if "show" in cmd:
            return self.show
        return 0, ""


def _clone_with(tmp_path, lines):
    f = tmp_path / "clone" / "tests" / "invariants"
    f.mkdir(parents=True)
    (f / "ci_expected_skips.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return tmp_path / "clone"


SHA = "a" * 40
BASE = "b" * 40


def test_allowance_diff_reports_added_removed_unchanged_and_a_missing_base_file(tmp_path):
    clone = _clone_with(tmp_path, ["t.py::a | r", "t.py::b | r"])
    r = Runner((0, BASE + "\n"), (0, "# c\nt.py::b | r\nt.py::c | r\n"))
    out = CI.allowance_diff(tmp_path, SHA, clone, r, {})
    assert "allowance list: 2 entries" in out[0] and any("added since the merge base: t.py::a" in l for l in out) and any("removed since the merge base: t.py::c" in l for l in out)
    same = CI.allowance_diff(tmp_path, SHA, clone, Runner((0, BASE), (0, "t.py::a | x\nt.py::b | y\n")), {})
    assert "  unchanged since the merge base" in same
    nofile = CI.allowance_diff(tmp_path, SHA, clone, Runner((0, BASE), (128, "fatal")), {})
    assert "  no allowance file at the merge base" in nofile and any("added since the merge base: t.py::a" in l for l in nofile)


@pytest.mark.parametrize("answer", [(1, "fatal: bad revision"), (0, ""), (0, "not-a-sha\n"), (0, "--upload-pack=x\n"), (0, "a" * 39 + "\n"), (0, "A" * 40 + "\n")])
def test_a_merge_base_that_is_not_a_forty_hex_sha_is_never_used_and_no_show_call_is_made(tmp_path, answer):
    clone = _clone_with(tmp_path, ["t.py::a | r"])
    r = Runner(answer, (0, ""))
    out = CI.allowance_diff(tmp_path, SHA, clone, r, {})
    assert any("merge base unavailable" in l for l in out) and not any("show" in c for c in r.calls)


def test_a_change_from_a_required_skip_to_may_skip_is_shown_as_loosened(tmp_path):          # R25-5: was INFO (read as unchanged)
    """INFO. The diff compares node ids only, so loosening a required skip to `MAY-SKIP` (or editing its reason) reads as 'unchanged'."""
    clone = _clone_with(tmp_path, ["t.py::a | MAY-SKIP: anything"])
    out = CI.allowance_diff(tmp_path, SHA, clone, Runner((0, BASE), (0, "t.py::a | raw data not present\n")), {})
    assert "  loosened to MAY-SKIP: t.py::a" in out and "  unchanged since the merge base" not in out


def test_the_diff_uses_the_validated_hashes_in_argv_and_only_reads(tmp_path):
    clone = _clone_with(tmp_path, ["t.py::a | r"])
    r = Runner((0, BASE), (0, "t.py::a | r\n"))
    CI.allowance_diff(tmp_path, SHA, clone, r, {}, base="main")                       # R25-5: without --base a scripted fake looks like a merge commit
    assert r.calls[0][-2:] == [SHA, "main"] and r.calls[1][-1] == f"{BASE}:tests/invariants/ci_expected_skips.txt"
    assert all(c[0] == "git" and not set(c) & {"checkout", "reset", "clean", "push", "fetch", "rm"} for c in r.calls)
