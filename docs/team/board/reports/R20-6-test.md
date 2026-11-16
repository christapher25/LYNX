APPROVED
Task: R20-6
Role: TESTER
Branch: row20/paper-log-backfill (tester tests on tester/R20-6-r2)
Head SHA: abaeab5
Tester branch SHA: 07d907d (tests/test_R20-6_tester.py, 13 tests)
Result: APPROVED
Date: 2026-11-11

Supersedes my report for 2c5caeb. My earlier LOW finding (a missing late flag was read as True) is FIXED at abaeab5: `late.notna() & (late == True)`.

## Findings
None new. code_head (git rev-parse HEAD in the jsonl record) fails soft to null when git is unavailable and never breaks a run.

## Commands and results (head abaeab5, tracked tree clean; untracked data junction and .env only)
- pytest tests/test_run_paper_log_backfill.py -q: 20 passed.
- pytest tests/invariants -q: 825 passed in 273s.
- tests/test_R20-6_tester.py (my 10 earlier tests, 3 runs): 10 passed each time; with 3 new tests: 13 passed (None late flag fails, python/numpy bool flags pass, git failure leaves code_head null and the run succeeds).
- No real dry-run or backfill; child faked; nothing written under data\ or logs\.

## Mutants
- back to `.astype(bool)`: test_late_flag_missing_value_is_not_treated_as_late fails (killed).
- code_head removed from the record: test_code_head_failure_does_not_break_a_run fails (killed).
Mutants applied in this worktree and restored from a backup; git diff of the script is clean.
LEAD merges tester/R20-6-r2 with the task (supersedes tester/R20-6 bd5a998).
