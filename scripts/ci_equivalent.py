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

# Every child gets an ALLOWLISTED environment and nothing else (PYTEST_ADDOPTS, REDIS_*, NEO4J_*, API_*, LYNX_*, PYTHON*, PIP_*, .env names in any case
# cannot reach the tests). Names are matched case-insensitively (Windows upper-cases them). Add a name here only with a reason.
ALLOWED_ENV = {
    "PATH": "finding git and the system tools; the clone venv's bin/Scripts is put first for every child after the venv exists",
    "SYSTEMROOT": "Windows: Python and sockets do not start without it", "WINDIR": "Windows system folder", "COMSPEC": "Windows: subprocess shell=True",
    "PATHEXT": "Windows: finding git.exe and python.exe", "TEMP": "temporary files (pytest tmp_path, pip builds)", "TMP": "temporary files",
    "USERPROFILE": "Windows home (git, pip cache)", "HOME": "POSIX home (git, pip cache)", "LOCALAPPDATA": "Windows pip cache and git config",
    "APPDATA": "Windows git and pip config", "LANG": "locale, so output decodes the same",
}


def clean_env(environ, venv_bin=None) -> dict:
    """The child environment: only ALLOWED_ENV names and LC_*; PATH gets the clone venv's bin/Scripts first once the venv exists."""
    out = {k: v for k, v in environ.items() if k.upper() in ALLOWED_ENV or k.upper().startswith("LC_")}
    if venv_bin is not None:
        key = next((k for k in out if k.upper() == "PATH"), "PATH")
        out[key] = str(venv_bin) + os.pathsep + out.get(key, "")
    return out


def expected_skips(clone: Path) -> tuple[set, set]:
    """(listed node ids, the MAY-SKIP subset) from the committed tests/invariants/ci_expected_skips.txt of the cloned commit. No file: no skip allowed."""
    f = Path(clone) / "tests" / "invariants" / "ci_expected_skips.txt"
    listed, may = set(), set()
    if f.is_file():
        for line in f.read_text(encoding="utf-8").splitlines():
            if line.strip() and not line.startswith("#") and " | " in line:
                node, reason = line.split(" | ", 1)
                node = node.strip().replace(chr(92), "/")
                listed.add(node)
                if reason.strip().startswith("MAY-SKIP"):
                    may.add(node)
    return listed, may


def skipped_nodes(output: str) -> tuple[list[str], int]:
    """(DISTINCT node ids of the `-v` lines that say SKIPPED, the skipped count of the FINAL summary line). Only the last non-empty line is read for the
    count (a test that prints "9 skipped" earlier cannot move it); a final line with no count means 0."""
    ids = sorted({l.split(" SKIPPED")[0].strip().replace(chr(92), "/") for l in output.splitlines()
                  if " SKIPPED" in l and "::" in l.split(" SKIPPED")[0]})
    final = next((l for l in reversed(output.splitlines()) if l.strip()), "")
    m = re.findall(r"(\d+) skipped", final)
    return ids, int(m[-1]) if m else 0


def allowance_diff(repo, sha: str, clone: Path, runner, env) -> list[str]:
    """Log lines: the size of the allowance list at the commit and its difference from the merge base's list (merge base of the commit and `main`)."""
    now, _ = expected_skips(clone)
    lines = [f"allowance list: {len(now)} entries"]
    rc, out = runner(["git", "-C", str(repo), "merge-base", sha, "main"], cwd=None, env=env)
    base = out.strip().splitlines()[-1] if rc == 0 and out.strip() else ""
    if not re.fullmatch(r"[0-9a-f]{40}", base):
        return lines + ["  merge base unavailable: the list could not be compared"]
    rc, out = runner(["git", "-C", str(repo), "show", f"{base}:tests/invariants/ci_expected_skips.txt"], cwd=None, env=env)
    lines.append(f"  merge base {base[:10]}")
    if rc != 0:
        before = set()
        lines.append("  no allowance file at the merge base")
    else:
        before = {l.split(" | ", 1)[0].strip().replace(chr(92), "/") for l in out.splitlines() if l.strip() and not l.startswith("#") and " | " in l}
    added, removed = sorted(now - before), sorted(before - now)
    lines += [f"  added since the merge base: {i}" for i in added] + [f"  removed since the merge base: {i}" for i in removed]
    if not added and not removed:
        lines.append("  unchanged since the merge base")
    return lines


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
    log_dir = Path(log_dir) if log_dir else config.LOG_DIR / "ci_equivalent"
    if commit.startswith("-"):
        print(f"{commit!r} looks like an option, not a commit", file=sys.stderr)
        return 2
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
        base_env = clean_env(environ, venv_bin=_venv_python(venv).parent)       # from here on the clone venv's bin/Scripts is first on PATH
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
        t_rc, t_out = runner([vpy, "-m", "pytest", "tests/invariants/", "-v", "-rs"], cwd=str(clone), env=base_env)
        c_rc, c_out = runner([vpy, "-m", "pytest", "tests/invariants/", "--collect-only", "-q"], cwd=str(clone), env=base_env)
        last = c_out.strip().splitlines()[-1] if c_out.strip() else ""
        collected = c_rc == 0 and bool(last) and "no tests ran" not in c_out and "no tests collected" not in c_out
        summary = next((l for l in reversed(t_out.strip().splitlines()) if l.strip()), "")
        fails = [l for l in t_out.splitlines() if l.startswith(("FAILED", "ERROR"))]
        listed, may = expected_skips(clone)
        ids, n_skipped = skipped_nodes(t_out)
        unexpected = sorted(set(i for i in ids if i not in listed))
        unlisted_count = abs(n_skipped - len(ids))                            # the final line's count must equal the number of DISTINCT named ids
        ran_anyway = sorted(listed - set(ids))
        skips_ok = not unexpected and not unlisted_count
        log_dir.mkdir(parents=True, exist_ok=True)
        (log_dir / f"{sha}.txt").write_text("\n".join([
            f"commit: {sha}", f"requested: {commit}", f"interpreter: {python}", "", "pip freeze:", freeze.strip(), "",
            f"test run exit code: {t_rc}", f"summary: {summary}", "failures:", *(fails or ["  none"]), "",
            *allowance_diff(repo, sha, clone, runner, base_env), "",
            f"skips: {len(ids)} named, summary says {n_skipped}; check {'ok' if skips_ok else 'FAILED'}",
            *[f"  unexpected skip: {i}" for i in unexpected], *([f"  {n_skipped - len(ids)} skipped test(s) not named by any line" if n_skipped > len(ids)
                                                         else f"  the summary counts {n_skipped} skips but {len(ids)} distinct ones are named"] if unlisted_count else []),
            *[f"  listed skip that ran or was absent: {i}{' (MAY-SKIP)' if i in may else ''}" for i in ran_anyway], "",
            f"collect-only check: {'ok' if collected else 'FAILED'} (exit {c_rc}: {last or 'no output'})"]) + "\n", encoding="utf-8")
        ok = t_rc == 0 and collected and skips_ok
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
