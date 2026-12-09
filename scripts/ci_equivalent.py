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


def parse_allowance(text: str) -> tuple[set, set]:
    """(listed node ids, the MAY-SKIP subset) from the text of an allowance file."""
    listed, may = set(), set()
    for line in text.splitlines():
        if line.strip() and not line.startswith("#") and " | " in line:
            node, reason = line.split(" | ", 1)
            node = node.strip().replace(chr(92), "/")
            listed.add(node)
            if reason.strip().startswith("MAY-SKIP"):
                may.add(node)
    return listed, may


def expected_skips(clone: Path) -> tuple[set, set]:
    """(listed node ids, the MAY-SKIP subset) from the committed tests/invariants/ci_expected_skips.txt of the cloned commit. No file: no skip allowed."""
    f = Path(clone) / "tests" / "invariants" / "ci_expected_skips.txt"
    return parse_allowance(f.read_text(encoding="utf-8")) if f.is_file() else (set(), set())


SUMMARY_RE = re.compile(r"^=+ (.*) in [0-9.]+s(?: \([^)]*\))? =+\s*$")
COUNT_RE = re.compile(r"(\d+) (passed|failed|skipped|xfailed|xpassed|errors?|deselected|warnings?)")


def summary_line(output: str) -> str:
    """The LAST line that looks like pytest's final summary (`=== ... in 5.2s ===`), or ''. Later stderr lines (a ResourceWarning) cannot hide it."""
    return next((l.strip() for l in reversed(output.splitlines()) if SUMMARY_RE.match(l.strip())), "")


def summary_counts(line: str) -> dict:
    out: dict = {}
    for n, word in COUNT_RE.findall(line):
        key = "errors" if word.startswith("error") else "warnings" if word.startswith("warning") else word
        out[key] = out.get(key, 0) + int(n)
    return out


def floor_check(summary: str, collected_out: str, minimum) -> list[str]:
    """Reasons the run does not count as a real run (empty list: ok). passed > 0; passed + skipped + xfailed + xpassed + failed + errors == collected;
    collected >= the committed minimum (None: no minimum file)."""
    why = []
    line = summary_line(summary)
    m = re.search(r"(\d+)(?:/\d+)? tests? collected", collected_out)
    n_col = int(m.group(1)) if m else None
    if not line:
        return ["no pytest summary line was found"]
    c = summary_counts(line)
    if c.get("passed", 0) <= 0:
        why.append("no test passed")
    total = sum(c.get(k, 0) for k in ("passed", "skipped", "xfailed", "xpassed", "failed", "errors"))
    if n_col is None:
        why.append("the collected count could not be read")
    elif total != n_col:
        why.append(f"the counts do not add up: {total} reported by the summary, {n_col} collected")
    if minimum is not None and n_col is not None and n_col < minimum:
        why.append(f"collected {n_col} is below the committed minimum {minimum}")
    return why


def skipped_nodes(output: str) -> tuple[list[str], int]:
    """(DISTINCT node ids of the `-v` lines that say SKIPPED, the skipped count of the FINAL summary line). Only the last non-empty line is read for the
    count (a test that prints "9 skipped" earlier cannot move it); a final line with no count means 0."""
    ids = sorted({l.split(" SKIPPED")[0].strip().replace(chr(92), "/") for l in output.splitlines()
                  if " SKIPPED" in l and "::" in l.split(" SKIPPED")[0]})
    final = summary_line(output) or next((l for l in reversed(output.splitlines()) if l.strip()), "")
    m = re.findall(r"(\d+) skipped", final)
    return ids, int(m[-1]) if m else 0


def resolve_base(repo, sha: str, base, runner, env) -> tuple[str, str]:
    """(base commit or '', a note). With `base`: the merge base of the commit and that ref. Without: for a merge commit its first parent (so a scratch
    merge is compared with what it merged into), otherwise the merge base with main."""
    if base is None:
        rc, out = runner(["git", "-C", str(repo), "rev-parse", "--verify", "--end-of-options", f"{sha}^2"], cwd=None, env=env)
        second = out.strip().splitlines()[-1] if rc == 0 and out.strip() else ""
        if re.fullmatch(r"[0-9a-f]{40}", second) and second != sha:
            rc, out = runner(["git", "-C", str(repo), "rev-parse", "--verify", "--end-of-options", f"{sha}^1"], cwd=None, env=env)
            first = out.strip().splitlines()[-1] if rc == 0 and out.strip() else ""
            if re.fullmatch(r"[0-9a-f]{40}", first):
                return first, "first parent (merge commit)"
    ref = base or "main"
    rc, out = runner(["git", "-C", str(repo), "merge-base", "--end-of-options", sha, ref], cwd=None, env=env)
    found = out.strip().splitlines()[-1] if rc == 0 and out.strip() else ""
    return (found if re.fullmatch(r"[0-9a-f]{40}", found) else ""), f"merge base with {ref}"


def _show(repo, base: str, path: str, runner, env):
    rc, out = runner(["git", "-C", str(repo), "show", f"{base}:{path}"], cwd=None, env=env)
    return out if rc == 0 else None


def allowance_diff(repo, sha: str, clone: Path, runner, env, base=None, base_sha=None, note=None) -> list[str]:
    return allowance_changes(repo, sha, clone, runner, env, base, base_sha, note)[0]


def allowance_changes(repo, sha: str, clone: Path, runner, env, base=None, base_sha=None, note=None) -> tuple[list[str], list[str], list[str]]:
    """(log lines, added ids, loosened ids): the size of the allowance list at the commit, its difference from the base (see resolve_base) and every
    line loosened to MAY-SKIP. With no base file or no base the lists are empty: nothing can be compared."""
    now, now_may = expected_skips(clone)
    lines = [f"allowance list: {len(now)} entries"]
    if base_sha is None:
        base_sha, note = resolve_base(repo, sha, base, runner, env)
    if not base_sha:
        return lines + ["  merge base unavailable: the list could not be compared"], [], []
    word = "first parent" if note.startswith("first parent") else "merge base"
    lines.append(f"  {word} {base_sha[:10]}" + ("" if word == "merge base" and base is None else f" ({note})"))
    text = _show(repo, base_sha, "tests/invariants/ci_expected_skips.txt", runner, env)
    if text is None:
        before, before_may = set(), set()
        lines.append(f"  no allowance file at the {word}")
    else:
        before, before_may = parse_allowance(text)
    added, removed = sorted(now - before), sorted(before - now)
    loosened = sorted((now & before) & now_may - before_may)
    lines += [f"  added since the {word}: {i}" for i in added] + [f"  removed since the {word}: {i}" for i in removed]
    lines += [f"  loosened to MAY-SKIP: {i}" for i in loosened]
    if not added and not removed and not loosened:
        lines.append(f"  unchanged since the {word}")
    if text is None:
        return lines, [], []                     # the list is being introduced: logged as added, but there is nothing to hold it against
    return lines, added, loosened


MIN_PATH = "tests/invariants/ci_min_collected.txt"


def read_minimum(text):
    try:
        return int((text or "").strip().splitlines()[0])
    except (ValueError, IndexError):
        return None


def minimum_lines(repo, clone: Path, base_sha: str, runner, env, allow_lower=None) -> tuple[int | None, list[str], list[str]]:
    """(effective minimum, log lines, failure reasons). Effective = max(the commit's value, the base's); a deleted or lowered commit value does not lower
    it. A deliberate lowering needs a non-empty `allow_lower` reason: the effective minimum is then the commit's own value."""
    f = Path(clone) / MIN_PATH
    now = read_minimum(f.read_text(encoding="utf-8")) if f.is_file() else None
    before = read_minimum(_show(repo, base_sha, MIN_PATH, runner, env)) if base_sha else None
    out = [f"minimum collected: {now if now is not None else 'none'} (base {before if before is not None else 'none'})"]
    why = []
    effective = max([v for v in (now, before) if v is not None], default=None)
    if before is not None and (now is None or now < before):
        to = now if now is not None else "none"
        out.append(f"  minimum lowered from {before} to {to}")
        if now is None:                                                        # never allowed: a floor must always exist and be recorded in git
            why.append(f"{MIN_PATH} was deleted (base {before}); lower the minimum by writing a smaller number, do not delete the file")
        elif allow_lower and allow_lower.strip():
            out.append(f"  lowering allowed by --allow-lower-minimum: {before} -> {to}; reason: {allow_lower.strip()}")
            effective = now
        else:
            why.append(f"the minimum was lowered from {before} to {to} without --allow-lower-minimum")
    return effective, out, why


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


def run(commit: str = "HEAD", *, repo=None, python=None, runner=None, tmp_parent=None, log_dir=None, environ=None, base=None, allow_lower_minimum=None, allow_new_skips=None) -> int:
    repo = Path(repo) if repo else Path(__file__).resolve().parents[1]
    python = python or config.CI_PYTHON
    if not python:
        print("no interpreter: pass --python or set LYNX_CI_PYTHON (config.CI_PYTHON)", file=sys.stderr)
        return 2
    runner = runner or subprocess_runner
    environ = os.environ if environ is None else environ
    base_env = clean_env(environ)
    log_dir = Path(log_dir) if log_dir else config.LOG_DIR / "ci_equivalent"
    if base is not None and str(base).startswith("-"):
        print(f"--base {base!r} looks like an option, not a ref", file=sys.stderr)
        return 2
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
        base_sha, base_note = resolve_base(repo, sha, base, runner, base_env)
        minimum, min_lines, min_why = minimum_lines(repo, clone, base_sha, runner, base_env, allow_lower_minimum)
        floor_why = floor_check(t_out, c_out, minimum) + min_why
        if not base_sha:                                                       # fail CLOSED: with no base nothing can be held against anything
            floor_why.append("the base could not be resolved: the minimum and the skip list were not compared; pass --base <ref>")
        allow_lines, added, loosened = allowance_changes(repo, sha, clone, runner, base_env, base=base, base_sha=base_sha, note=base_note)
        new_skip_why = [f"added skip without --allow-new-skips: {i}" for i in added] + [f"loosened skip without --allow-new-skips: {i}" for i in loosened]
        if new_skip_why and allow_new_skips and allow_new_skips.strip():
            allow_lines.append(f"  new or loosened skips allowed by --allow-new-skips; reason: {allow_new_skips.strip()}")
            new_skip_why = []
        floor_why += new_skip_why
        log_dir.mkdir(parents=True, exist_ok=True)
        (log_dir / f"{sha}.txt").write_text("\n".join([
            f"commit: {sha}", f"requested: {commit}", f"interpreter: {python}", "", "pip freeze:", freeze.strip(), "",
            f"test run exit code: {t_rc}", f"summary: {summary}", "failures:", *(fails or ["  none"]), "",
            *allow_lines, "",
            *min_lines, f"floor check: {'ok' if not floor_why else 'FAILED'}", *[f"  {w}" for w in floor_why], "",
            f"skips: {len(ids)} named, summary says {n_skipped}; check {'ok' if skips_ok else 'FAILED'}",
            *[f"  unexpected skip: {i}" for i in unexpected], *([f"  {n_skipped - len(ids)} skipped test(s) not named by any line" if n_skipped > len(ids)
                                                         else f"  the summary counts {n_skipped} skips but {len(ids)} distinct ones are named"] if unlisted_count else []),
            *[f"  listed skip that ran or was absent: {i}{' (MAY-SKIP)' if i in may else ''}" for i in ran_anyway], "",
            f"collect-only check: {'ok' if collected else 'FAILED'} (exit {c_rc}: {last or 'no output'})"]) + "\n", encoding="utf-8")
        ok = t_rc == 0 and collected and skips_ok and not floor_why
        print(f"{'PASS' if ok else 'FAIL'}: {summary}; collect-only: {last}")
        return 0 if ok else 1
    finally:
        _rmtree(tmp)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("commit", nargs="?", default="HEAD")
    ap.add_argument("--python", default=None)
    ap.add_argument("--repo", default=None)
    ap.add_argument("--base", default=None, help="ref the allowance list and the minimum are compared with (default: main, or the first parent of a merge commit)")
    ap.add_argument("--allow-lower-minimum", default=None, metavar="REASON", help="accept a lowered or deleted tests/invariants/ci_min_collected.txt; the reason is logged")
    ap.add_argument("--allow-new-skips", default=None, metavar="REASON", help="accept added or loosened entries in the skip allowance list; the reason is logged")
    a = ap.parse_args(argv)
    return run(a.commit, repo=a.repo, python=a.python, base=a.base, allow_lower_minimum=a.allow_lower_minimum, allow_new_skips=a.allow_new_skips)


if __name__ == "__main__":
    sys.exit(main())
