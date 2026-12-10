# R25-1 dev report: platform-independent v4 gate fit, CI-equivalent runner (DEV-A)

Branch row25/ci-fix from main 47f2391. Tests first dbffe2a, code 01322e6. READY.

## What changed
- `vanta/m1.py`: new `ols_fsum(x, y)` (centred closed-form OLS, `math.fsum` for every sum, constant x gives slope 0 and the mean of y). `v4_gate_reconstruction` calls it. Same quantile, same strict `> 0`, same cap. No LAPACK, BLAS or scipy call in the fit.
- Toy (`tests/invariants/vanta/vanta_toys_m1.py`): fit lines changed the same way (inline fsum, independent of m1).
- `scripts/check_v4_fit_change.py`: read-only. Rebuilds each stored v4 log's calibration (score, y_net from the log; label_end_date from `labels/h<h>_cliff*/`, matured_at via `m1.matured_at` and the trading calendar), recomputes every decision with the old np.polyfit fit and the new one, reports decisions, rows, max |bound diff|, every flipped `published` flag, and how many stored flags differ from each recompute. Writes only `logs/v4_fit_change_<time>.txt`. If logs or labels are absent it says so and recomputes nothing. LEAD runs it on data/processed/m1 (v4 logs and per-symbol labels are stored there; q and cap are the module defaults, min_cal 20 as run_arms).
- `scripts/ci_equivalent.py`: clone with `--no-hardlinks` outside the repo, GIT_* dropped from every child, fresh venv, Python 3.12 check, only requirements/base.txt, `pytest tests/invariants/ -v` then the collect-only "no tests ran" check with DATABASE_URL and every .env variable removed; writes `logs/ci_equivalent/<sha>.txt`; exit 0 only if both pass, 2 if it cannot start. Interpreter from `--python` or `config.CI_PYTHON` (env LYNX_CI_PYTHON). Removes only its own temporary directory.
- `config.py`: `CI_PYTHON` only.

## Toy mutant tightened (separate change, no expectation touched)
- Before: `bound = fitted + cut if "wrong_quantile" in bugs else fitted - cut`, with `qq = q` for the mutant.
- After: `bound = fitted - cut` for both; the mutant differs only by using the q quantile (`qq = q`).
- Why: the check's shortfalls are symmetric (+1, -1, +1, -1), so `fitted + q-quantile` equalled `fitted - (1-q)-quantile` exactly. The old mutant was a mathematical no-op and `test_m1_mutant_fails[v4_bound-wrong_quantile]` passed only because polyfit's last-digit noise moved the threshold row. With an exact fit it stopped failing. The corrected mutant publishes score 0.5 (bound 1.5 against 0.5), as the check's own docstring says.

## Tests (new: 3 files, 22 tests; plus the untouched invariants)
- Exactness: random dyadic data (n = 4, 8, 16) equals exact `Fraction` OLS bit for bit (slope always; intercept where the exact slope is dyadic, at least 30 cases); the v4_bound design gives slope 1, intercept 0 and threshold bound exactly 0.0.
- 200 row permutations of a calibration set with wide magnitudes give bit-identical fitted values, bounds and publications; a companion test shows a plain sum changes with the order on the same data.
- Structural: np.polyfit, dot, matmul, np.linalg.* and scipy patched to raise; the v4 gate still runs; source check.
- ci_equivalent (fake runner): no GIT_* in any child, DATABASE_URL and .env names absent in the test children, clone outside the repo with `--no-hardlinks` and removed afterwards (a sibling file survives), only base.txt installed, "no tests ran" fails, failures listed in the log, a non-3.12 interpreter refused before installing.
- check_v4_fit_change: counts, no flip when the fits agree, a flipped flag listed, missing inputs reported, writes only under the log dir.
- Mutants: restore np.polyfit (4 tests fail: exact bound-zero design, permutations, no-BLAS, source); plain sum in row order (2 fail: permutations, constant-x mean). Restored: 9 pass.

## Disclosed
- My own first expectation for the constant-x mean (0.2) was wrong in the last digit; the test now expects `fsum(y)/n`.
- A first fake runner matched "pytest" inside pytest's own temp path; fixed to match "-m pytest".
- `ols_fsum` is a new function in m1.py (the brief said "the fit lines only"): it is the fit, moved into a testable function.

## Not done / for LEAD
- I could not reproduce the CI failure here (this machine passes before and after). The permutation and bound-zero tests prove the new fit is exact and order-independent; the real proof is GitHub CI after the owner pushes.
- check_v4_fit_change.py and ci_equivalent.py have not been run on real data or a real clone (fake-runner tests only).

## Round 2 (LEAD's security review) - head 3c5cc07 on row25/ci-fix
- Merged main (615c11e, with R23-0a and the PyYAML pin) into row25/ci-fix as 4c7f4f4 (no rebase).
- MEDIUM-1: every child environment drops GIT_*, PYTHON*, VIRTUAL_ENV*, CONDA_* and PIP_* (DROPPED_PREFIXES); the venv is created with `python -I -m venv`.
- LOW-1: the commit is resolved with `git rev-parse --verify --end-of-options <c>^{commit}` and must be 40 lowercase hex (else exit 2, nothing cloned); a pip failure now writes `logs/ci_equivalent/<sha>.txt` (exit 1).
- Tests first 2eade38 (9 failing), code 3c5cc07. Disclosed: the tests-first fake runner did not yet return the requested sha or fail pip on request, so some of those failures were for that reason; the fake is fixed in 3c5cc07 and the mutants below prove the tests.
- Mutants (all killed, one test each): variables passed through; no -I; short sha accepted; no log on a pip failure. Restored: 18 pass in the file, 31 across the three R25-1 files.

## Round 3 - head 072e524 on row25/ci-fix (merged tester/R25-1 first: b60d936)
1. `ols_fsum` has the exact constant-x branch again (`x.min() == x.max()` gives slope 0.0, intercept fsum(y)/n); same in the toy fit in vanta_toys_m1.py.
2. ci_equivalent: every child gets an ALLOWLISTED environment (PATH, SYSTEMROOT, WINDIR, COMSPEC, PATHEXT, TEMP, TMP, USERPROFILE, HOME, LOCALAPPDATA, APPDATA, LANG, LC_*; case-insensitive), the clone venv's Scripts/bin first on PATH once it exists. The drop-lists and env-file handling are gone.
3. Skips: pytest runs with `-v -rs`; any SKIPPED node not in tests/invariants/ci_expected_skips.txt fails, as does a summary count larger than the named lines. The file has LEAD's 7 required skips plus the docker test marked MAY-SKIP. A listed skip that ran is reported in the log. The list comes from LEAD's two runs (8 on Windows, 7 on GitHub Linux before the docker test existed); I did not run the full suite.
4. Collect-only fails on any non-zero exit and on "no tests collected" / "no tests ran".
Also: option-like commits (leading "-") are refused with exit 2 before any git call.
Disclosed: tests and code are in one commit this round (the tester's xfail tests served as the tests-first); older tests were adjusted (KEEP_ME no longer passes through; the default fake pytest output no longer claims skips; the --weird case became "weird").
Mutants, all killed: no constant-x branch (10+ fail); allowlist off (32 fail); skips unchecked (3 fail); collect exit ignored (1 fail). Restored: 107 pass in the two ci files, 187 across the R25-1 files and vanta m1 invariants.
