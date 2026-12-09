"""R24-1 round 1 (LEAD's LOW-1): the log must prove which code ran. decide, mature, calibrate and fit-models refuse, writing nothing, when the
git commit is unknown or when `git status --porcelain` shows a change to a tracked file under vanta/, scripts/ or config.py. An untracked
file, or a change outside those paths, is allowed. Temporary git repos only."""
import importlib.util
import os
import subprocess
from pathlib import Path

import pandas as pd
import pytest

from vanta import forward_log as fl

ROOT = Path(__file__).resolve().parents[1]


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tests" / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


A = _load("r24_core_for_guard", "test_R24-1_forward_log.py")
C = _load("r24_cli_for_guard", "test_R24-1_cli.py")


def git(repo, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, env=env, check=True)


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    for rel in ("vanta/m.py", "scripts/s.py", "config.py", "docs/notes.txt"):
        (r / rel).parent.mkdir(parents=True, exist_ok=True)
        (r / rel).write_text("x = 1\n", encoding="utf-8")
    git(r, "init", "-q")
    git(r, "config", "user.email", "t@example.com")
    git(r, "config", "user.name", "t")
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "init")
    return r


def head(repo):
    return git(repo, "rev-parse", "HEAD").stdout.strip()


# ---------------------------------------------------------------------------------------------------------------- the guard itself
def test_a_clean_repo_passes_and_returns_the_head_commit(repo):
    assert fl.CodeGuard(repo).check() == head(repo)


def test_an_unknown_commit_is_refused(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    git(empty, "init", "-q")                                         # a repo with no commit
    with pytest.raises(fl.Refused, match="unknown"):
        fl.CodeGuard(empty).check()
    with pytest.raises(fl.Refused, match="unknown"):
        fl.CodeGuard(tmp_path / "not-a-repo-at-all").check()


@pytest.mark.parametrize("rel", ["vanta/m.py", "scripts/s.py", "config.py"])
def test_a_dirty_tracked_file_under_the_watched_paths_is_refused(repo, rel):
    (repo / rel).write_text("x = 2\n", encoding="utf-8")
    with pytest.raises(fl.Refused, match=rel.replace(".", r"\.")):
        fl.CodeGuard(repo).check()


def test_a_staged_but_uncommitted_change_is_refused_too(repo):
    (repo / "vanta" / "m.py").write_text("x = 3\n", encoding="utf-8")
    git(repo, "add", "vanta/m.py")
    with pytest.raises(fl.Refused, match="vanta"):
        fl.CodeGuard(repo).check()


def test_an_untracked_file_elsewhere_is_allowed(repo):
    (repo / "scratch.txt").write_text("hello", encoding="utf-8")
    (repo / "docs" / "new.md").write_text("hello", encoding="utf-8")
    assert fl.CodeGuard(repo).check() == head(repo)


def test_a_change_to_a_tracked_file_outside_the_watched_paths_is_allowed(repo):
    (repo / "docs" / "notes.txt").write_text("changed\n", encoding="utf-8")
    assert fl.CodeGuard(repo).check() == head(repo)


def test_the_hooks_git_variables_do_not_redirect_the_check(repo, monkeypatch):
    monkeypatch.setenv("GIT_DIR", str(ROOT / ".git"))
    monkeypatch.setenv("GIT_INDEX_FILE", str(ROOT / ".git" / "index"))
    assert fl.CodeGuard(repo).check() == head(repo)


# ---------------------------------------------------------------------------------------------------------------- the four commands
def dirty(repo):
    (repo / "vanta" / "m.py").write_text("x = 99\n", encoding="utf-8")
    return fl.CodeGuard(repo)


def snapshot(*roots):
    return {p: p.read_bytes() for r in roots for p in Path(r).rglob("*") if p.is_file()}


def test_decide_refuses_and_writes_nothing_when_the_code_is_dirty(tmp_path, repo):
    w = A.make_world(tmp_path)
    w["log"] = fl.ForwardLog(tmp_path / "log", clock=w["clock"], guard=dirty(repo))
    before = snapshot(tmp_path)
    with pytest.raises(fl.Refused, match="vanta"):
        A.run_decide(w)
    assert snapshot(tmp_path) == before and w["log"].blocks() == []


def test_decide_on_a_clean_repo_records_that_commit(tmp_path, repo):
    w = A.make_world(tmp_path)
    w["log"] = fl.ForwardLog(tmp_path / "log", clock=w["clock"], guard=fl.CodeGuard(repo))
    w["log"].record_go_live(A.GO_LIVE)
    block = A.run_decide(w)
    assert block["commit"] == head(repo)


def test_mature_refuses_when_the_code_is_dirty_and_writes_nothing(tmp_path, repo):
    w = A.make_world(tmp_path)
    w["log"] = fl.ForwardLog(tmp_path / "log", clock=w["clock"], guard=fl.CodeGuard(repo))
    w["log"].record_go_live(A.GO_LIVE)
    A.run_decide(w)
    w["clock"].set("2027-03-01 20:00:00")
    w["log"].guard = dirty(repo)
    before = snapshot(tmp_path / "log")
    with pytest.raises(fl.Refused, match="vanta"):
        fl.mature(w["log"], C.OutcomeProvider())
    assert snapshot(tmp_path / "log") == before


def test_calibrate_refuses_when_the_code_is_dirty_and_creates_nothing(tmp_path, repo):
    store = fl.ModelStore(tmp_path / "models", cols=A.COLS, loader=A.load_linear)
    store.fit(2027, lambda h, r, s, d: d.write_text('{"w": [1, 1]}', encoding="utf-8"), A.good_panel())
    cal = fl.Calibration(tmp_path / "cal", clock=A.Clock())
    with pytest.raises(fl.Refused, match="vanta"):
        fl.calibrate(cal, store, A.FakeProvider(), [pd.Timestamp("2026-01-02")], model_year=2027, guard=dirty(repo))
    assert not (tmp_path / "cal").exists()


def test_fit_models_refuses_when_the_code_is_dirty_and_creates_nothing(tmp_path, repo):
    store = fl.ModelStore(tmp_path / "models", cols=A.COLS)
    with pytest.raises(fl.Refused, match="vanta"):
        store.fit(2027, A.trainer, A.good_panel(), guard=dirty(repo))
    assert not (tmp_path / "models").exists()


def test_the_cli_uses_the_real_guard_by_default_for_every_writing_command(tmp_path, monkeypatch):
    cli = C._cli()

    class Refusing:
        def check(self):
            raise fl.Refused("dirty tracked file under vanta/: refused by the test guard")

        def commit(self):
            return "x"

    monkeypatch.setattr(cli.fl, "CodeGuard", lambda *a, **k: Refusing())
    base = ["--root", str(tmp_path / "log"), "--models", str(tmp_path / "models"), "--calibration", str(tmp_path / "cal")]
    kw = dict(provider=A.FakeProvider(), trainer=A.trainer, training_panel=A.good_panel(), cols=A.COLS, clock=A.Clock())
    for cmd in (["decide", "--date", "2027-01-08"], ["mature"], ["recheck"], ["calibrate", "--to", "2026-01-09"], ["mature-calibration"],
                ["fit-models", "--year", "2027"]):
        assert cli.main([*base, *cmd], **kw) == 2, cmd
    assert not (tmp_path / "log").exists() and not (tmp_path / "models").exists() and not (tmp_path / "cal").exists()
    for cmd in (["verify-chain"], ["interim"], ["judge", "--horizon", "20"]):       # read-only commands never need a clean tree
        assert cli.main([*base, *cmd]) in (0, 1, 2)
