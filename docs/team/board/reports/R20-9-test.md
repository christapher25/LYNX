APPROVED
Task: R20-9
Role: TESTER
Branch: row20/data-refresh-chain (tester tests on tester/R20-9)
Head SHA: 972d89f
Tester branch SHA: 024c5fc (adds tests/test_R20-9_tester.py only)
Result: APPROVED
Date: 2026-11-12

## Findings
No defect found. Tried: corrupt or odd checkpoint contents (empty, not JSON, list, null, wrong types, non-string step names): every one restarts the chain at the first step and never crashes; unknown step names skip nothing real; first-step failure exits with its code and nothing else runs; a failed step is never recorded as completed; a guard failure leaves the other steps recorded and a same-day rerun runs only the guard; orphan lines from several children all reach the summary; --days gives the computed refresh-from date; every child command is an argument list (no shell).
1. LOW (notes only) checkpoint skipping is by step name only, so if upstream data changes after a step completed on the same start date and day, a rerun reuses that step. This is the briefed behaviour (--restart-downstream is the override).
2. LOW the guard's pass/fail depends on the exit code; if the guard script itself were unreachable the wrapper reports the child's non-zero exit like any other failure (correct).

## Commands and results (head 972d89f, tracked tree clean; untracked data junction and .env only)
- pytest tests/test_run_data_refresh.py -q: 124 passed.
- pytest tests/invariants -q: 825 passed in 204s.
- tests/test_R20-9_tester.py (14 cases) run 3x: 14 passed each time.
- No real child, no network, nothing written under data\ (children faked; checkpoint path redirected to tmp).

## Mutants
- Continue after a failed step: 2 of my tests fail (killed).
- Three mutants SURVIVED my tests because they are behaviourally equivalent to the original: letting the checkpoint skip the guard (the guard condition is checked separately), recording the guard as completed, and dropping the string-type filter on checkpoint entries. The dev's own T5 and T6 tests cover the guard cases.
Mutants applied in this worktree and restored from a backup; git diff of the script is clean.
LEAD merges tester/R20-9 with the task.
