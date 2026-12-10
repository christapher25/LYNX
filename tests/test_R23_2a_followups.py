"""R23-2a security round 1: the git verdict is cached (not one process per request), the job state records the real command and whether the scrubber
is installed, and the key-store stamp sees a change that keeps the size and the modification time (the cause of a flaky test, a real race)."""
import os
import subprocess
import sys
import types
from pathlib import Path

import pytest

from api.privacy import crypto

ROOT = Path(__file__).resolve().parents[1]


# ------------------------------------------------------------------------------------------------ 1. the git verdict is cached
@pytest.fixture
def repo(tmp_path, monkeypatch):
    import config
    root = tmp_path / "repo"
    (root / "data").mkdir(parents=True)
    subprocess.run(["git", "init", "-q"], cwd=str(root), check=True)
    monkeypatch.setattr(config, "PROJECT_ROOT", root)
    config._GIT_VERDICTS.clear()
    yield root
    config._GIT_VERDICTS.clear()


def test_one_hundred_reads_of_the_setting_cause_at_most_one_git_call(repo, monkeypatch):
    import config
    f = repo / "data" / "x_token_hashes.json"
    f.write_text("{}", encoding="utf-8")
    monkeypatch.setenv("API_TOKEN_HASHES_PATH", str(f))
    calls = []
    real = subprocess.run

    def counting(*a, **k):
        calls.append(a[0])
        return real(*a, **k)
    monkeypatch.setattr(config.subprocess, "run", counting)
    for _ in range(100):
        assert config.API_TOKEN_HASHES_PATH == f
    assert len(calls) == 1


def test_the_cache_is_per_path(repo, monkeypatch):
    import config
    a, b = repo / "data" / "a_token_hashes.json", repo / "data" / "b_token_hashes.json"
    a.write_text("{}", encoding="utf-8")
    b.write_text("{}", encoding="utf-8")
    subprocess.run(["git", "add", "-f", str(b)], cwd=str(repo), check=True)
    for _ in range(3):
        monkeypatch.setenv("API_TOKEN_HASHES_PATH", str(a))
        assert config.API_TOKEN_HASHES_PATH == a
        monkeypatch.setenv("API_TOKEN_HASHES_PATH", str(b))
        with pytest.raises(RuntimeError):
            config.API_TOKEN_HASHES_PATH


def test_a_failing_git_is_cached_too(repo, monkeypatch):
    import config
    f = repo / "data" / "x_token_hashes.json"
    f.write_text("{}", encoding="utf-8")
    monkeypatch.setenv("API_TOKEN_HASHES_PATH", str(f))
    calls = []

    def missing(*a, **k):
        calls.append(1)
        raise FileNotFoundError("git")
    monkeypatch.setattr(config.subprocess, "run", missing)
    for _ in range(20):
        assert config.API_TOKEN_HASHES_PATH == f
    assert len(calls) == 1


# ------------------------------------------------------------------------------------------------ 2 and 3. the job state
@pytest.fixture
def runner(tmp_path, monkeypatch):
    from scripts import run_job
    jobs = tmp_path / "jobs_for_test.json"
    script = tmp_path / "probe.py"
    script.write_text("print('probe ran')\n", encoding="utf-8")
    jobs.write_text('{"jobs": {"probe": {"script": "%s", "max_hours": 1}}}' % str(script).replace("\\", "/"), encoding="utf-8")
    monkeypatch.setattr(run_job, "JOBS_FILE", jobs)
    monkeypatch.setattr(run_job, "STATE_DIR", tmp_path / "state")
    run_job.write_state("probe", {"name": "probe", "run_id": "t", "args": [], "max_hours": 1, "out_log": str(tmp_path / "o.log"), "err_log": str(tmp_path / "e.log")})
    return run_job


def test_the_state_records_the_command_that_really_ran_and_the_scrubber_status(runner):
    assert runner.cmd_child(types.SimpleNamespace(name="probe")) == 0
    st = runner.read_state("probe")
    assert st["state"] == "succeeded" and st["bootstrap"] is True
    assert "-c" in st["command"] and st["command"][1] == "-c" and st["command"][3:5] == ["script", st["command"][4]]
    assert st["job_command"][-1].endswith("probe.py") and "-c" not in st["job_command"]
    assert st["scrubber"] == "installed"


def test_a_job_that_runs_without_the_scrubber_is_shown_in_its_state_and_status(runner, tmp_path, monkeypatch, capsys):
    (tmp_path / "sc").mkdir()
    (tmp_path / "sc" / "sitecustomize.py").write_text(
        "import sys\nclass B:\n    def find_spec(self, name, path, target=None):\n        if name == 'api.privacy.scrubber':\n            raise ImportError('blocked for the test')\nsys.meta_path.insert(0, B())\n",
        encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "sc"))
    assert runner.cmd_child(types.SimpleNamespace(name="probe")) == 0
    st = runner.read_state("probe")
    assert st["state"] == "succeeded"                                                  # data freshness wins: the job still ran
    assert st["scrubber"] == "NOT installed: ImportError"
    assert "probe ran" in Path(st["out_log"]).read_text(encoding="utf-8") and "could not be installed" in Path(st["err_log"]).read_text(encoding="utf-8")
    assert "log scrubber NOT installed: ImportError" in runner.one_line(dict(st, name="probe"))


def test_a_normal_status_line_has_no_scrubber_note(runner):
    runner.cmd_child(types.SimpleNamespace(name="probe"))
    assert "scrubber" not in runner.one_line(dict(runner.read_state("probe"), name="probe"))


# ------------------------------------------------------------------------------------------------ 5. the key-store stamp
def _same_clock_tick(path, ns):
    os.utime(path, ns=(ns, ns))


def test_a_handle_sees_a_change_that_keeps_the_size_and_the_modification_time(tmp_path):
    """The flaky test's cause: stamp = (mtime_ns, size). Windows gives two replacements inside one ~15 ms tick the same mtime_ns, and key ids k1 and k2
    have the same length, so rotate + retire can leave the file the same size: a stale handle then kept encrypting under the retired key."""
    path = tmp_path / "ks" / "keys.json"
    master = os.urandom(32)
    v = crypto.Vault.create(path, master)
    other = crypto.Vault.open(path, master)
    before = path.stat()
    v.new_key_version()
    v.retire("k1", [])
    after = path.stat()
    assert after.st_size == before.st_size                                            # the premise: same size
    _same_clock_tick(path, before.st_mtime_ns)                                         # and the same modification time, as one clock tick gives
    assert os.stat(path).st_mtime_ns == before.st_mtime_ns
    assert other.encrypt("email", "a@example.com").split(".")[1] == "k2"
    assert other.key_ids() == ["k2"]


def test_an_unchanged_store_is_not_reloaded(tmp_path, monkeypatch):
    path = tmp_path / "ks" / "keys.json"
    master = os.urandom(32)
    crypto.Vault.create(path, master)
    h = crypto.Vault.open(path, master)
    loads = []
    real = h._load
    monkeypatch.setattr(h, "_load", lambda doc: (loads.append(1), real(doc))[1])
    for _ in range(5):
        h.encrypt("email", "a@example.com")
    assert loads == []


# ------------------------------------------------------------------------------------------------ round 3
def test_a_handle_that_cached_a_user_key_refuses_to_encrypt_after_another_handle_deleted_it(tmp_path):
    path = tmp_path / "ks" / "keys.json"
    master = os.urandom(32)
    crypto.Vault.create(path, master)
    a, b = crypto.Vault.open(path, master), crypto.Vault.open(path, master)
    u = "11111111-2222-4333-8444-555555555555"
    a.create_user_key(u)
    assert a.encrypt_for(u, "email", "x@example.com")
    assert b.delete_user_key(u) is True
    assert a.has_user_key(u) is False
    with pytest.raises(crypto.KeyCustodyError):
        a.encrypt_for(u, "email", "y@example.com")


def _job(tmp_path, body):
    script = tmp_path / "j.py"
    script.write_text(body, encoding="utf-8")
    from scripts import run_job
    return subprocess.run(run_job.child_command({"script": str(script)}, []), cwd=str(ROOT), capture_output=True, text=True, timeout=120)


def test_an_uncaught_exception_in_a_job_is_scrubbed_before_it_reaches_stderr(tmp_path):
    done = _job(tmp_path, "raise RuntimeError('boom password=MARKERsecret99 mail marker.person@example.com')\n")
    assert done.returncode == 1 and "RuntimeError" in done.stderr and "Traceback" in done.stderr
    assert "MARKERsecret99" not in done.stderr and "marker.person" not in done.stderr


def test_sys_exit_with_text_is_scrubbed_and_exits_1(tmp_path):
    done = _job(tmp_path, "import sys\nsys.exit('fatal token=MARKERtoken77xyz')\n")
    assert done.returncode == 1 and "fatal" in done.stderr and "MARKERtoken77xyz" not in done.stderr


def test_sys_exit_with_a_number_and_a_thread_exception_keep_working(tmp_path):
    assert _job(tmp_path, "import sys\nsys.exit(3)\n").returncode == 3
    done = _job(tmp_path, "import threading\nt = threading.Thread(target=lambda: 1/0)\nt.start()\nt.join()\nprint('after')\n")
    assert "after" in done.stdout and "ZeroDivisionError" in done.stderr
    done = _job(tmp_path, "import threading\ndef f():\n    raise ValueError('x password=MARKERthread55')\nt = threading.Thread(target=f)\nt.start()\nt.join()\n")
    assert "ValueError" in done.stderr and "MARKERthread55" not in done.stderr


def test_a_second_copy_of_the_scrubber_module_replaces_the_first_ones_patcher_instead_of_refusing():
    import importlib.util
    from loguru import logger
    from api.privacy import scrubber as first
    first.uninstall()
    first.install()
    spec = importlib.util.spec_from_file_location("scrubber_copy", first.__file__)
    copy = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(copy)
    try:
        copy.install()                                   # no RuntimeError: the installed patcher is a scrubber's
        assert logger._core.patcher is copy._patch
        copy.uninstall()
        assert logger._core.patcher is None
    finally:
        first.uninstall()
        first.install()
