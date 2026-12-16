APPROVED at 1e70671 (R25-5), with two LOW (a lowered or deleted minimum is logged, not refused) and three INFO

# R25-5 test and verify report (TESTER, 2026-12-10)
Head **1e70671** on row25/ci-floor (code fe4fe95, then the --base guard), base 21884d2. Tester branch **tester/R25-5** (on 1e70671), nothing pushed. Fake runners only; no clone, install or real run (LEAD's real run on fe4fe95: floor ok, minimum 875 = collected). Allowed paths respected: scripts/ci_equivalent.py, tests/invariants/ci_min_collected.txt (875), tests.

## Suites (single files, 3 passes)
tests/test_R25-5_tester.py (mine, 27) plus tests/test_R25-5_ci_floor.py (DEV-A, 17) and the adjusted R25-1 and R25-3 ci tests: 48 passed in the two R25-5 files every pass. tests/invariants run by the pre-commit hook on my commit.

## Items
1. **Floor on what ran: met.** Passed > 0, passed + skipped + xfailed + xpassed + failed + errors = collected (from collect-only), collected >= the committed minimum; a missing summary line or an unreadable collected count fails. Checked on a 13-row table: a normal run, xfail/xpass, failures (they count as ran; the exit code fails the run), a summary with the `(1:02:03)` suffix, warnings not counted as tests, `870/875 tests collected (5 deselected)`, all-skipped, counts off by one in either direction, below the minimum, unreadable collected, no summary.
2. **`--base`: met.** An explicit base is used even for a merge commit; empty means main; a merge commit with no base is compared with its first parent (detected by `sha^2` resolving to a different commit); `-x`, `--all`, `--upload-pack=evil` and `-` are refused with exit 2 before any git call.
3. **Loosened skips: met.** A required line changed to MAY-SKIP is logged "loosened to MAY-SKIP: <id>"; the reverse is not; a new MAY-SKIP line is an addition.
4. **Final summary line: met.** The last line shaped like `=== ... in N.Ns ===` is the summary, so a trailing stderr line no longer zeroes the skip count (my R25-3 INFO is closed).

## Findings
1. **LOW, a lowered minimum is logged but does not fail.** The minimum is read from the commit under test; 875 lowered to 100 shows "minimum lowered from 875 to 100" next to the base's value and the run passes, so a commit that removes tests and lowers the floor together passes its own check. Pinned.
2. **LOW, a deleted minimum file switches the collected-count floor off.** The log says "minimum lowered from 875 to none" and the run passes (the passed and adds-up checks still run). Suggest effective minimum = max(commit's, base's), with a deliberate flag to lower it. Pinned.
3. **INFO, the summary line is recognised by its shape** (equals signs, `in N.Ns`): a hostile test suite could print one; the runner is a guard against accidents.
4. **INFO, a fast-forward merge is still blind** when `main` is already at the merged tip (no merge commit, merge base is the commit itself): use `--base <pre-merge main>` there.
5. As before: the allowance list and the minimum come from the commit under test, so reading the diff in the log (and the "lowered" line) is part of every merge.

## Mutants (scratch copy of 1e70671 plus my file; each fails a named test)
passed > 0 off, adds-up off, minimum compare off, loosened off, merge uses merge-base only, base guard off, summary = last non-empty line: all 7 killed. DEV-A's seven are in R25-5-dev.md.

## Verdict
APPROVED at 1e70671.
