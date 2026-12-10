# R25-1 security review (LEAD)

Head SHA: 01322e6 (tests first dbffe2a; base 47f2391)
Result: CHANGES (1 MEDIUM, 1 LOW). The fit itself is CLEAR.

## Checked, fine
- **`vanta/m1.py`**: `ols_fsum` is the closed-form, centred OLS with `math.fsum`. There is no LAPACK, BLAS, linalg or scipy call in the fit. Constant x gives slope 0 and the fsum mean, the same as the old `ptp == 0` branch. The quantile, the strict `> 0` and the cap are unchanged.
- **The toy**: it has the same fit inline. The `wrong_quantile` mutant now subtracts the wrong quantile, which is the bug the check's docstring describes. LEAD confirmed this earlier. No test expectation changed.
- **`config.CI_PYTHON`** is read from an env var. It is a path, not a secret.
- **`scripts/check_v4_fit_change.py`** only reads Parquet (`data/processed/m1` logs and labels) and writes one text file under `config.LOG_DIR`. There is no subprocess, pickle or eval, and nothing is deleted.
- **`scripts/ci_equivalent.py`**:
  - Every subprocess is a list with no shell.
  - GIT_* variables are dropped for every git call.
  - The clone is `--no-hardlinks` into its own `mkdtemp`, and only that folder is removed.
  - DATABASE_URL and every `.env` name are dropped from the test environment.
  - The collect-only check is like CI's, and it also fails on a non-zero exit.

## MEDIUM-1: the child environment inherits Python's own variables, so a false PASS is possible
`clean_env` drops only GIT_* (plus DATABASE_URL and the .env names for the tests). `PYTHONPATH`, `PYTHONHOME`, `PYTHONSTARTUP`, `PYTHONUSERBASE`, `PYTHONNOUSERSITE`, `VIRTUAL_ENV` and the like pass through. `VIRTUAL_ENV` is set in LEAD's shell today.

A `PYTHONPATH` pointing at the main checkout, or at the main venv's site-packages, would let the clone import modules or packages that base.txt does not install. Today's PyYAML gap would then pass locally and still fail on GitHub. That defeats the purpose of the merge rule.

Fix: drop every `PYTHON*` variable plus `VIRTUAL_ENV`, `VIRTUAL_ENV_PROMPT`, `CONDA_*` and `PIP_*` from every child (pip, venv and pytest). Pin the venv with `-I` where the interpreter allows it (`python -I -m venv`).

Tests first:
- With PYTHONPATH set to a folder holding a fake `yaml` module, a clone whose invariants import yaml FAILS when base.txt lacks it.
- None of those variables reach any child (assert on the fake runner's env).
- Mutant: drop the new filter.

## LOW-1: `rev-parse` takes the commit argument as an option
`git -C repo rev-parse <commit>` accepts a value starting with `-` (for example `--git-dir`) and prints something that is not a SHA. The length check catches most cases, but not all.

Fix: `git rev-parse --verify --end-of-options <commit>^{commit}`, and require the output to match `^[0-9a-f]{40}$`.

Test: `--all` and `-q` are refused with exit 2, and nothing is cloned.

## Note (not a finding)
On a pip failure the run exits 1 without writing the log file. Write the log there too, so every refusal leaves a record. Fix it in the same round if it is trivial.

## Real-data checks still due (LEAD, after merge)
- `python -m scripts.check_v4_fit_change` on the stored M1 v4 logs, to count flipped publications.
- `scripts/ci_equivalent.py` on the merge commit, compared with LEAD's hand-run result (615c11e: 867 passed, 8 skipped, 875 collected).

## Round 2 (3c5cc07): MEDIUM-1 and LOW-1 fixed, CLEAR for this round
- Every child env drops GIT_*, PYTHON*, VIRTUAL_ENV*, CONDA_* and PIP_*, and the venv is created with `python -I -m venv`. The commit is resolved with `rev-parse --verify --end-of-options <c>^{commit}` and must be 40 lowercase hex. A pip failure writes the log.
- Real runs by LEAD (the script at 3c5cc07, loaded from a scratch copy, logs in the scratchpad):
  - on 3c5cc07: PASS, 867 passed, 8 skipped; collect-only 875;
  - on b1a0fcc with PYTHONPATH set to the main venv's site-packages (which holds PyYAML): FAIL, 1 error collecting test_R23_0a_dev_safety.py. The leak is closed.
- TESTER's R25-1 review (01322e6) adds:
  - a MEDIUM in the fit: the constant-x branch was lost;
  - more ci_equivalent gaps: PYTEST_ADDOPTS and other variables leak (so a drop-list is not enough); the venv is not first on PATH; a skip-heavy run passes; the collect-only check misses "no tests collected".
  
  All go to round 3, with an env ALLOWLIST and a committed expected-skips list.

## Round 3 (072e524): CLEAR
- `ols_fsum`: an exactly constant x (min == max) returns slope 0 and the fsum mean before centring. The toy is the same. TESTER's MEDIUM is fixed.
- ci_equivalent:
  - Every child gets an ALLOWLISTED environment: PATH (with the clone venv first once it exists), SYSTEMROOT, WINDIR, COMSPEC, PATHEXT, TEMP, TMP, USERPROFILE, HOME, LOCALAPPDATA, APPDATA, LANG and LC_*. Names are matched case-insensitively, each with a reason.
  - A commit starting with "-" exits 2 before any git call.
  - An unlisted skip, or a summary count larger than the named skips, fails the run.
  - The committed `tests/invariants/ci_expected_skips.txt` holds 7 required skips and 1 MAY-SKIP (docker).
  - Collect-only fails on any non-zero exit and on "no tests collected" or "no tests ran".
- Accepted risk: the skip list is part of the cloned commit, so a change to it is reviewed like any other change.
- LEAD's real run with a hostile parent environment (PYTEST_ADDOPTS="-k nothing_matches_this", PYTHONPATH set to the main venv's site-packages, a fake DATABASE_URL): PASS. 867 passed, 8 skipped; "8 named, summary says 8; check ok"; collect-only exit 0, 875 collected. The -k would have deselected everything had it leaked.
