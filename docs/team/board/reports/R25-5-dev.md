# R25-5 DEV-A report (ci_equivalent round 4) - head fe4fe95 on row25/ci-floor (from main 21884d2)
Changes in scripts/ci_equivalent.py, tests/invariants/ci_min_collected.txt (875), tests/test_R25-5_ci_floor.py (17 tests).
1. Floor: needs passed > 0; passed+skipped+xfailed+xpassed+failed+errors == collected (from collect-only); collected >= the committed minimum. A missing summary line or unreadable collected count fails. A lowered or deleted minimum is logged as "minimum lowered from X to Y" next to the base's value.
2. `--base <ref>` (default main). A merge commit with no --base is compared with its first parent (`sha^1`); detection needs `sha^2` to resolve to a different SHA. The log says which was used. Wording "merge base"/"added since the merge base" is kept for the merge-base case.
3. A line changed from required to MAY-SKIP is logged "loosened to MAY-SKIP: <id>".
4. The skip count is read from the last line matching `=+ ... in N.Ns ... =+`; a trailing stderr line no longer zeroes it. If no such line exists the skip count falls back to the last non-empty line (old behaviour) but the floor check fails.
Mutants, all killed: passed>0 off; counts-add-up off; minimum off; lowered not shown (2 tests); merge uses merge-base; loosened off; last-non-empty-line.
Disclosed changes to older tests (each now asserts the intended behaviour or fixes an inconsistent fixture):
- R25-1 SkipRunner summary passed = 834 - skips (counts must add up); R25-1 tester summary 864 -> 862 passed (867 collected); the one-rev-parse test filters on `^{commit}`.
- R25-3 tester: INFO stderr-line test now expects the run to pass; XFAIL (no floor) marker removed; INFO loosened test now expects "loosened"; the argv test passes base="main".
Real-data: nothing run here. 158 tests pass across the five ci files. Open: the minimum 875 is as given in the brief; LEAD to confirm it against a real run's collected count.
