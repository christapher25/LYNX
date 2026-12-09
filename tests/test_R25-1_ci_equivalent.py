"""R25-1: scripts/ci_equivalent.py (the CI-equivalent run LEAD does before every merge) and scripts/check_v4_fit_change.py. Fake runners only: no
clone, no venv, no network, no real data."""
import importlib.util
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


CI = _load("r25_ci_equivalent", "scripts/ci_equivalent.py")
SHA = "a1b2c3d4" * 5


class FakeRunner:
    def __init__(self, pytest_rc=0, pytest_out=None, collect_out="834 tests collected in 2.1s", py_version="(3, 12)", pip_rc=0, sha=SHA):
        self.calls = []
        self.pytest_rc, self.collect_out, self.py_version = pytest_rc, collect_out, py_version
        self.pip_rc, self.sha = pip_rc, sha
        self.pytest_out = pytest_out or "collected 834 items\n=== 834 passed in 250s ==="

    def __call__(self, cmd, *, cwd=None, env=None):
        self.calls.append((list(map(str, cmd)), cwd, dict(env) if env is not None else None))
        c = " ".join(map(str, cmd))
        if "rev-parse" in c:
            return 0, self.sha + chr(10)
        if "merge-base" in c:                                                     # R25-6: an unresolvable base fails closed, so the fake resolves one
            return 0, "c" * 40 + chr(10)
        if " show " in c:                                                         # and has no committed files at that base (git says "not found")
            return 128, "fatal: path not found" + chr(10)
        if "-m pip install" in c:
            return self.pip_rc, ("ERROR: could not install" if self.pip_rc else "ok")
        if "freeze" in c:
            return 0, "numpy==2.5.5\npandas==2.3.0\n"
        if "sys.version_info" in c:
            return 0, self.py_version + "\n"
        if "-m pytest" in c and "--collect-only" in c:
            return 0, self.collect_out + "\n"
        if "-m pytest" in c:
            return self.pytest_rc, self.pytest_out + "\n"
        return 0, ""


@pytest.fixture
def env(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / ".env").write_text("DATABASE_URL=postgres://x\nSECRET_THING=1\n# c\nOTHER=2\n", encoding="utf-8")
    environ = {"PATH": os.environ.get("PATH", ""), "GIT_DIR": str(repo / ".git"), "GIT_INDEX_FILE": "x", "GIT_WORK_TREE": "y",
               "DATABASE_URL": "postgres://leak", "SECRET_THING": "s", "OTHER": "o", "KEEP_ME": "yes"}
    return dict(repo=repo, tmp_parent=tmp_path / "tmp", log_dir=tmp_path / "logs", environ=environ)


def go(env, runner, **kw):
    env["tmp_parent"].mkdir(exist_ok=True)
    return CI.run("HEAD", repo=env["repo"], python="python-3.12-for-test", runner=runner, tmp_parent=env["tmp_parent"], log_dir=env["log_dir"],
                  environ=env["environ"], **kw)


def test_a_green_run_exits_zero_and_writes_the_sha_named_report(env):
    r = FakeRunner()
    assert go(env, r) == 0
    text = (env["log_dir"] / f"{SHA}.txt").read_text(encoding="utf-8")
    assert SHA in text and "numpy==2.5.5" in text and "834 passed" in text and "collected" in text


def test_every_child_environment_has_no_git_variables(env):
    r = FakeRunner()
    go(env, r)
    assert r.calls and all(not any(k.startswith("GIT_") for k in e) for _, _, e in r.calls)
    assert all("KEEP_ME" not in e and "PATH" in e for _, _, e in r.calls)           # round 3: an allowlist, nothing else passes through


def test_database_url_and_every_env_file_variable_are_absent_in_the_test_children(env):
    r = FakeRunner()
    go(env, r)
    tests = [(c, e) for c, _, e in r.calls if "-m pytest" in " ".join(c)]
    assert len(tests) == 2
    for _, e in tests:
        assert "DATABASE_URL" not in e and "SECRET_THING" not in e and "OTHER" not in e


def test_the_clone_is_outside_the_repo_with_no_hardlinks_and_is_removed_afterwards(env):
    (env["tmp_parent"]).mkdir()
    sibling = env["tmp_parent"] / "keep.txt"
    sibling.write_text("mine", encoding="utf-8")
    r = FakeRunner()
    clones = []
    orig = r.__call__

    def watching(cmd, *, cwd=None, env=None):
        if "clone" in cmd:
            target = Path(cmd[-1])
            clones.append(target)
            target.mkdir(parents=True)                                                  # the fake clone creates its folder
            (target / "f.txt").write_text("x", encoding="utf-8")
        return orig(cmd, cwd=cwd, env=env)

    assert go(env, watching) == 0
    (clone_cmd,) = [c for c, _, _ in r.calls if "clone" in c]
    assert "--no-hardlinks" in clone_cmd and str(env["repo"]) in clone_cmd
    assert env["repo"] not in clones[0].parents and env["tmp_parent"] in clones[0].parents
    assert not clones[0].exists() and sibling.read_text(encoding="utf-8") == "mine"       # only its own temporary directory is removed


def test_only_base_requirements_are_installed(env):
    r = FakeRunner()
    go(env, r)
    installs = [c for c, _, _ in r.calls if "pip" in c and "install" in c]
    assert len(installs) == 1 and installs[0][installs[0].index("-r") + 1].replace("\\", "/") == "requirements/base.txt"
    assert not any("requirements/serve" in " ".join(c) or "lockfile" in " ".join(c) for c, _, _ in r.calls)


def test_no_tests_ran_fails_the_run(env):
    assert go(env, FakeRunner(collect_out="no tests ran in 0.01s")) == 1
    assert go(env, FakeRunner(collect_out="")) == 1


def test_a_failing_test_run_exits_nonzero_and_lists_the_failures(env):
    out = "FAILED tests/invariants/vanta/test_vanta_m1.py::test_m1_real[v4_bound] - assert\n=== 2 failed, 832 passed, 7 skipped in 250s ==="
    r = FakeRunner(pytest_rc=1, pytest_out=out)
    assert go(env, r) == 1
    text = next(env["log_dir"].glob("*.txt")).read_text(encoding="utf-8")
    assert "test_m1_real[v4_bound]" in text and "2 failed, 832 passed" in text


def test_a_python_that_is_not_3_12_is_refused_before_installing(env):
    r = FakeRunner(py_version="(3, 13)")
    assert go(env, r) == 2
    assert not any("pip" in c and "install" in c for c, _, _ in r.calls)


def test_the_interpreter_comes_from_an_argument_or_config_never_hard_coded():
    src = (ROOT / "scripts" / "ci_equivalent.py").read_text(encoding="utf-8")
    assert "C:\\\\" not in src and "C:/" not in src and "/usr/bin/python" not in src
    import config
    assert hasattr(config, "CI_PYTHON")


# ---------------------------------------------------------------------------------------------------------------- round 2 (LEAD's security review)
POLLUTED = {"PYTHONPATH": "/evil", "PYTHONHOME": "/evil", "PYTHONSTARTUP": "/evil.py", "PYTHONUSERBASE": "/u", "VIRTUAL_ENV": "/venv",
            "VIRTUAL_ENV_PROMPT": "x", "CONDA_PREFIX": "/conda", "CONDA_DEFAULT_ENV": "base", "PIP_INDEX_URL": "http://evil", "PIP_REQUIRE_VIRTUALENV": "0"}


def test_python_virtualenv_conda_and_pip_variables_reach_no_child(env):
    env["environ"].update(POLLUTED)
    r = FakeRunner()
    assert go(env, r) == 0
    assert r.calls
    for cmd, _, e in r.calls:
        for k in POLLUTED:
            assert k not in e, (k, cmd)
        assert not any(k.startswith(("PYTHON", "VIRTUAL_ENV", "CONDA_", "PIP_")) for k in e), cmd
        assert "KEEP_ME" not in e and "PATH" in e


def test_the_venv_is_created_in_isolated_mode(env):
    r = FakeRunner()
    go(env, r)
    (venv_cmd,) = [c for c, _, _ in r.calls if "venv" in c and "-m" in c and c[c.index("-m") + 1] == "venv"]
    assert venv_cmd.index("-I") < venv_cmd.index("-m")


def test_the_commit_is_resolved_with_verify_end_of_options_and_a_commit_peel(env):
    r = FakeRunner()
    env["tmp_parent"].mkdir(exist_ok=True)
    CI.run("weird", repo=env["repo"], python="py", runner=r, tmp_parent=env["tmp_parent"], log_dir=env["log_dir"], environ=env["environ"])
    (rp,) = [c for c, _, _ in r.calls if "rev-parse" in c and c[-1].endswith("^{commit}")]
    assert rp[rp.index("rev-parse") + 1:rp.index("rev-parse") + 3] == ["--verify", "--end-of-options"] and rp[-1] == "weird^{commit}"


@pytest.mark.parametrize("bad", ["a1b2c3d", "g" * 40, "A1B2C3D4" * 5, "a1b2c3d4" * 5 + "ff", ""])
def test_a_resolved_value_that_is_not_40_lowercase_hex_is_refused(env, bad):
    r = FakeRunner(sha=bad)
    assert go(env, r) == 2
    assert not any("clone" in c for c, _, _ in r.calls)


def test_a_pip_failure_exits_nonzero_and_still_writes_the_log(env):
    r = FakeRunner(pip_rc=1)
    assert go(env, r) == 1
    text = (env["log_dir"] / f"{SHA}.txt").read_text(encoding="utf-8")
    assert "pip install failed" in text and "could not install" in text and SHA in text
    assert not any("pytest" in c for c, _, _ in r.calls if "-m" in c and c[c.index("-m") + 1] == "pytest")



# ---------------------------------------------------------------------------------------------------------------- round 3 (TESTER, LEAD's order)
ALLOWED = {"PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP", "USERPROFILE", "HOME", "LOCALAPPDATA", "APPDATA", "LANG"}


def test_every_child_environment_holds_only_allowlisted_names_and_the_clone_venv_comes_first_on_path(env):
    env["environ"].update({"SYSTEMROOT": "C:/Windows", "TEMP": "/t", "LC_ALL": "C", "LC_CTYPE": "C", "HOME": "/h", "REDIS_PASSWORD": "x",
                           "PYTEST_ADDOPTS": "-k nothing", "LYNX_X": "1", "Neo4j_User": "n"})
    r = FakeRunner()
    go(env, r)
    for cmd, _, e in r.calls:
        assert all(k.upper() in ALLOWED or k.startswith("LC_") for k in e), (cmd, sorted(e))
        assert e.get("LC_ALL") == "C" and e.get("HOME") == "/h" and e.get("SYSTEMROOT") == "C:/Windows"
    after_venv = [e for c, _, e in r.calls if "-m" in c and c[c.index("-m") + 1] in ("pip", "pytest")]
    firsts = [e["PATH"].split(os.pathsep)[0].replace(chr(92), "/") for e in after_venv]
    assert firsts and all("venv" in f and f.endswith(("/Scripts", "/bin")) for f in firsts), firsts


SKIP_FILE = "tests/invariants/ci_expected_skips.txt"


class SkipRunner(FakeRunner):
    """Creates the fake clone with a committed expected-skips file and prints -v style SKIPPED lines."""

    def __init__(self, expected=(), skipped=(), summary_skipped=None, **kw):
        super().__init__(**kw)
        self.expected, self.skipped = list(expected), list(skipped)
        n = len(self.skipped) if summary_skipped is None else summary_skipped
        self.pytest_out = "\n".join([f"{i} SKIPPED (reason) [ 50%]" for i in self.skipped] + [f"=== {834 - n} passed, {n} skipped in 250s ==="])

    def __call__(self, cmd, *, cwd=None, env=None):
        if "clone" in cmd:
            target = Path(cmd[-1])
            (target / "tests" / "invariants").mkdir(parents=True)
            (target / SKIP_FILE).write_text("# expected skips\n" + "\n".join(f"{i} | needs a thing" for i in self.expected) + "\n", encoding="utf-8")
        return super().__call__(cmd, cwd=cwd, env=env)


def test_the_test_run_uses_rs_so_skips_are_listed(env):
    r = SkipRunner()
    go(env, r)
    run = [c for c, _, _ in r.calls if "-m" in c and c[c.index("-m") + 1] == "pytest" and "--collect-only" not in c]
    assert "-rs" in run[0] and "-v" in run[0]


def test_skips_listed_in_the_committed_file_pass(env):
    ids = ["tests/invariants/a.py::test_x", "tests/invariants/b.py::test_y[p-1]"]
    assert go(env, SkipRunner(expected=ids, skipped=ids)) == 0
    assert go(env, SkipRunner(expected=ids, skipped=ids[:1])) == 0                      # fewer skips than listed is fine


def test_an_unlisted_skip_fails_and_is_named_in_the_log(env):
    ids = ["tests/invariants/a.py::test_x"]
    r = SkipRunner(expected=ids, skipped=ids + ["tests/invariants/c.py::test_new"])
    assert go(env, r) == 1
    text = next(env["log_dir"].glob("*.txt")).read_text(encoding="utf-8")
    assert "unexpected skip" in text and "c.py::test_new" in text


def test_a_summary_with_more_skips_than_listed_lines_fails(env):
    assert go(env, SkipRunner(expected=["tests/invariants/a.py::t"], skipped=["tests/invariants/a.py::t"], summary_skipped=9)) == 1


def test_a_missing_expected_skips_file_means_no_skip_is_allowed(env):
    assert go(env, FakeRunner(pytest_out="tests/invariants/a.py::t SKIPPED (r) [ 1%]\n=== 833 passed, 1 skipped in 5s ===")) == 1
    assert go(env, FakeRunner()) == 0


def test_the_committed_expected_skips_file_exists_with_a_reason_on_every_line():
    f = ROOT / SKIP_FILE
    assert f.is_file()
    lines = [l for l in f.read_text(encoding="utf-8").splitlines() if l.strip() and not l.startswith("#")]
    assert lines and all(" | " in l and l.split(" | ", 1)[1].strip() and "::" in l.split(" | ", 1)[0] for l in lines)


@pytest.mark.parametrize("rc,out", [(5, "834 tests collected in 2s"), (1, "834 tests collected in 2s"), (0, "no tests collected in 0.01s"),
                                    (0, "no tests ran in 0.01s"), (2, "")])
def test_the_collect_only_check_fails_on_a_nonzero_exit_or_either_empty_phrase(env, rc, out):
    class R(FakeRunner):
        def __call__(self, cmd, *, cwd=None, env=None):
            if "--collect-only" in cmd:
                self.calls.append((list(map(str, cmd)), cwd, env))
                return rc, out + "\n"
            return super().__call__(cmd, cwd=cwd, env=env)
    assert go(env, R()) == 1
