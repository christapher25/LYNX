# R25-3 DEV-A report (TESTER's R25-1 LOW: skip check)
Branch row25/ci-skips from main 22db431. Tests first bee1800, code 43e5bab. Only scripts/ci_equivalent.py and tests changed. Nothing pushed.
- Skipped ids are deduplicated; the count comes from the FINAL non-empty line only (a line with no count means 0); the run fails unless that count equals the number of distinct named ids (exact equality, either direction).
- The log prints "allowance list: N entries" and its diff against the merge base's list (`git merge-base <sha> main`, then `git show <base>:tests/invariants/ci_expected_skips.txt`): added, removed, unchanged, "no allowance file at the merge base", or "merge base unavailable" (not fatal).
- The tester's two strict xfails for these findings lost their markers (they now pass).
Mutants, all killed: no dedupe (3 fail); count read from the whole output (2); count may exceed ids only (2); no allowance log (4). Restored: 128 passed across the three ci test files.
Disclosed: the code was drafted in the working tree before the tests-first commit (committed in order); earlier log wording "not named by any line" is kept because the R25-1 tests assert it.
