"""R25-6: the minimum cannot be lowered silently (effective minimum = max(commit, base); `--allow-lower-minimum "<reason>"`), added or loosened skips need
`--allow-new-skips "<reason>"`, and a fake summary line printed mid-run is overridden by pytest's real final one. Fake runners only."""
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


F = _load("r25_6_f", "tests/test_R25-5_ci_floor.py")
env, Runner, log, go, A, B = F.env, F.Runner, F.log, F.go, F.A, F.B
CI = F.CI


# ---------------------------------------------------------------------------------------------------------------- effective minimum
def test_a_commit_that_lowers_the_minimum_fails_even_when_it_collects_the_lower_number(env):
    r = Runner(passed=800, min_now="800", base_min="875")
    assert go(env, r) == 1
    text = log(env)
    assert "875" in text and "below the committed minimum 875" in text and "without --allow-lower-minimum" in text


def test_a_deleted_minimum_file_falls_back_to_the_bases_value(env):
    assert go(env, Runner(passed=800, min_now=None, base_min="875")) == 1
    assert "below the committed minimum 875" in log(env)


def test_the_effective_minimum_is_the_larger_of_commit_and_base(env):
    assert go(env, Runner(passed=900, min_now="900", base_min="875")) == 0
    assert go(env, Runner(passed=880, min_now="900", base_min="875")) == 1            # the commit's own higher value still applies


def test_a_lowering_with_the_flag_passes_when_the_effective_minimum_is_met_and_the_log_names_the_reason(env):
    r = Runner(passed=875, min_now="800", base_min="875")
    assert go(env, r, allow_lower_minimum="tests removed with TESTER's OK") == 0
    text = log(env)
    assert "875" in text and "800" in text and "tests removed with TESTER's OK" in text and "allowed" in text


def test_the_flag_does_not_excuse_collecting_fewer_than_the_base_minimum_unless_the_commit_value_applies(env):
    """With the flag the effective minimum is the commit's own value: 800 collected passes, 799 fails."""
    assert go(env, Runner(passed=800, min_now="800", base_min="875"), allow_lower_minimum="removed 75 obsolete tests") == 0
    assert go(env, Runner(passed=799, min_now="800", base_min="875"), allow_lower_minimum="removed 75 obsolete tests") == 1


@pytest.mark.parametrize("reason", ["", "   ", None])
def test_an_empty_reason_is_not_a_reason(env, reason):
    assert go(env, Runner(passed=875, min_now="800", base_min="875"), allow_lower_minimum=reason) == 1


def test_no_base_value_means_the_commits_value_alone(env):
    assert go(env, Runner(passed=875, min_now="875", base_min=None)) == 0


# ---------------------------------------------------------------------------------------------------------------- skips
def test_an_added_skip_fails_without_the_flag_and_passes_with_it(env):
    allow = [f"{A} | needs data", f"{B} | needs data"]
    base = [f"{A} | needs data"]
    assert go(env, Runner(passed=875, allow=allow, base_allow=base)) == 1
    assert f"added skip without --allow-new-skips: {B}" in log(env)
    for p in env["log_dir"].glob("*.txt"):
        p.unlink()
    assert go(env, Runner(passed=875, allow=allow, base_allow=base), allow_new_skips="needs the new dataset") == 0
    assert "needs the new dataset" in log(env)


def test_a_loosened_skip_fails_without_the_flag(env):
    now, base = [f"{A} | MAY-SKIP: no docker"], [f"{A} | needs data"]
    assert go(env, Runner(passed=875, allow=now, base_allow=base)) == 1
    assert f"loosened skip without --allow-new-skips: {A}" in log(env)


def test_removed_or_unchanged_skips_need_no_flag(env):
    assert go(env, Runner(passed=875, allow=[f"{A} | r"], base_allow=[f"{A} | r", f"{B} | r"])) == 0
    assert go(env, Runner(passed=875, allow=[f"{A} | r"], base_allow=[f"{A} | r"])) == 0


def test_an_empty_new_skip_reason_is_not_a_reason(env):
    assert go(env, Runner(passed=875, allow=[f"{A} | r"], base_allow=[]), allow_new_skips="  ") == 1


def test_the_flags_exist_on_the_command_line():
    src = (ROOT / "scripts" / "ci_equivalent.py").read_text(encoding="utf-8")
    assert '"--allow-lower-minimum"' in src and '"--allow-new-skips"' in src


# ---------------------------------------------------------------------------------------------------------------- the fake summary
def test_a_fake_summary_printed_mid_run_is_overridden_by_the_real_final_line(env):
    fake = ["=== 900 passed in 1s ===", "=== 5 passed, 3 skipped in 1s ==="]            # what a hostile test could print; pytest's own line comes last
    r = Runner(passed=875, out_lines=fake, min_now="875")
    assert go(env, r) == 0
    assert "875 passed" in log(env)


def test_a_fake_summary_cannot_hide_a_failed_floor(env):
    r = Runner(passed=800, out_lines=["=== 900 passed in 1s ==="], min_now="875")
    assert go(env, r) == 1


# ---------------------------------------------------------------------------------------------------------------- LEAD's LOW: fail closed
class NoBase(Runner):
    def __call__(self, cmd, *, cwd=None, env=None):
        if "merge-base" in [str(c) for c in cmd]:
            self.calls.append((list(map(str, cmd)), cwd, env))
            return 128, "fatal: no merge base\n"
        return super().__call__(cmd, cwd=cwd, env=env)


def test_an_unresolvable_base_fails_with_a_hint_to_pass_base(env):
    r = NoBase(passed=875)
    assert go(env, r) == 1
    text = log(env)
    assert "merge base unavailable" in text and "pass --base <ref>" in text


def test_the_commits_own_minimum_does_not_rescue_an_unresolvable_base(env):
    assert go(env, NoBase(passed=800, min_now="800")) == 1


def test_an_explicit_base_that_resolves_passes_again(env):
    assert go(env, Runner(passed=875), base="main") == 0


# ---------------------------------------------------------------------------------------------------------------- TESTER INFO: the file cannot be deleted
def test_the_lowering_flag_does_not_allow_deleting_the_minimum_file(env):
    r = Runner(passed=875, min_now=None, base_min="875")
    assert go(env, r, allow_lower_minimum="removing the file") == 1
    assert "do not delete the file" in log(env)


def test_a_smaller_number_with_the_flag_is_the_way_to_lower_it(env):
    assert go(env, Runner(passed=800, min_now="800", base_min="875"), allow_lower_minimum="75 obsolete tests removed") == 0


def test_no_file_anywhere_is_still_fine(env):
    assert go(env, Runner(passed=875, min_now=None, base_min=None)) == 0
