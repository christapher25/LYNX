"""TESTER edge cases for R25-5 (ci_equivalent: floor on what ran, --base, minimum collected, loosened skips). Fake runners only."""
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


T3 = _load("r25_5_tester_base", "tests/test_R25-3_tester.py")
CI, D = T3.CI, T3.T1.D
SHA, BASE = "a" * 40, "b" * 40


def line(counts, secs="12.3s", paren=""):
    return f"=== {counts} in {secs}{paren} ==="


# ---------------------------------------------------------------------------------------------------------------- floor_check
@pytest.mark.parametrize("summary,collected,minimum,ok", [
    (line("867 passed, 8 skipped"), "875 tests collected in 2s", 875, True),
    (line("864 passed, 8 skipped, 2 xfailed, 1 xpassed"), "875 tests collected in 2s", None, True),
    (line("870 passed, 5 failed"), "875 tests collected in 2s", None, True),                    # failures count as ran (the exit code fails the run)
    (line("867 passed, 8 skipped", "3723.45s", " (1:02:03)"), "875 tests collected in 2s", 875, True),
    (line("867 passed, 8 skipped, 40 warnings"), "875 tests collected in 2s", 875, True),        # warnings are not tests
    (line("870 passed, 5 deselected"), "870/875 tests collected (5 deselected) in 2s", 870, True),
    (line("8 skipped"), "8 tests collected in 1s", None, False),                                 # nothing passed
    (line("866 passed, 8 skipped"), "875 tests collected in 2s", None, False),                   # counts do not add up
    (line("867 passed, 8 skipped"), "874 tests collected in 2s", None, False),
    (line("867 passed, 8 skipped"), "875 tests collected in 2s", 876, False),                    # below the minimum
    (line("867 passed, 8 skipped"), "", None, False),                                            # collected unreadable
    ("no summary here", "875 tests collected in 2s", None, False),
    ("", "875 tests collected in 2s", None, False),
])
def test_floor_check_table(summary, collected, minimum, ok):
    assert (CI.floor_check(summary, collected, minimum) == []) is ok, (summary, CI.floor_check(summary, collected, minimum))


def test_floor_check_takes_the_last_summary_line_and_ignores_trailing_stderr_and_earlier_lookalikes():
    out = line("999 passed") + "\n...\n" + line("867 passed, 8 skipped") + "\nException ignored in: <x>\n"
    assert CI.summary_line(out) == line("867 passed, 8 skipped")
    assert CI.floor_check(out, "875 tests collected in 2s", 875) == []
    assert CI.skipped_nodes(out)[1] == 8


def test_INFO_a_summary_line_is_recognised_by_its_equals_signs_and_timing_only():
    """INFO. Anything shaped like `=== ... in 1.0s ===` counts, so a test that writes such a line to the real stderr after the real summary (an
    atexit hook, a plugin) would be read as the summary. The runner is a guard against accidents, not against a hostile test suite."""
    out = line("867 passed, 8 skipped") + "\n" + line("1 passed")
    assert CI.summary_counts(CI.summary_line(out)) == {"passed": 1}


# ---------------------------------------------------------------------------------------------------------------- run-level: the minimum file
class MinRunner(D.FakeRunner if hasattr(D, "FakeRunner") else object):
    pass


def _run(tmp_path, *, clone_min, base_min, passed="867 passed, 8 skipped", collected="875 tests collected in 2s", name="r"):
    from tests_helpers_r25 import ci_env
    env = ci_env(tmp_path / name)
    env["tmp_parent"].mkdir(exist_ok=True)
    skip_lines = "\n".join(f"tests/invariants/t.py::s{i} SKIPPED (no data) [ 5%]" for i in range(8))
    listed = "\n".join(f"tests/invariants/t.py::s{i} | no data" for i in range(8))

    class R(D.FakeRunner):
        def __call__(self, cmd, *, cwd=None, env=None):
            c = " ".join(map(str, cmd))
            if "clone" in cmd:
                inv = Path(cmd[-1]) / "tests" / "invariants"
                inv.mkdir(parents=True)
                (inv / "ci_expected_skips.txt").write_text(listed + "\n", encoding="utf-8")
                if clone_min is not None:
                    (inv / "ci_min_collected.txt").write_text(f"{clone_min}\n", encoding="utf-8")
                self.calls.append((list(map(str, cmd)), cwd, env))
                return 0, ""
            if "^2" in c:
                self.calls.append((list(map(str, cmd)), cwd, env))
                return 1, "fatal: bad revision"
            if "merge-base" in cmd:
                self.calls.append((list(map(str, cmd)), cwd, env))
                return 0, BASE + "\n"
            if "show" in cmd:
                self.calls.append((list(map(str, cmd)), cwd, env))
                if cmd[-1].endswith("ci_min_collected.txt"):
                    return (0, f"{base_min}\n") if base_min is not None else (128, "fatal")
                return 0, listed + "\n"
            return super().__call__(cmd, cwd=cwd, env=env)
    r = R(pytest_out=skip_lines + "\n" + line(passed), collect_out=collected, sha=SHA)
    code = CI.run("HEAD", repo=env["repo"], python="python-3.12-for-test", runner=r, tmp_parent=env["tmp_parent"], log_dir=env["log_dir"], environ=env["environ"])
    return code, (env["log_dir"] / f"{SHA}.txt").read_text(encoding="utf-8")


def test_a_run_at_or_above_the_committed_minimum_passes_and_the_log_shows_it(tmp_path):
    code, log = _run(tmp_path, clone_min=875, base_min=875)
    assert code == 0 and "minimum collected: 875 (base 875)" in log and "floor check: ok" in log


def test_a_run_below_the_committed_minimum_fails(tmp_path):
    code, log = _run(tmp_path, clone_min=900, base_min=900)
    assert code == 1 and "collected 875 is below the committed minimum 900" in log


def test_a_lowered_minimum_is_logged_but_does_not_fail_the_run_KNOWN_GAP(tmp_path):
    """LOW. The minimum is read from the commit under test. Lowering it (here 875 to 100) is logged as 'minimum lowered from 875 to 100' next to
    the base's value, but the run passes: a commit that removes tests and lowers the floor together passes its own check. The effective minimum
    could be max(commit's, base's) with a deliberate `--allow-lower-minimum`."""
    code, log = _run(tmp_path, clone_min=100, base_min=875, name="a")
    assert code == 0 and "minimum lowered from 875 to 100" in log


def test_a_deleted_minimum_file_switches_the_floor_off_and_is_only_logged_KNOWN_GAP(tmp_path):
    """LOW. With no ci_min_collected.txt in the commit the floor on the collected count is skipped (the passed and adds-up checks still run). The log
    says 'minimum lowered from 875 to none'; the run passes."""
    code, log = _run(tmp_path, clone_min=None, base_min=875, name="b", passed="3 passed, 8 skipped", collected="11 tests collected in 1s")
    assert code == 0 and "minimum lowered from 875 to none" in log and "minimum collected: none (base 875)" in log


# ---------------------------------------------------------------------------------------------------------------- the base
class GitRunner:
    def __init__(self, second_parent=None, first_parent=BASE, merge_base=BASE):
        self.calls, self.second, self.first, self.mb = [], second_parent, first_parent, merge_base

    def __call__(self, cmd, *, cwd=None, env=None):
        self.calls.append(list(map(str, cmd)))
        c = " ".join(map(str, cmd))
        if c.endswith("^2"):
            return (0, self.second + "\n") if self.second else (1, "fatal")
        if c.endswith("^1"):
            return 0, self.first + "\n"
        if "merge-base" in cmd:
            return 0, self.mb + "\n"
        return 0, ""


def test_a_merge_commit_is_compared_with_its_first_parent_and_a_plain_commit_with_the_merge_base():
    first = "c" * 40
    base, note = CI.resolve_base("repo", SHA, None, GitRunner(second_parent="d" * 40, first_parent=first), {})
    assert base == first and note.startswith("first parent")
    r = GitRunner(second_parent=None)
    base, note = CI.resolve_base("repo", SHA, None, r, {})
    assert base == BASE and "merge base with main" in note and any("merge-base" in c for c in r.calls)
    assert CI.resolve_base("repo", SHA, None, GitRunner(second_parent=SHA), {})[1].startswith("merge base")       # ^2 equal to the commit: not a merge


def test_an_explicit_base_is_used_even_for_a_merge_commit_and_empty_means_main():
    r = GitRunner(second_parent="d" * 40)
    base, note = CI.resolve_base("repo", SHA, "release", r, {})
    assert base == BASE and "merge base with release" in note and not any(c[-1].endswith("^2") for c in r.calls)
    assert "merge base with main" in CI.resolve_base("repo", SHA, "", GitRunner(), {})[1]


@pytest.mark.parametrize("bad", ["-x", "--all", "--upload-pack=evil", "-"])
def test_an_option_like_base_is_refused_with_exit_2_before_any_git_call(tmp_path, bad):
    from tests_helpers_r25 import ci_env
    env = ci_env(tmp_path)
    r = D.FakeRunner()
    code = CI.run("HEAD", repo=env["repo"], python="p", runner=r, tmp_parent=tmp_path, log_dir=env["log_dir"], environ=env["environ"], base=bad)
    assert code == 2 and r.calls == []


def test_INFO_a_fast_forward_merge_in_a_scratch_clone_is_still_blind():
    """INFO. First-parent detection needs a merge commit. A fast-forward merge has none, so with `main` already at the merged tip the merge base is
    the commit itself and the list reads 'unchanged' whatever it added: use --base <pre-merge main> for those."""
    base, note = CI.resolve_base("repo", SHA, None, GitRunner(second_parent=None, merge_base=SHA), {})
    assert base == SHA


# ---------------------------------------------------------------------------------------------------------------- loosening
def _diff(tmp_path, now_lines, before_text):
    clone = tmp_path / "clone"
    f = clone / "tests" / "invariants"
    f.mkdir(parents=True)
    (f / "ci_expected_skips.txt").write_text("\n".join(now_lines) + "\n", encoding="utf-8")

    class R:
        def __call__(self, cmd, *, cwd=None, env=None):
            return (0, before_text) if "show" in cmd else (0, "")
    return CI.allowance_diff(tmp_path, SHA, clone, R(), {}, base_sha=BASE, note="first parent (merge commit)")


def test_loosening_is_reported_tightening_is_not_and_an_added_may_skip_is_an_addition(tmp_path):
    out = _diff(tmp_path, ["t::a | MAY-SKIP: now", "t::b | required", "t::c | MAY-SKIP: new"], "t::a | required\nt::b | MAY-SKIP: was\n")
    assert "  loosened to MAY-SKIP: t::a" in out and not any("loosened to MAY-SKIP: t::b" in l for l in out)
    assert "  added since the first parent: t::c" in out and not any("unchanged" in l for l in out)
    assert any("first parent" in l and "merge commit" in l for l in out)
