"""TESTER edge cases for R25-6 (ci_equivalent: effective minimum = max(commit, base), --allow-lower-minimum, --allow-new-skips). Fake runners only."""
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


T5 = _load("r25_6_tester_base", "tests/test_R25-5_tester.py")
CI, D, SHA, BASE, line = T5.CI, T5.D, T5.SHA, T5.BASE, T5.line


class Show:
    def __init__(self, base_min, base_list=None, resolves=True):
        self.base_min, self.base_list, self.resolves = base_min, base_list, resolves

    def __call__(self, cmd, *, cwd=None, env=None):
        if "show" in cmd:
            if cmd[-1].endswith("ci_min_collected.txt"):
                return (0, f"{self.base_min}\n") if self.base_min is not None else (128, "fatal")
            return (0, self.base_list) if self.base_list is not None else (128, "fatal")
        return 0, ""


def minimum(tmp_path, now, before, allow=None, junk_now=None):
    clone = tmp_path / "clone"
    inv = clone / "tests" / "invariants"
    inv.mkdir(parents=True, exist_ok=True)
    if junk_now is not None:
        (inv / "ci_min_collected.txt").write_text(junk_now, encoding="utf-8")
    elif now is not None:
        (inv / "ci_min_collected.txt").write_text(f"{now}\n", encoding="utf-8")
    return CI.minimum_lines(tmp_path, clone, BASE, Show(before), {}, allow)


@pytest.mark.parametrize("now,before,allow,effective,fails", [
    (875, 875, None, 875, False), (900, 875, None, 900, False), (100, 875, None, 875, True), (None, 875, None, 875, True),
    (100, 875, "removing the old exporter tests", 100, False), (None, 875, "reason", 875, True),
    (100, 875, "", 875, True), (100, 875, "   ", 875, True), (100, 875, "\t\n", 875, True),
    (None, None, None, None, False), (500, None, None, 500, False), (875, 875, "an unneeded reason", 875, False),
])
def test_effective_minimum_table(tmp_path, now, before, allow, effective, fails):
    eff, lines, why = minimum(tmp_path, now, before, allow)
    assert eff == effective and bool(why) is fails, (eff, lines, why)


def test_an_allowed_lowering_logs_old_new_and_reason(tmp_path):
    _, lines, why = minimum(tmp_path, 100, 875, "dropped the legacy exporter (owner OK)")
    text = "\n".join(lines)
    assert why == [] and "875" in text and "100" in text and "dropped the legacy exporter (owner OK)" in text


def test_an_unparsable_minimum_in_the_commit_counts_as_deleted_and_an_unparsable_base_value_is_ignored(tmp_path):
    eff, _, why = minimum(tmp_path / "a", None, 875, None, junk_now="not a number\n")
    assert eff == 875 and why
    clone = tmp_path / "b" / "clone"
    (clone / "tests" / "invariants").mkdir(parents=True)
    (clone / "tests" / "invariants" / "ci_min_collected.txt").write_text("300\n", encoding="utf-8")

    class Junk(Show):
        def __call__(self, cmd, *, cwd=None, env=None):
            return (0, "garbage\n") if "show" in cmd else (0, "")
    eff, _, why = CI.minimum_lines(tmp_path, clone, BASE, Junk(None), {}, None)
    assert eff == 300 and why == []


# ---------------------------------------------------------------------------------------------------------------- run level
def _run(tmp_path, *, clone_min=875, base_min=875, clone_list=None, base_list=None, resolves=True, collected="875 tests collected in 2s",
         passed="867 passed, 8 skipped", flags=None, name="r"):
    from tests_helpers_r25 import ci_env
    env = ci_env(tmp_path / name)
    env["tmp_parent"].mkdir(exist_ok=True)
    skip_lines = "\n".join(f"tests/invariants/t.py::s{i} SKIPPED (no data) [ 5%]" for i in range(8))
    listed = clone_list if clone_list is not None else "\n".join(f"tests/invariants/t.py::s{i} | no data" for i in range(8))
    base_text = base_list if base_list is not None else "\n".join(f"tests/invariants/t.py::s{i} | no data" for i in range(8))

    class R(D.FakeRunner):
        def __call__(self, cmd, *, cwd=None, env=None):
            c = " ".join(map(str, cmd))
            self.calls.append((list(map(str, cmd)), cwd, env))
            if "clone" in cmd:
                inv = Path(cmd[-1]) / "tests" / "invariants"
                inv.mkdir(parents=True)
                (inv / "ci_expected_skips.txt").write_text(listed + "\n", encoding="utf-8")
                if clone_min is not None:
                    (inv / "ci_min_collected.txt").write_text(f"{clone_min}\n", encoding="utf-8")
                return 0, ""
            if "^2" in c:
                return 1, "fatal"
            if "merge-base" in cmd:
                return (0, BASE + "\n") if resolves else (1, "fatal: no merge base")
            if "show" in cmd:
                if cmd[-1].endswith("ci_min_collected.txt"):
                    return (0, f"{base_min}\n") if base_min is not None else (128, "fatal")
                return 0, base_text + "\n"
            self.calls.pop()
            return super().__call__(cmd, cwd=cwd, env=env)
    r = R(pytest_out=skip_lines + "\n" + line(passed), collect_out=collected, sha=SHA)
    code = CI.run("HEAD", repo=env["repo"], python="python-3.12-for-test", runner=r, tmp_parent=env["tmp_parent"], log_dir=env["log_dir"], environ=env["environ"],
                  **(flags or {}))
    return code, (env["log_dir"] / f"{SHA}.txt").read_text(encoding="utf-8")


def test_a_deleted_or_lowered_minimum_fails_even_when_the_smaller_run_would_meet_the_commits_own_value(tmp_path):
    code, log = _run(tmp_path, clone_min=100, base_min=875, passed="92 passed, 8 skipped", collected="100 tests collected in 1s", name="a")
    assert code == 1 and "without --allow-lower-minimum" in log and "below the committed minimum 875" in log
    code, log = _run(tmp_path, clone_min=None, base_min=875, passed="92 passed, 8 skipped", collected="100 tests collected in 1s", name="b")
    assert code == 1 and "below the committed minimum 875" in log


def test_with_a_reason_the_lowering_passes_but_the_commits_own_value_still_binds(tmp_path):
    flags = {"allow_lower_minimum": "dropped the old exporter"}
    code, log = _run(tmp_path, clone_min=100, base_min=875, passed="92 passed, 8 skipped", collected="100 tests collected in 1s", flags=flags, name="a")
    assert code == 0 and "dropped the old exporter" in log
    code, log = _run(tmp_path, clone_min=100, base_min=875, passed="80 passed, 8 skipped", collected="88 tests collected in 1s", flags=flags, name="b")
    assert code == 1 and "below the committed minimum 100" in log


def test_a_deleted_minimum_file_always_fails_even_with_a_reason(tmp_path):
    """R25-6 delta: the INFO of the first round (an allowed deletion removed the floor) is closed: deleting the file is never allowed; the way to lower the
    minimum is to writing a smaller number, with --allow-lower-minimum."""
    code, log = _run(tmp_path, clone_min=None, base_min=875, passed="3 passed, 8 skipped", collected="11 tests collected in 1s",
                     flags={"allow_lower_minimum": "retiring the minimum for a rewrite"})
    assert code == 1 and "was deleted (base 875)" in log and "writing a smaller number" in log


NEW = "\n".join(f"tests/invariants/t.py::s{i} | no data" for i in range(8))


def test_an_added_skip_fails_without_the_flag_passes_with_a_reason_and_a_blank_reason_is_not_one(tmp_path):
    clone_list = NEW + "\ntests/invariants/t.py::s9 | MAY-SKIP: new"
    code, log = _run(tmp_path, clone_list=clone_list, name="a")
    assert code == 1 and "added skip without --allow-new-skips: tests/invariants/t.py::s9" in log
    code, log = _run(tmp_path, clone_list=clone_list, flags={"allow_new_skips": "   "}, name="b")
    assert code == 1
    code, log = _run(tmp_path, clone_list=clone_list, flags={"allow_new_skips": "new docker test"}, name="c")
    assert code == 0 and "allowed by --allow-new-skips; reason: new docker test" in log and "added since the merge base" in log


def test_a_loosened_skip_fails_without_the_flag_and_removed_or_unchanged_entries_need_nothing(tmp_path):
    loosened = NEW.replace("s0 | no data", "s0 | MAY-SKIP: now optional")
    code, log = _run(tmp_path, clone_list=loosened, name="a")
    assert code == 1 and "loosened skip without --allow-new-skips: tests/invariants/t.py::s0" in log
    assert _run(tmp_path, clone_list=NEW, name="b")[0] == 0


def test_the_two_flags_are_independent(tmp_path):
    clone_list = NEW + "\ntests/invariants/t.py::s9 | new"
    code, log = _run(tmp_path, clone_min=100, base_min=875, clone_list=clone_list, passed="92 passed, 8 skipped", collected="100 tests collected in 1s",
                     flags={"allow_new_skips": "a reason"}, name="a")
    assert code == 1 and "without --allow-lower-minimum" in log
    code, log = _run(tmp_path, clone_min=100, base_min=875, clone_list=clone_list, passed="92 passed, 8 skipped", collected="100 tests collected in 1s",
                     flags={"allow_lower_minimum": "a reason"}, name="b")
    assert code == 1 and "added skip without --allow-new-skips" in log


def test_the_flags_reach_run_from_the_command_line(monkeypatch):
    seen = {}
    monkeypatch.setattr(CI, "run", lambda commit, **kw: seen.update(kw) or 0)
    assert CI.main(["HEAD", "--allow-lower-minimum", "why one", "--allow-new-skips", "why two", "--base", "main"]) == 0
    assert seen["allow_lower_minimum"] == "why one" and seen["allow_new_skips"] == "why two" and seen["base"] == "main"
    seen.clear()
    CI.main(["HEAD"])
    assert seen["allow_lower_minimum"] is None and seen["allow_new_skips"] is None


def test_an_unresolvable_base_fails_the_run_instead_of_trusting_the_commit(tmp_path):
    """Today, with the base unresolved (no merge base, a shallow clone, a deleted branch), the minimum and the allowance list fall back to the commit's
    own values: a commit that lowered the minimum and added skips passes. The agreed delta makes that a failure."""
    code, log = _run(tmp_path, clone_min=100, base_min=875, clone_list=NEW + "\ntests/invariants/t.py::s9 | new", resolves=False,
                     passed="92 passed, 8 skipped", collected="100 tests collected in 1s", name="x")
    assert code == 1
