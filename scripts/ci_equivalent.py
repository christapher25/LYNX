"""R25-1: a CI-equivalent run, for LEAD to do before every merge (GitHub's CI is the real proof; this catches what only a clean machine shows).

    python -m scripts.ci_equivalent [COMMIT] [--python PATH] [--repo PATH]

Clones COMMIT (default HEAD) with `git clone --no-hardlinks` into a temporary directory outside the repository, with every GIT_* variable dropped
(a leaked GIT_DIR once re-initialised the shared repository), makes a fresh Python 3.12 venv there, installs only requirements/base.txt, runs
`python -m pytest tests/invariants/ -v` and then CI's `--collect-only` "no tests ran" check, with DATABASE_URL and every variable of the repository's
.env removed from the child environment. Writes logs/ci_equivalent/<sha>.txt (commit, pip freeze, summary line, failures). Exit 0 only if both steps
pass; 1 on a failure; 2 when it cannot start (wrong interpreter). The interpreter comes from --python or config.CI_PYTHON. Only the temporary
directory this run created is removed."""
from __future__ import annotations

import argparse
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

import config

ALWAYS_DROPPED = ("DATABASE_URL",)


DROPPED_PREFIXES = ("GIT_", "PYTHON", "VIRTUAL_ENV", "CONDA_", "PIP_")     # a PYTHONPATH or pip setting could give a false PASS or leak the repo


def clean_env(environ, extra_drop=()) -> dict:
    """The child environment: no git, Python, virtualenv, conda or pip variables (only the temporary clone's own venv may decide what runs)."""
    return {k: v for k, v in environ.items() if not k.startswith(DROPPED_PREFIXES) and k not in extra_drop}


def env_file_names(repo: Path) -> list[str]:
    f = Path(repo) / ".env"
    if not f.is_file():
        return []
    names = []
    for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            names.append(line.split("=", 1)[0].removeprefix("export ").strip())
    return names


def subprocess_runner(cmd, *, cwd=None, env=None):
    p = subprocess.run([str(c) for c in cmd], cwd=cwd, env=env, capture_output=True, text=True, errors="replace")
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def _rmtree(path: Path) -> None:
    def fix(func, p, _exc):                                        # git's packed objects are read-only on Windows
        os.chmod(p, stat.S_IWRITE)
        func(p)
    shutil.rmtree(path, onerror=fix)


def _venv_python(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def run(commit: str = "HEAD", *, repo=None, python=None, runner=None, tmp_parent=None, log_dir=None, environ=None) -> int:
    repo = Path(repo) if repo else Path(__file__).resolve().parents[1]
    python = python or config.CI_PYTHON
    if not python:
        print("no interpreter: pass --python or set LYNX_CI_PYTHON (config.CI_PYTHON)", file=sys.stderr)
        return 2
    runner = runner or subprocess_runner
    environ = os.environ if environ is None else environ
    base_env = clean_env(environ)
    test_env = clean_env(environ, (*ALWAYS_DROPPED, *env_file_names(repo)))
    log_dir = Path(log_dir) if log_dir else config.LOG_DIR / "ci_equivalent"
    rc, out = runner(["git", "-C", str(repo), "rev-parse", "--verify", "--end-of-options", f"{commit}^{{commit}}"], cwd=None, env=base_env)
    sha = out.strip().splitlines()[-1] if rc == 0 and out.strip() else ""
    if rc != 0 or not re.fullmatch(r"[0-9a-f]{40}", sha):
        print(f"cannot resolve {commit}: {out.strip()[:200]}", file=sys.stderr)
        return 2
    tmp = Path(tempfile.mkdtemp(prefix="ci_equivalent_", dir=tmp_parent))
    try:
        clone, venv = tmp / "clone", tmp / "venv"
        steps = [(["git", "clone", "--no-hardlinks", str(repo), str(clone)], None),
                 (["git", "-C", str(clone), "checkout", "--detach", sha], None)]
        for cmd, cwd in steps:
            rc, out = runner(cmd, cwd=cwd, env=base_env)
            if rc != 0:
                print(f"{' '.join(cmd[:3])} failed: {out.strip()[:300]}", file=sys.stderr)
                return 2
        rc, out = runner([python, "-I", "-m", "venv", str(venv)], cwd=str(tmp), env=base_env)
        if rc != 0:
            print(f"venv failed: {out.strip()[:300]}", file=sys.stderr)
            return 2
        vpy = str(_venv_python(venv))
        rc, out = runner([vpy, "-c", "import sys; print(sys.version_info[:2])"], cwd=str(clone), env=base_env)
        if rc != 0 or out.strip().splitlines()[-1:] != ["(3, 12)"]:
            print(f"the interpreter is not Python 3.12 ({out.strip()[:80]}); CI uses 3.12", file=sys.stderr)
            return 2
        rc, out = runner([vpy, "-m", "pip", "install", "-r", "requirements/base.txt"], cwd=str(clone), env=base_env)
        if rc != 0:
            log_dir.mkdir(parents=True, exist_ok=True)
            lines = [f"commit: {sha}", f"requested: {commit}", f"interpreter: {python}", "", f"pip install failed (exit {rc}):", out.strip()[-2000:]]
            (log_dir / f"{sha}.txt").write_text(chr(10).join(lines) + chr(10), encoding="utf-8")
            print(f"pip install failed: {out.strip()[-300:]}", file=sys.stderr)
            return 1
        _, freeze = runner([vpy, "-m", "pip", "freeze"], cwd=str(clone), env=base_env)
        t_rc, t_out = runner([vpy, "-m", "pytest", "tests/invariants/", "-v"], cwd=str(clone), env=test_env)
        c_rc, c_out = runner([vpy, "-m", "pytest", "tests/invariants/", "--collect-only", "-q"], cwd=str(clone), env=test_env)
        last = c_out.strip().splitlines()[-1] if c_out.strip() else ""
        collected = c_rc == 0 and bool(last) and "no tests ran" not in last
        summary = next((l for l in reversed(t_out.strip().splitlines()) if l.strip()), "")
        fails = [l for l in t_out.splitlines() if l.startswith(("FAILED", "ERROR"))]
        log_dir.mkdir(parents=True, exist_ok=True)
        (log_dir / f"{sha}.txt").write_text("\n".join([
            f"commit: {sha}", f"requested: {commit}", f"interpreter: {python}", "", "pip freeze:", freeze.strip(), "",
            f"test run exit code: {t_rc}", f"summary: {summary}", "failures:", *(fails or ["  none"]), "",
            f"collect-only check: {'ok' if collected else 'FAILED'} ({last or 'no output'})"]) + "\n", encoding="utf-8")
        ok = t_rc == 0 and collected
        print(f"{'PASS' if ok else 'FAIL'}: {summary}; collect-only: {last}")
        return 0 if ok else 1
    finally:
        _rmtree(tmp)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("commit", nargs="?", default="HEAD")
    ap.add_argument("--python", default=None)
    ap.add_argument("--repo", default=None)
    a = ap.parse_args(argv)
    return run(a.commit, repo=a.repo, python=a.python)


if __name__ == "__main__":
    sys.exit(main())
