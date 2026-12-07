Task: R20-1
Role: LEAD (standing in for the dev: existing row 20 work committed unchanged for review; DEV-A owns any fixes)
Branch: row20/corp-actions-refresh
Head SHA: e781c8f
Result: READY
Date: 2026-11-10

What it is and what to check: tasks\R20-1.md.
Files (git diff main...241d9c7): data/ingest_corporate_actions.py (modified), scripts/audit_corp_action_refresh.py, tests/test_ingest_corporate_actions.py, tests/test_audit_corp_action_refresh.py (new).
Commands run by LEAD: pre-commit hook at the commit: python -m pytest tests/invariants -q -> 825 passed in 171.91s.
Targeted tests NOT re-run by LEAD this cycle (previous lead's log: 22 then 56 passed); TESTER runs them.
Long job for LEAD: none (the real refresh already ran: refresh_corporate_actions 20261110_135846 / 20261110_145146, repl 20261110_154401).
Differences from a normal dev task: no PLANNING report, no mutation proofs recorded by the author; reviewers should treat missing proofs as findings only where a test cannot fail.

## Round 1 (DEV-A, 2026-11-10)
Head SHA: 66026f8 (one commit on top of 241d9c7). Result: READY
Changes (allowed paths only: data/ingest_corporate_actions.py, tests/test_ingest_corporate_actions.py):
1. Required: in refresh_symbol's keep loop, a kept factor-bearing row now records its semantic key, so a later fetched row with the same (ex_date, action_type, factor) is not appended and gets the same "possible reworded duplicate NOT added" WARNING. Rows without a factor are unaffected (two dividends on one day still both kept).
2. Optional, done: the "FETCH FAILED" print() in ingest_symbol is now log.warning with the same text.
Tests added first, both failed on 241d9c7: test_two_reworded_bonus_rows_new_in_one_fetch_append_only_one_and_warn, test_fetch_failed_in_default_ingest_is_a_log_warning_not_a_print.
Commands: python -m pytest tests/test_ingest_corporate_actions.py tests/test_audit_corp_action_refresh.py -q -> 58 passed. Tester's tests/test_R20-1_tester.py (from tester/R20-1 c2ee1b1, run from a temporary copy, not committed) -> 7 passed, including test_two_reworded_bonus_rows_new_in_one_fetch_are_not_both_added. Pre-commit hook: invariants passed.
Mutation proof: replace the recording line with `pass` -> test_two_reworded_bonus_rows_new_in_one_fetch_append_only_one_and_warn fails (1 failed, 46 passed); restored with git checkout, tree clean.
Not done, per LEAD: stable sort kept, main() repair kept, dtype effect left to R20-2.
Differences from the brief: none.

## Merge of main (DEV-A, 2026-11-10)
Head SHA: e781c8f. Result: READY. Merge of main only, no content change since 66026f8.
Command: git merge main (07cf8cc) on row20/corp-actions-refresh: clean forward merge, no conflict, no rebase. It brought in only R20-4's three files (scripts/report_unexplained_moves.py, tests/test_report_unexplained_moves.py, tests/test_R20-4_tester.py).
Checks: python -m pytest tests/test_ingest_corporate_actions.py tests/test_audit_corp_action_refresh.py -q -> 58 passed. git diff --stat main...HEAD: the same 4 files as before (data/ingest_corporate_actions.py, scripts/audit_corp_action_refresh.py, tests/test_audit_corp_action_refresh.py, tests/test_ingest_corporate_actions.py). Tree clean.
The merge commit's pre-commit hook was not triggered (git merge made it without running the invariant suite); TESTER runs the full suite per BOARD.
