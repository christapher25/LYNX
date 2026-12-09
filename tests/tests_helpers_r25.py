"""Shared fixtures of tests/test_R25-1_tester.py (kept apart so the test file stays readable). Not a test module."""
import importlib.util
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def stored(tmp_path):
    return _load("r25_check_fit_helper_dev", "tests/test_R25-1_check_fit_change.py").stored(tmp_path)


def ci_env(tmp_path, **extra):
    repo = tmp_path / "repo"
    repo.mkdir(parents=True, exist_ok=True)
    (repo / ".env").write_text("DATABASE_URL=postgres://x\nSECRET_THING=1\n# c\nOTHER=2\n", encoding="utf-8")
    environ = {"PATH": os.environ.get("PATH", ""), "GIT_DIR": str(repo / ".git"), "DATABASE_URL": "postgres://leak", "SECRET_THING": "s", "OTHER": "o",
               "KEEP_ME": "yes", **extra}
    return dict(repo=repo, tmp_parent=tmp_path / "tmp", log_dir=tmp_path / "logs", environ=environ)
