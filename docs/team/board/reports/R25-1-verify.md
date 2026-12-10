APPROVED at 072e524 (round 3); one LOW and two INFO items in the skip check, none blocking

# R25-1 verify, round 3 (TESTER, lean mode, 2026-12-10)
Head **072e524** on row25/ci-fix, against tasks/R25-1.md, my round 1 findings and LEAD's round 2 and 3 notes.

## Allowed paths
vanta/m1.py (the fit), tests/** (the toy, new tests, tests/invariants/ci_expected_skips.txt), scripts/check_v4_fit_change.py, scripts/ci_equivalent.py, config.py (`CI_PYTHON`). The diff also carries merged commits of other rows (R23-0a, the security standard, base.txt with PyYAML) from main; no other file of this row.

## Items
1. **The fit: met.** Closed-form centred OLS with `math.fsum`; the exact constant-x branch is back (also in the toy); no LAPACK, BLAS or scipy; exact against rational OLS, order-independent, 0 flips against the old fit on 2500 random windows; M1 invariants 67 pass.
2. **check_v4_fit_change.py: met** (read-only, one file under logs/; real run is LEAD's).
3. **ci_equivalent.py: met.** Clone outside the repo with `--no-hardlinks`, every child on an allowlisted environment (no GIT_*, PYTHON*, VIRTUAL_ENV, PIP_*, CONDA_*, PYTEST_*, shell secrets or .env names reach it), the clone venv first on PATH, `python -I -m venv`, 3.12 check, base.txt only, `-v -rs` with a committed expected-skips list (an unlisted skip, or a count larger than the named lines, fails), collect-only fails on any non-zero exit and on "no tests collected" / "no tests ran", option-like commits refused before any git call, `rev-parse --verify --end-of-options ... ^{commit}`, a log on a pip failure; only its own temp directory is removed.
- **Open, minor:** duplicates in the named skip lines can hide an unnamed skip (LOW); the skipped count is read from the last `<n> skipped` anywhere (INFO, a false FAIL on a clean run); the allowance list is taken from the commit under test (INFO).

## Leakage and rule check
No data, no secrets, no network in the tests. The runner removes only its own directory and passes no variable outside the allowlist.

## Verdict
APPROVED at 072e524. Suggested follow-up (small): dedupe the named skips and require `n_skipped == len(distinct ids)` (or use `--junitxml`), and read the count from the final summary line only.
