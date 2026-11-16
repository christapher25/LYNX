Task: R20-5
Role: DEV-B (owner of fixes; round 0 was LEAD committing the existing work unchanged)
Branch: row20/refresh-wrapper-followups
Head SHA: 162bccd
Result: READY
Date: 2026-11-10 (Round 1)

What it is and what to check: tasks\R20-5.md.
Files (git diff main...c91b956): scripts/run_data_refresh.py, tests/test_run_data_refresh.py.
Commands run by LEAD: pre-commit hook at the commit: python -m pytest tests/invariants -q -> 825 passed in 194.54s.
Targeted tests NOT re-run by LEAD; TESTER runs them.
Long job for LEAD: none.
No PLANNING report and no recorded mutation proofs from the author; treat a test that cannot fail as a finding.

## Round 1 (DEV-B, 2026-11-10)
Branch row20/refresh-wrapper-followups, head 1a48f10 = c91b956 + merge of main (48acad7, merge not rebase per BOARD) + the fix commit. Result: READY.
Fixes (scripts/run_data_refresh.py, tests/test_run_data_refresh.py only):
1. REQUIRED 1: "not yet published" now uses the FIRST date of the key (_first_date replaces _last_date). A failed range key that starts before today (ends today or later) fails the step; keys starting today or later stay pending. Single-date keys unchanged.
2. REQUIRED 2: a failed key that matches the date pattern but is not a calendar date (2026-13-45, or a range with 2026-02-30) no longer raises: WARNING "not a valid calendar date; counted as FAILED", the step fails with a clean non-zero exit. It is never treated as pending.
3. OPTIONAL 3 (done): the equity bhavcopy manifest is read once per step; is_expected_stale_reserve takes an optional equity_last argument (reads the file itself when omitted, so existing callers and tests are unchanged). Behaviour unchanged.
4. NOT done by design: range keys stay never-excusable.
Tests first: 7 new round-1 tests (3 range-start-before-today cases, 2 pending cases, invalid single and range key, read-once) failed on c91b956 (proved: 7 failed / 86 passed before the code change), all pass after.
Commands: python -m pytest tests/test_run_data_refresh.py -q -> 93 passed. Tester's tests from tester/R20-5 (847e3a3, tests/test_R20-5_tester.py, run from a copy in the scratchpad) -> 8 passed, including the two range tests and the invalid-calendar test. Pre-commit hook: tests/invariants 825 passed.
Mutation proof: pending decided by the LAST date again -> the three test_round1_failed_range_key_starting_before_today_still_fails cases fail (3 failed, 90 passed); restored, tree clean.
Differences from the brief: none. No network, nothing under data\ touched, nothing deleted.

## Round 1, main merged (DEV-B)
Merged main (cafdf68, R20-1 merged) into the branch as 162bccd: merge commit only, no conflicts, no file overlap with the two R20-5 files. python -m pytest tests/test_run_data_refresh.py -q -> 93 passed. The Round 1 fix commit is 1a48f10 (reviewed content unchanged). Result: READY at head 162bccd.
