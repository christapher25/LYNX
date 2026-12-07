APPROVED
Task: R20-1
Role: VERIFIER
Branch: row20/corp-actions-refresh
Head SHA: e781c8f
Result: APPROVED
Date: 2026-11-10

Supersedes the review of 241d9c7 (APPROVED, 4 MINOR). That earlier report is kept below as "Previous review"; this one is for e781c8f = 66026f8 (Round 1) + merge of main 07cf8cc.

## Scope checked
- git diff main...e781c8f touches exactly the 4 R20-1 files (ingester, audit script, 2 test files); the R20-4 files arrive only through the merge and are already on main (git diff 66026f8 e781c8f = R20-4 files only, no change to R20-1 code).
- git diff 241d9c7 e781c8f on R20-1 files: 2 code lines + 2 tests, nothing else.
- Targeted tests re-run: 58 passed in 4.4 s (no network). grep shows no print() left in data/ingest_corporate_actions.py.

## Findings
None BLOCKING. None new.

## Round 1 items against my previous findings
1. print() in ingest_symbol: FIXED (log.warning, same text); test_fetch_failed_in_default_ingest_is_a_log_warning_not_a_print asserts the Loguru message AND that nothing reaches stdout, so it fails on the old code.
2. Reworded duplicates inside one fetch: FIXED (data/ingest_corporate_actions.py, keep loop: a kept factor-bearing row now sets existing_by_sem[sem], so a later fetched copy is warned and not appended). test_two_reworded_bonus_rows_new_in_one_fetch_append_only_one_and_warn asserts one bonus stored, summary gained == one row, exactly one "possible reworded duplicate NOT added" WARNING. Rows without a factor (sem[2] is None) are not recorded, so two dividends on one day are still both kept (existing test). The dev reports a mutation proof (recording line -> pass fails the test); the test body would catch it.
3. Stable sort on merge: kept by LEAD decision; not re-raised.
4. main() repair: intentional per LEAD; not re-raised.

## Checks that passed
Brief items 1-7 unchanged from the previous review and still hold at this SHA (merge only, failure handling and exit code, pre-refresh_from and no-ex_date rows warned not added, reworded duplicate guard, missing-from-fetch warns only, never creates a file and --symbols needs --refresh-from, audit script read-only exit 0). Conventions: Loguru, paths via config, no deletion (source grep test), no new dependency, no network. No pre-registered values touched. No hand calculation requested. Full invariants not re-run (LEAD pre-commit; TESTER).

## Previous review (241d9c7): APPROVED; MINOR 1 print() (fixed), MINOR 2 same-fetch duplicates (fixed), MINOR 3 re-sort (accepted), MINOR 4 main() repair (accepted).
