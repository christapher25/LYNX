"""R25-5: ci_equivalent round 4. A floor on what ran (passed > 0, the counts add up to the collected total, collected >= the committed minimum), `--base`
with the first parent for a merge commit, loosened MAY-SKIP lines, and the summary count read from the last pytest summary line. Fake runners only."""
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


T = _load("r25_5_t", "tests/test_R25-1_ci_equivalent.py")
CI = T.CI
env = T.env
A, B = "tests/invariants/a.py::t1", "tests/invariants/b.py::t2"
SHA = T.SHA
P1, P2, MB = "1" * 40, "2" * 40, "3" * 40
MIN_FILE = "tests/invariants/ci_min_collected.txt"


class Runner(T.FakeRunner):
    """A fake clone with the allowance file and an optional minimum file; the pytest output and the collect output are chosen by the test; merge
    commits and bases are scripted."""

    def __init__(self, passed=834, skipped=0, collected=None, final=None, allow=(), min_now="875", base_min=None, base_allow=None, merge=False,
                 base_known=None, tail="", out_lines=(), **kw):
        super().__init__(**kw)
        total = passed + skipped
        self.collected = total if collected is None else collected
        self.collect_out = f"{self.collected} tests collected in 2s"
        parts = [f"{passed} passed"] + ([f"{skipped} skipped"] if skipped else [])
        self.pytest_out = "\n".join([*out_lines, final or f"=== {', '.join(parts)} in 5s ===", *([tail] if tail else [])])
        self.allow, self.min_now, self.base_min, self.base_allow, self.merge = list(allow), min_now, base_min, base_allow, merge
        self.shown, self.mb_args = [], []

    def __call__(self, cmd, *, cwd=None, env=None):
        c = [str(x) for x in cmd]
        j = " ".join(c)
        if "clone" in c:
            t = Path(c[-1])
            (t / "tests" / "invariants").mkdir(parents=True, exist_ok=True)
            (t / T.SKIP_FILE).write_text("# x\n" + "\n".join(self.allow) + "\n", encoding="utf-8")
            if self.min_now is not None:
                (t / MIN_FILE).write_text(self.min_now + "\n", encoding="utf-8")
        if "rev-parse" in c and any(x.endswith("^2") for x in c):
            self.calls.append((c, cwd, env))
            return (0, P2 + "\n") if self.merge else (128, "fatal: bad revision\n")
        if "rev-parse" in c and any(x.endswith("^1") for x in c):
            self.calls.append((c, cwd, env))
            return 0, P1 + "\n"
        if "merge-base" in c:
            self.calls.append((c, cwd, env))
            self.mb_args.append(c[c.index("merge-base") + 1:])
            return 0, MB + "\n"
        if "show" in c:
            self.calls.append((c, cwd, env))
            self.shown.append(c[-1])
            ref, path = c[-1].split(":", 1)
            if path == T.SKIP_FILE:
                return (0, "# x\n" + "\n".join(self.base_allow) + "\n") if self.base_allow is not None else (128, "fatal\n")
            if path == MIN_FILE:
                return (0, self.base_min + "\n") if self.base_min is not None else (128, "fatal\n")
        return super().__call__(cmd, cwd=cwd, env=env)


def log(env):
    return next(env["log_dir"].glob("*.txt")).read_text(encoding="utf-8")


def go(env, runner, **kw):
    return T.go(env, runner, **kw)


# ---------------------------------------------------------------------------------------------------------------- the floor
def test_a_run_where_only_the_listed_skips_remain_with_nothing_passed_fails(env):
    allow = [f"{A} | needs data"]
    r = Runner(passed=0, skipped=1, collected=1, allow=allow, out_lines=[f"{A} SKIPPED (needs data) [100%]"], min_now="1")
    assert go(env, r) == 1 and "passed: 0" in log(env) or "no test passed" in log(env)


def test_counts_that_do_not_add_up_to_the_collected_total_fail(env):
    assert go(env, Runner(passed=800, collected=834, min_now="800")) == 1
    assert "do not add up" in log(env)


def test_the_counts_include_failed_errors_xfailed_and_xpassed(env):
    r = Runner(final="=== 3 failed, 800 passed, 20 skipped, 4 xfailed, 3 xpassed, 4 errors in 9s ===", collected=834, min_now="800", pytest_rc=1)
    go(env, r)
    assert "do not add up" not in log(env)                                       # 3 + 800 + 20 + 4 + 3 + 4 = 834


def test_collected_below_the_committed_minimum_fails(env):
    assert go(env, Runner(passed=834, min_now="875")) == 1
    assert "below the committed minimum" in log(env)


def test_collected_at_or_above_the_minimum_passes(env):
    assert go(env, Runner(passed=875, min_now="875")) == 0


def test_a_lowered_minimum_is_shown_next_to_the_bases_value(env):
    go(env, Runner(passed=875, min_now="800", base_min="875"))
    assert "minimum lowered from 875 to 800" in log(env)


def test_a_raised_or_equal_minimum_is_not_reported_as_lowered(env):
    go(env, Runner(passed=900, min_now="900", base_min="875"))
    assert "lowered" not in log(env) and "minimum collected: 900 (base 875)" in log(env)


def test_a_deleted_minimum_file_is_shown_as_lowered_to_none(env):
    go(env, Runner(passed=875, min_now=None, base_min="875"))
    assert "minimum lowered from 875 to none" in log(env)


# ---------------------------------------------------------------------------------------------------------------- --base and merges
def test_a_normal_commit_is_diffed_against_the_merge_base_with_main(env):
    r = Runner(passed=875, merge=False)
    go(env, r)
    assert r.mb_args and r.mb_args[0][-1] == "main" and r.shown and all(s.startswith(MB + ":") for s in r.shown)


def test_a_merge_commit_without_base_is_diffed_against_its_first_parent(env):
    r = Runner(passed=875, merge=True)
    go(env, r)
    assert not r.mb_args and r.shown and all(s.startswith(P1 + ":") for s in r.shown)
    assert "first parent" in log(env)


def test_an_explicit_base_is_used_even_for_a_merge_commit(env):
    r = Runner(passed=875, merge=True)
    go(env, r, base="release")
    assert r.mb_args and r.mb_args[0][-1] == "release" and all(s.startswith(MB + ":") for s in r.shown)


def test_the_command_line_has_a_base_option():
    import argparse
    src = (ROOT / "scripts" / "ci_equivalent.py").read_text(encoding="utf-8")
    assert '"--base"' in src


# ---------------------------------------------------------------------------------------------------------------- loosened lines
def test_a_line_changed_from_required_to_may_skip_is_reported_as_loosened(env):
    now = [f"{A} | MAY-SKIP: no docker", f"{B} | needs data"]
    base = [f"{A} | needs data", f"{B} | needs data"]
    go(env, Runner(passed=875, allow=now, base_allow=base))
    text = log(env)
    assert f"loosened to MAY-SKIP: {A}" in text and f"loosened to MAY-SKIP: {B}" not in text


def test_a_line_that_stays_may_skip_or_becomes_required_is_not_loosened(env):
    go(env, Runner(passed=875, allow=[f"{A} | MAY-SKIP: x"], base_allow=[f"{A} | MAY-SKIP: x"]))
    assert "loosened" not in log(env)


# ---------------------------------------------------------------------------------------------------------------- the summary line
def test_a_trailing_warning_line_after_the_summary_does_not_change_the_skip_count(env):
    allow = [f"{A} | needs data"]
    r = Runner(passed=874, skipped=1, allow=allow, out_lines=[f"{A} SKIPPED (needs data) [100%]"], min_now="875",
               tail="ResourceWarning: unclosed file <_io.FileIO name='x'>")
    assert go(env, r) == 0


def test_a_summary_like_text_earlier_in_the_output_is_not_the_summary(env):
    r = Runner(passed=875, out_lines=["=== 5 passed, 9 skipped in 1s ==="], min_now="875")                 # printed by some test, then the real final line
    assert go(env, r) == 0


def test_no_summary_line_at_all_fails(env):
    r = Runner(passed=875, final="collected 875 items")
    assert go(env, r) == 1


# ---------------------------------------------------------------------------------------------------------------- LEAD's LOW: --base cannot be an option
@pytest.mark.parametrize("bad", ["-x", "--output=/tmp/x", "-"])
def test_a_base_that_starts_with_a_dash_is_refused_with_exit_2_before_any_command(env, bad):
    r = Runner(passed=875)
    assert go(env, r, base=bad) == 2
    assert r.calls == []


def test_merge_base_gets_end_of_options_before_the_commit(env):
    r = Runner(passed=875)
    go(env, r, base="release")
    (mb,) = [c for c, _, _ in r.calls if "merge-base" in c]
    assert mb[mb.index("merge-base") + 1:] == ["--end-of-options", SHA, "release"]
