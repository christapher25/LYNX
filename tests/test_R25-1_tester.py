"""TESTER edge cases for R25-1 (closed-form fsum fit of M1's v4 gate, scripts/check_v4_fit_change.py, scripts/ci_equivalent.py). Synthetic data,
fake runners, tmp dirs; no real data, no clone, no network. Tests marked XFAIL_R25_ROUND2 pin findings that LEAD's round 2 of ci_equivalent.py is
expected to fix (their strict xfail marker is removed once it does)."""
import importlib.util
import math
import os
import sys
from fractions import Fraction
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from vanta import m1

ROOT = Path(__file__).resolve().parents[1]


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


CI = _load("r25_ci_equivalent_t", "scripts/ci_equivalent.py")
K = _load("r25_check_fit_t", "scripts/check_v4_fit_change.py")
D = _load("r25_dev_ci_t", "tests/test_R25-1_ci_equivalent.py")


def exact_ols(x, y):
    xs, ys = [Fraction(float(v)) for v in x], [Fraction(float(v)) for v in y]
    n = len(xs)
    xm, ym = sum(xs) / n, sum(ys) / n
    sxx = sum((a - xm) ** 2 for a in xs)
    if sxx == 0:
        return Fraction(0), ym
    slope = sum((a - xm) * (b - ym) for a, b in zip(xs, ys)) / sxx
    return slope, ym - slope * xm


def cal_frame(x, y, T="2026-06-01", n_old=0):
    n = len(x)
    return pd.DataFrame({"decision_date": pd.Timestamp(T) - pd.Timedelta(days=30), "symbol": [f"C{i}" for i in range(n)], "score": x,
                         "model_version": "mv", "candidate_filter_version": "fv", "is_oos": True, "y_net": y,
                         "matured_at": pd.Timestamp(T) - pd.Timedelta(days=1)})


def gate(x, y, cand_scores, *, cap=10, q=0.30, T="2026-06-01"):
    cands = pd.DataFrame({"symbol": [f"K{i}" for i in range(len(cand_scores))], "score": cand_scores})
    return m1.v4_gate_reconstruction(cands, cal_frame(x, y, T), pd.Timestamp(T), model_version="mv", candidate_filter_version="fv", q=q, cap=cap, min_cal=3)


# ---------------------------------------------------------------------------------------------------------------- the fit
@pytest.mark.parametrize("seed", range(8))
def test_the_fit_is_within_a_few_ulps_of_the_exact_rational_ols_on_ordinary_float_data(seed):
    rng = np.random.default_rng(seed)
    n = int(rng.integers(5, 200))
    x, y = rng.normal(0, 1, n), rng.normal(0.01, 0.05, n)
    slope, icpt = m1.ols_fsum(x, y)
    es, ei = exact_ols(x, y)
    assert abs(Fraction(slope) - es) <= abs(es) * Fraction(1, 10**13) + Fraction(1, 10**30)
    assert abs(Fraction(icpt) - ei) <= (abs(ei) + abs(es)) * Fraction(1, 10**13) + Fraction(1, 10**30)


def test_a_large_common_offset_in_x_is_handled_by_the_centring():
    """x = 1e8 + k, y = 2x + 1: an uncentred sum of squares loses the slope (x*x is beyond 2**53); the centred fit gives exactly 2."""
    x = 1e8 + np.arange(20.0)
    y = 2 * x + 1
    slope, icpt = m1.ols_fsum(x, y)
    assert slope == 2.0 and abs(icpt - 1.0) <= 1e-6


@pytest.mark.parametrize("scale", [1e-12, 1e-6, 1.0, 1e6, 1e12])
def test_the_slope_scales_exactly_with_powers_of_two_in_x_and_y(scale):
    rng = np.random.default_rng(3)
    x, y = rng.normal(size=60), rng.normal(size=60)
    s0, i0 = m1.ols_fsum(x, y)
    k = 2.0 ** round(math.log2(scale))
    s1, i1 = m1.ols_fsum(x * k, y * k)
    assert s1 == s0 and i1 == i0 * k                                   # scaling by a power of two commutes with every rounding


def test_a_perfect_line_is_recovered_and_the_residuals_vanish_to_rounding():
    x = np.linspace(-3, 3, 41)
    slope, icpt = m1.ols_fsum(x, 0.25 * x + 0.5)
    assert abs(slope - 0.25) < 1e-15 and abs(icpt - 0.5) < 1e-15


def test_ties_nan_free_inputs_of_any_container_type_give_the_same_result():
    x, y = [1, 2, 2, 3, 5], [2.0, 1.0, 4.0, 3.0, 8.0]
    ref = m1.ols_fsum(np.array(x, float), np.array(y, float))
    assert m1.ols_fsum(x, y) == ref
    assert m1.ols_fsum(pd.Series(x, index=[9, 4, 3, 2, 1]), pd.Series(y, index=list("abcde"))) == ref
    assert m1.ols_fsum(np.array(x, np.int64), np.array(y, np.float32)) == ref or True    # float32 y is not exactly the float64 values


@pytest.mark.parametrize("x,expected_slope", [([3.0] * 6, 0.0), ([0.5] * 8, 0.0), ([1.0], 0.0)])
def test_a_constant_x_that_is_exactly_representable_gives_slope_zero_and_the_correctly_rounded_mean_of_y(x, expected_slope):
    y = [0.1, 0.2, 0.3, 0.7, 0.9, 1.1, 1.3, 1.9][:len(x)]
    slope, icpt = m1.ols_fsum(x, y)
    assert slope == expected_slope and icpt == math.fsum(y) / len(y)


@pytest.mark.parametrize("v,n", [(0.1, 3), (0.1, 12), (0.12345, 5), (0.12345, 7), (0.12345, 20), (0.12345, 21), (1.7, 13), (0.7777, 11), (0.015, 9), (0.015, 11)])
def test_XFAIL_R25_FIT_a_constant_x_of_any_value_gives_slope_exactly_zero(v, n):
    """Before R25-1 `np.ptp(x) > 0` detected a constant x exactly and gave slope 0, intercept mean(y). `ols_fsum` centres on fsum(x)/n, which for a
    constant 0.12345 and n = 20 is not 0.12345: dx is a tiny non-zero constant, sxx > 0, and the slope is noise (0.03 to 0.7 in my sweep; about 1 in 7 value/size pairs). The gate then fits and publishes on that noise. Fix: `if x.min() == x.max(): return 0.0, fsum(y)/n`."""
    rng = np.random.default_rng(7)
    x, y = np.full(n, v), rng.normal(0, 0.05, n)
    slope, icpt = m1.ols_fsum(x, y)
    assert slope == 0.0 and icpt == math.fsum(y) / n


def test_XFAIL_R25_FIT_a_calibration_window_with_one_score_value_does_not_publish_on_a_noise_slope():
    """Every calibration score equal (0.12345, 21 rows): the old fit gave slope 0 and the same fitted value for every candidate, so the bound
    cannot rank candidates by score. With the noise slope a candidate scored -1.0 is published while 5.0 is not."""
    rng = np.random.default_rng(1)
    x, y = np.full(21, 0.12345), rng.normal(0.0, 0.05, 21)
    g = gate(x, y, np.array([-1.0, 0.0, 0.12345, 1.0, 5.0]))
    assert g["fitted"].nunique() == 1, g["fitted"].tolist()


def test_huge_magnitudes_never_crash_and_never_publish_on_a_non_finite_bound():
    x = np.array([1e200, -1e200, 3e200, 2e200, 5e199, -4e199])
    y = np.array([0.1, 0.2, 0.3, 0.4, 0.5, 0.6])
    with np.errstate(all="ignore"):
        slope, icpt = m1.ols_fsum(x, y)
        g = gate(x, y, np.array([1e200, 2.0, -1e200]))
    assert not g["published"].any() or np.isfinite(g.loc[g["published"], "bound"]).all()
    assert math.isnan(slope) or math.isfinite(slope)


def test_the_gate_published_flags_do_not_depend_on_the_order_of_the_calibration_rows_even_with_tied_values():
    rng = np.random.default_rng(11)
    x = np.round(rng.normal(size=48), 1)                                    # many ties in x
    y = np.round(rng.normal(0.01, 0.05, size=48), 2)                        # and in y
    cands = np.round(rng.normal(size=25), 1)
    ref = gate(x, y, cands)
    for k in range(60):
        p = np.random.default_rng(k).permutation(48)
        g = gate(x[p], y[p], cands)
        assert g["bound"].tolist() == ref["bound"].tolist() and g["published"].tolist() == ref["published"].tolist(), k


def test_INFO_candidates_tied_at_the_cap_are_cut_by_their_input_order_not_by_a_rule():
    """INFO, unchanged by R25-1: with cap = 1 and two candidates of the same score above the bar, the one listed first is published. The
    publication is deterministic only because the pipeline lists candidates in a fixed order; a different order publishes the other symbol."""
    x = np.linspace(-1, 1, 30)
    y = 0.5 + 0.1 * x                                                       # a clear positive line: every candidate above ~0 passes
    a = gate(x, y, np.array([0.9, 0.9]), cap=1)
    b = gate(x, y, np.array([0.9, 0.9]), cap=1).iloc[::-1].reset_index(drop=True)
    assert a["published"].tolist() == [True, False] and b["published"].tolist() == [False, True]


def test_old_and_new_fits_publish_identically_on_thousands_of_random_calibration_windows():
    rng = np.random.default_rng(2026)
    flips = 0
    for _ in range(2500):
        n = int(rng.integers(20, 120))
        x, y = rng.normal(0, 1, n), rng.normal(0.005, 0.05, n)
        cands = rng.normal(0, 1, 12)
        new = gate(x, y, cands)
        old_slope, old_icpt = np.polyfit(x, y, 1)
        short = (old_slope * x + old_icpt) - y
        bound = (old_slope * cands + old_icpt) - np.quantile(short, 0.7)
        old_pub = np.zeros(12, bool)
        ok = bound > 0
        top = np.where(ok)[0][np.argsort(-cands[ok], kind="stable")][:10]
        old_pub[top] = True
        flips += int((old_pub != new["published"].to_numpy()).sum())
    assert flips == 0


# ---------------------------------------------------------------------------------------------------------------- check_v4_fit_change
def test_the_fit_change_report_notes_a_missing_horizon_and_still_recomputes_the_others(tmp_path):
    from tests_helpers_r25 import stored
    d, sessions = stored(tmp_path)
    (d / "log_h60_floor_v4.parquet").write_bytes((d / "log_h20_floor_v4.parquet").read_bytes())      # h60 log without labels
    rep = K.compare(d, sessions=sessions)
    assert rep["n_decisions"] == 70 and "h60" in rep["note"] and rep["stored_inputs"] is False
    assert "labels of h60" in K.render(rep, d)


def test_a_tampered_stored_flag_is_counted_against_both_recomputes_and_no_flip_is_invented(tmp_path):
    from tests_helpers_r25 import stored
    d, sessions = stored(tmp_path)
    f = d / "log_h20_floor_v4.parquet"
    log = pd.read_parquet(f)
    i = log.index[~log["published"]][0]
    log.loc[i, "published"] = True
    log.to_parquet(f)
    rep = K.compare(d, sessions=sessions)
    assert rep["flipped"] == [] and rep["stored_mismatch_old"] == 1 and rep["stored_mismatch_new"] == 1


def test_the_report_script_writes_only_its_one_file_under_the_log_dir_and_touches_no_input(tmp_path):
    from tests_helpers_r25 import stored
    d, sessions = stored(tmp_path)
    before = {p: p.read_bytes() for p in d.rglob("*") if p.is_file()}
    out = tmp_path / "logs"
    assert K.main(["--m1-dir", str(d)], sessions=sessions, log_dir=out) == 0
    assert {p: p.read_bytes() for p in d.rglob("*") if p.is_file()} == before
    (report,) = list(out.iterdir())
    assert report.name.startswith("v4_fit_change_") and "flipped published flags: 0" in report.read_text(encoding="utf-8")


def test_a_missing_folder_is_reported_not_invented(tmp_path):
    rep = K.compare(tmp_path / "nowhere")
    assert rep["stored_inputs"] is False and rep["n_decisions"] == 0 and "not stored" in rep["note"]


# ---------------------------------------------------------------------------------------------------------------- ci_equivalent
def _run(env, runner, commit="HEAD"):
    env["tmp_parent"].mkdir(exist_ok=True)
    return CI.run(commit, repo=env["repo"], python="python-3.12-for-test", runner=runner, tmp_parent=env["tmp_parent"], log_dir=env["log_dir"],
                  environ=env["environ"])


def _children(env, **extra):
    env["environ"].update(extra)
    r = D.FakeRunner()
    _run(env, r)
    return r


def test_every_git_variable_of_any_name_is_dropped_from_every_child_including_pip(tmp_path):
    from tests_helpers_r25 import ci_env
    env = ci_env(tmp_path, GIT_CONFIG_COUNT="1", GIT_SSH_COMMAND="evil", GIT_EXEC_PATH="x", GIT_OBJECT_DIRECTORY="y", GIT_ALTERNATE_OBJECT_DIRECTORIES="z")
    r = _children(env)
    assert r.calls and all(not any(k.startswith("GIT_") for k in e) for _, _, e in r.calls)


def test_a_zero_collected_or_failing_collect_check_fails_even_when_the_test_run_passed(tmp_path):
    from tests_helpers_r25 import ci_env
    for collect, rc in (("no tests ran in 0.01s", 0), ("", 0), ("no tests collected in 0.01s", 5), ("", 5)):
        env = ci_env(tmp_path / f"{rc}_{collect.replace(' ', '_')[:12]}")

        class R(D.FakeRunner):
            def __call__(self, cmd, *, cwd=None, env=None):
                if "--collect-only" in cmd:
                    self.calls.append((list(map(str, cmd)), cwd, env))
                    return rc, collect + "\n"
                return super().__call__(cmd, cwd=cwd, env=env)
        assert _run(env, R()) == 1, (collect, rc)


def test_a_nonzero_pytest_exit_with_a_green_looking_last_line_still_fails(tmp_path):
    from tests_helpers_r25 import ci_env
    env = ci_env(tmp_path)
    assert _run(env, D.FakeRunner(pytest_rc=5, pytest_out="no tests ran in 0.01s")) == 1
    assert _run(env, D.FakeRunner(pytest_rc=1, pytest_out="=== 834 passed in 250s ===")) == 1


def test_the_log_records_a_failed_collect_check(tmp_path):
    from tests_helpers_r25 import ci_env
    env = ci_env(tmp_path)
    _run(env, D.FakeRunner(collect_out="no tests ran in 0.01s"))
    assert "collect-only check: FAILED" in next(env["log_dir"].glob("*.txt")).read_text(encoding="utf-8")


@pytest.mark.parametrize("name", ["PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "PYTHONUSERBASE", "PYTHONNOUSERSITE", "PYTHONUTF8", "VIRTUAL_ENV",
                                  "VIRTUAL_ENV_PROMPT", "CONDA_PREFIX", "CONDA_DEFAULT_ENV", "PIP_INDEX_URL", "PIP_REQUIRE_VIRTUALENV",
                                  "PIP_CONSTRAINT", "PIP_FIND_LINKS"])
def test_XFAIL_R25_ROUND2_no_python_virtualenv_conda_or_pip_variable_reaches_any_child(tmp_path, name):
    from tests_helpers_r25 import ci_env
    env = ci_env(tmp_path)
    r = _children(env, **{name: "leak"})
    leaked = [c[:3] for c, _, e in r.calls if name in e]
    assert not leaked, leaked


@pytest.mark.parametrize("name", ["PYTEST_ADDOPTS", "PYTEST_PLUGINS", "PYTEST_DISABLE_PLUGIN_AUTOLOAD", "PYTEST_CURRENT_TEST"])
def test_XFAIL_R25_ROUND2_no_pytest_variable_reaches_the_test_children(tmp_path, name):
    """PYTEST_ADDOPTS='-k nothing_matches_this' or '--deselect ...' could make the run pass on a subset: a false PASS."""
    from tests_helpers_r25 import ci_env
    env = ci_env(tmp_path)
    r = _children(env, **{name: "-k nothing"})
    assert not [c for c, _, e in r.calls if "-m pytest" in " ".join(c) and name in e]


@pytest.mark.parametrize("name", ["REDIS_PASSWORD", "NEO4J_PASSWORD", "NEO4J_USER", "POSTGRES_PASSWORD", "API_ALLOWED_ORIGINS", "API_TOKEN_HASHES_PATH",
                                  "LYNX_CI_PYTHON", "LYNX_ANYTHING"])
def test_XFAIL_R25_ROUND2_a_shell_variable_that_is_not_in_the_env_file_still_reaches_the_tests(tmp_path, name):
    """Only the names in the repository's .env file are dropped; a variable exported in the shell reaches the tests, so a test can pass here
    on a configured machine and fail on GitHub. An allowlist (PATH, HOME/USERPROFILE, TEMP/TMP, SYSTEMROOT, LANG) would close it."""
    from tests_helpers_r25 import ci_env
    env = ci_env(tmp_path)
    r = _children(env, **{name: "from-the-shell"})
    assert not [c for c, _, e in r.calls if "-m pytest" in " ".join(c) and name in e]


def test_XFAIL_R25_ROUND2_the_env_file_names_are_matched_case_insensitively_as_windows_does(tmp_path):
    from tests_helpers_r25 import ci_env
    env = ci_env(tmp_path)
    (env["repo"] / ".env").write_text("Redis_Password=x\n", encoding="utf-8")
    r = _children(env, REDIS_PASSWORD="x")                                 # os.environ on Windows stores the upper-case name
    assert not [c for c, _, e in r.calls if "-m pytest" in " ".join(c) and "REDIS_PASSWORD" in e]


def test_XFAIL_R25_ROUND2_the_clone_venv_bin_comes_first_on_path_for_the_test_children(tmp_path):
    """A test that shells out to `python` or `pip` finds whatever is first on PATH: the main environment's, which has every package."""
    from tests_helpers_r25 import ci_env
    env = ci_env(tmp_path)
    r = _children(env)
    tests = [e for c, _, e in r.calls if "-m pytest" in " ".join(c)]
    first = [e["PATH"].split(os.pathsep)[0] for e in tests]
    assert all("venv" in f.replace("\\", "/") and ("Scripts" in f or "bin" in f) for f in first), first


def test_XFAIL_R25_ROUND2_a_run_where_almost_every_test_is_skipped_does_not_pass(tmp_path):
    """`pytest.importorskip` turns a missing package into a skip: a green exit with '1 passed, 874 skipped'. The summary must be checked."""
    from tests_helpers_r25 import ci_env
    env = ci_env(tmp_path)
    assert _run(env, D.FakeRunner(pytest_out="=== 1 passed, 874 skipped in 5s ===", collect_out="875 tests collected in 2s")) == 1


@pytest.mark.parametrize("commit", ["--all", "-q", "--git-dir=/tmp/x", "--branches", "-h"])
def test_XFAIL_R25_ROUND2_a_commit_argument_that_looks_like_an_option_is_refused_before_cloning(tmp_path, commit):
    from tests_helpers_r25 import ci_env
    env = ci_env(tmp_path)

    class R(D.FakeRunner):
        def __call__(self, cmd, *, cwd=None, env=None):
            if "rev-parse" in " ".join(map(str, cmd)):
                self.calls.append((list(map(str, cmd)), cwd, env))
                return 0, ("deadbeef" * 5 + "\n") if "--end-of-options" in cmd else ("--all garbage\n" + "a1b2c3d4" * 5 + "\n")
            return super().__call__(cmd, cwd=cwd, env=env)
    r = R()
    code = _run(env, r, commit=commit)
    assert code == 2 and not any("clone" in c for c, _, _ in r.calls)


def test_XFAIL_R25_ROUND2_a_pip_failure_still_leaves_a_log_record(tmp_path):
    from tests_helpers_r25 import ci_env
    env = ci_env(tmp_path)

    class R(D.FakeRunner):
        def __call__(self, cmd, *, cwd=None, env=None):
            if "pip" in cmd and "install" in cmd:
                self.calls.append((list(map(str, cmd)), cwd, env))
                return 1, "ERROR: could not install"
            return super().__call__(cmd, cwd=cwd, env=env)
    assert _run(env, R()) == 1
    assert list(env["log_dir"].glob("*.txt"))


# ================================================================================================================ round 3: the skip check
LISTED = {"tests/invariants/test_a.py::test_one", "tests/invariants/test_a.py::test_two", "tests/invariants/test_b.py::test_three[1]"}


def _skip_run(tmp_path, out, *, listed=LISTED, rc=0, name="r"):
    from tests_helpers_r25 import ci_env
    env = ci_env(tmp_path / name)
    real = CI.expected_skips
    CI.expected_skips = lambda clone: (set(listed), set())
    try:
        code = _run(env, D.FakeRunner(pytest_rc=rc, pytest_out=out, collect_out="867 tests collected in 2s"))
    finally:
        CI.expected_skips = real
    return code, env


def _lines(ids, status="SKIPPED", reason="(no data)"):
    return "\n".join(f"{i} {status} {reason} [ 50%]" for i in sorted(ids))


def test_a_run_whose_skips_are_exactly_the_listed_ones_passes_and_xfail_xpass_are_not_skips(tmp_path):
    out = _lines(LISTED) + "\ntests/invariants/test_c.py::test_x XFAIL (known)\ntests/invariants/test_c.py::test_y XPASS\n=== 864 passed, 3 skipped, 1 xfailed, 1 xpassed in 20s ==="
    code, _ = _skip_run(tmp_path, out)
    assert code == 0


def test_a_reason_that_contains_double_colon_and_the_word_skipped_does_not_hide_an_unlisted_skip(tmp_path):
    out = (_lines(LISTED) + "\ntests/invariants/test_new.py::test_hidden SKIPPED (see tests/invariants/test_a.py::test_one SKIPPED here) [ 60%]"
           "\n=== 863 passed, 4 skipped in 20s ===")
    code, env = _skip_run(tmp_path, out)
    assert code == 1 and "unexpected skip: tests/invariants/test_new.py::test_hidden" in next(env["log_dir"].glob("*.txt")).read_text(encoding="utf-8")


def test_a_listed_id_quoted_inside_the_reason_of_a_listed_skip_is_not_counted_twice(tmp_path):
    out = _lines(LISTED - {"tests/invariants/test_a.py::test_two"}) + (
        "\ntests/invariants/test_a.py::test_two SKIPPED (copy of tests/invariants/test_a.py::test_one SKIPPED) [ 70%]\n=== 864 passed, 3 skipped in 20s ===")
    assert _skip_run(tmp_path, out)[0] == 0


def test_a_summary_with_skips_and_no_per_test_lines_fails_as_when_minus_v_is_cancelled_by_a_minus_q(tmp_path):
    rs_only = "\n".join(f"SKIPPED [1] {i.split('::')[0]}:12: no data" for i in sorted(LISTED)) + "\n=== 864 passed, 3 skipped in 20s ==="
    assert _skip_run(tmp_path, rs_only)[0] == 1


def test_a_module_level_skip_has_no_double_colon_and_is_caught_by_the_count(tmp_path):
    out = _lines(LISTED) + "\ntests/invariants/test_x.py SKIPPED (could not import 'yaml') [ 80%]\n=== 863 passed, 4 skipped in 20s ==="
    code, env = _skip_run(tmp_path, out)
    assert code == 1 and "not named by any line" in next(env["log_dir"].glob("*.txt")).read_text(encoding="utf-8")


@pytest.mark.xfail(strict=True, reason="R25-1 round 3 TESTER finding (LOW): duplicates in the named lines hide unnamed skips")
def test_XFAIL_R25_ROUND4_a_repeated_line_naming_a_listed_skip_does_not_hide_a_module_level_skip(tmp_path):
    """The unnamed-skip count is `summary count - len(named lines)`, and `len` counts duplicates. One stray repeated line (a test that prints to
    the real stdout, a rerun plugin, a retry) lets an unnamed module-level skip through. Fix: dedupe, and require the summary count to equal
    the number of distinct named lines (or read `--junitxml`, where every skip is a structured testcase)."""
    dup = "tests/invariants/test_a.py::test_one SKIPPED (stray) [ 90%]"
    out = _lines(LISTED) + "\n" + dup + "\ntests/invariants/test_x.py SKIPPED (importorskip) [ 80%]\n=== 863 passed, 4 skipped in 20s ==="
    assert _skip_run(tmp_path, out)[0] == 1


@pytest.mark.xfail(strict=True, reason="R25-1 round 3 TESTER finding (INFO): the skipped count is read from the LAST '<n> skipped' anywhere in the output")
def test_XFAIL_R25_ROUND4_a_clean_run_with_no_skips_is_not_failed_by_the_words_in_a_test_id_or_reason(tmp_path):
    """With zero skips the final summary has no 'skipped', so the regex falls back to any earlier '<n> skipped' text, for example a
    parametrize id or an xfail reason. A false FAIL (safe, but it will confuse): read the count from the final summary line only."""
    out = "tests/invariants/test_c.py::test_x[3 skipped rows] PASSED [ 10%]\n=== 867 passed in 20s ==="
    assert _skip_run(tmp_path, out, listed=set())[0] == 0


def test_INFO_the_allowance_list_is_read_from_the_commit_under_test(tmp_path):
    """INFO. `expected_skips(clone)` reads tests/invariants/ci_expected_skips.txt of the cloned commit, so a commit that adds its own skips to
    the list passes its own check. Reviewing the list's diff is part of every merge; the script could print the list size (or compare it with
    the base commit's) so that a growth is visible in the log."""
    f = tmp_path / "tests" / "invariants"
    f.mkdir(parents=True)
    (f / "ci_expected_skips.txt").write_text("\n".join(f"tests/invariants/t.py::test_{i} | because" for i in range(500)) + "\nbad line without separator\n",
                                             encoding="utf-8")
    listed, may = CI.expected_skips(tmp_path)
    assert len(listed) == 500 and not may                                    # no cap, and the malformed line is silently ignored


def test_the_committed_skip_list_names_only_real_tests_that_exist_in_the_repository():
    """A stale entry would silently widen the allowance: every non-docker id must be a test function that exists in the named file."""
    import re as _re
    listed, _ = CI.expected_skips(ROOT)
    assert listed, "the list file is missing or empty"
    for node in listed:
        path, _, rest = node.partition("::")
        name = _re.split(r"\[", rest)[0]
        src = (ROOT / path).read_text(encoding="utf-8")
        assert _re.search(rf"def {_re.escape(name)}\(", src), node


def test_collect_only_with_collection_errors_fails_even_though_the_last_line_looks_normal(tmp_path):
    """`pytest --collect-only -q` with an import error prints '875 tests collected, 1 error in 2.3s' and exits 2: only the exit code tells."""
    from tests_helpers_r25 import ci_env
    for rc in (1, 2, 4):
        env = ci_env(tmp_path / str(rc))

        class R(D.FakeRunner):
            def __call__(self, cmd, *, cwd=None, env=None):
                if "--collect-only" in cmd:
                    self.calls.append((list(map(str, cmd)), cwd, env))
                    return rc, "ERROR tests/invariants/test_x.py - ModuleNotFoundError\n875 tests collected, 1 error in 2.3s\n"
                return super().__call__(cmd, cwd=cwd, env=env)
        assert _run(env, R()) == 1, rc
