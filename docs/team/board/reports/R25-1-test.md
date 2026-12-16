APPROVED at 072e524 (round 3), with one LOW and two INFO items in the skip check

# R25-1 test report, round 3 (TESTER, 2026-12-10)
Head **072e524** on row25/ci-fix (round 3 merged my tester/R25-1 first: b60d936). Replaces the round 1 report.
Tester branch **tester/R25-1 at 8f73fb5** (on 072e524), nothing pushed. Fakes, tmp dirs and synthetic data only; no clone, no real data.

## Suites at the head (single files, 3 passes)
| Suite | Result |
|---|---|
| tests/test_R25-1_tester.py (mine) | 85 passed, 2 xfailed (the two round 3 findings below) every pass |
| test_R25-1_ols (9), test_R25-1_ci_equivalent (30), test_R25-1_check_fit_change (4), invariants vanta/test_vanta_m1.py (67) | all passed every pass |
| tests/invariants (pre-commit on 8f73fb5) | 874 passed, 1 skipped (the docker test) |

## Round 1's findings, now
All of them pass with the markers removed (77 tests, none xfailed, at the start of the round):
- **Constant x:** `ols_fsum` takes the exact branch again (`n and x.min() == x.max()`: slope 0, intercept fsum(y)/n): ten value/size pairs that gave noise slopes now give 0.0, and the 21-equal-scores window no longer publishes on noise.
- **Environment:** an allowlist (PATH, SYSTEMROOT, WINDIR, COMSPEC, PATHEXT, TEMP, TMP, USERPROFILE, HOME, LOCALAPPDATA, APPDATA, LANG, LC_*), matched case-insensitively; none of PYTHONPATH, PYTHONHOME, VIRTUAL_ENV, CONDA_*, PIP_*, PYTEST_*, nor shell variables such as REDIS_PASSWORD or API_* reach any child; the clone venv's Scripts/bin is first on PATH; `-I` is passed to `python -m venv`.
- **Option-like commit** (`--all`, `-q`, `--git-dir=...`, `-h`) is refused with exit 2 before any git call; `rev-parse --verify --end-of-options <commit>^{commit}` and a 40-hex check; a pip failure now writes a log.
- **Skips and collect-only:** see below.

## The skip check: what I tried
Held (all fail the run or pass correctly, as intended):
- A skip whose reason contains `::` and the word SKIPPED, or quotes a listed node id, does not hide an unlisted skip (the node id is taken before the first ` SKIPPED`), and a listed id quoted in a listed skip's reason is not counted twice.
- xfail, xpass and xfailed counts are not skips (a run with `3 skipped, 1 xfailed, 1 xpassed` and three listed skips passes).
- A `-rs` short summary with no `-v` lines (for example `-v` cancelled by a `-q`) fails (the count is larger than the named lines).
- A module-level skip (`tests/invariants/test_x.py SKIPPED`, no `::`) is caught by the count and named in the log.
- Collect-only with collection errors (`875 tests collected, 1 error`, exit 1, 2 or 4) fails; empty output and "no tests ran" / "no tests collected" fail.
- The committed list names only tests that exist in the files they name (every id is a real `def`).

Findings:
1. **LOW, duplicates in the named lines hide an unnamed skip (a false PASS).** `unlisted_count = max(0, summary count - len(ids))` and `ids` is a list with duplicates. One stray repeated line naming a listed skip (a test writing to the real stdout, a rerun or retry plugin) lets an unnamed module-level skip (an `importorskip` of a missing package) through: `863 passed, 4 skipped` with four named lines of which one is a repeat exits 0. Fix: use the distinct ids and require `n_skipped == len(distinct ids)`, or read `--junitxml`, where every skip is a structured testcase. Pinned as a strict xfail (`test_XFAIL_R25_ROUND4_a_repeated_line...`).
2. **INFO, a false FAIL on a clean run.** The skipped count is the last `<n> skipped` anywhere in the output; with zero skips the final summary has no such words and the regex falls back to an earlier match, for example a parametrize id `test_x[3 skipped rows]` or an xfail reason, so a clean run fails. Safe, but confusing: read the count from the final summary line only. Pinned (strict xfail).
3. **INFO, the allowance list is read from the commit under test** (`tests/invariants/ci_expected_skips.txt` of the clone), so a commit that adds its own skips passes its own check; there is no cap, and a line without ` | ` is silently ignored (test shows 500 entries accepted). Reviewing the list's diff is part of the merge; printing its size (or comparing it with the base commit's) in the log would make growth visible.

## Mutants (scratch copy of 072e524 plus my file; each fails a named test)
| Mutant | Killed by |
|---|---|
| g1 constant-x branch removed | the constant-x tests (11 fail) |
| g2 allowlist off | the env tests (28 fail) |
| g3 skips never checked | the skip tests (5 fail) |
| g4 venv not first on PATH | the PATH test |
| g5 unnamed skips not counted | the skip tests (4 fail) |
| g6 collect exit code ignored | survived the first set (the existing cases also had an empty or "no tests" line); I added the collection-errors test (exit 1, 2, 4 with a normal-looking last line) and it now dies |
| g7 option-like commit allowed | the commit test (5 fail) |
After the restore: 85 passed, 2 xfailed. DEV-A's mutants (constant-x, allowlist, skips, collect exit) are in R25-1-dev.md.

## Not verified here
LEAD's real run of the script at 072e524 (hostile parent environment: PASS, 867 passed, 8 skipped, collect 875) is LEAD's; I did not clone or install anything. The CPU-dependent numerics noted in round 1 (BLAS dot in `newey_west_se`, `np.exp` age weights) go to R25-2.
