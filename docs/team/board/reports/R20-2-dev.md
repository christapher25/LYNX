Task: R20-2
Role: DEV-A
Branch: row20/guard-and-schema
Head SHA: 8cbe2db
Result: READY
Date: 2026-11-11

All four parts are on the branch: (a) a7f0a04, (c) dbe06a2, merge of main cafdf68 e0a8379, (b)+(d) 7b0b56c. No rebase used (merge only, per LEAD).

## Commands run
- python -m pytest tests/test_history_guard.py tests/test_ingest_corporate_actions.py -q -> 120 passed.
- Pre-commit invariants passed at each commit (825 at a7f0a04; the (b,d) commit hook completed with exit 0 after an earlier attempt was reaped for low memory and retried).
- Read-only dry check of the guard on the real snapshot (verify(src, only=["corporate_actions"], skip_db=True), nothing written): 0 failures, 8 ALLOWED "empty column changed stored type": BHAGYANGR, BLSE, BUILDPRO, CONCORDBIO, MOLDTECH, NATCOPHARM, OSWALAGRO, SUVIDHAA. Run at dbe06a2; guard code is unchanged since.

## Tests added (all in the two allowed test files)
Guard (21): test_a_* (9: T1 incl. old-format snapshot, all_null recorded for corporate_actions only, T2, T3 x2, T4 x2, fixture check), test_c_* (12: T5 x2, T6, T7 x6, CLI, float rounding, without-option).
Ingester (b): test_b_T9, T10, T11, T12. (d): test_d_T13 (4 threads, 12 requests, fake clock), T14 (single thread waits only the remainder), session creation goes through the limiter, no per-worker sleep left in ingest_symbol, time estimate = requests x delay.
Tests that failed before the code: guard 3 of 9 (a) and 11 of 12 (c); T9, T12, all of (d). T10 and T11 describe behaviour the old code already had (regression guards).

## Mutation proofs (apply, run, git checkout, tree clean after each)
- M1 drop condition (ii) of (a)3 -> test_a_T3_empty_column_that_now_holds_a_history_value_fails (+ test_mutant_corporate_action_history_changed).
- M2 apply (a) to every dataset (condition loosened AND all_null recorded everywhere; the condition alone is inert) -> test_a_T2_same_input_in_adjusted_and_features_still_fails (+ test_a_new_snapshot_records_all_null_for_corporate_actions_only).
- M3 skip the "exactly one row" check -> test_c_T7_entry_matching_two_rows_is_ambiguous.
- M4 grant adjusted exemption to null-factor symbols -> test_c_T5_dividend_only_symbol_gets_no_adjusted_exemption.
- M5 always take the merged frame's inferred schema (from_pandas without the stored schema) -> test_b_T9_typed_columns_keep_their_exact_stored_type and test_b_T12_uncastable_added_value_fails_the_symbol_and_leaves_the_file_untouched.
- M6 remove the limiter call from fetch_symbol_year -> test_d_T13_four_threads_never_start_two_requests_closer_than_request_delay.

## Differences from the brief
- (a)/(c): verify() takes expected= (dict from the new load_expected(path)); the CLI turns a malformed file into FAIL + exit 1. A symbol whose expected entries fail to match is not compared further (no duplicate noise). --expected-changes with --only that excludes corporate_actions is a FAIL. Report.kinds holds the three ALLOWED counts (printed at the end of verify).
- (b): the write goes through write_parquet_atomic via a small adapter object with .to_parquet(), so the existing atomic-write seam and its tests still apply. pa.Table.from_pandas(merged, schema, safe=True) does the field-by-field cast; a stored `null` field takes the added values' type only if an added row has a non-null value there. A column set/order mismatch with the stored schema also fails the symbol (file untouched).
- (d): RateLimiter holds its lock while waiting (threads queue). It also covers get_session()'s homepage GET (a request to NSE). It takes an extra on_start hook used only by tests. The optional tenacity backoff (sec finding 2) was NOT done.
- Merge commits and the commit hook: every commit runs the full invariant suite (~2.5 min).

## For LEAD
Passing check: python -m pytest tests/test_history_guard.py tests/test_ingest_corporate_actions.py -q (120 passed).
jobs.json line for history_guard_verify: python -m scripts.history_guard verify --skip-db --expected-changes <path to the expected-changes JSON>
No long job needed from this task. Do NOT run history_guard snapshot.

## Merge of main (DEV-A, 2026-11-11)
Head SHA: 8cbe2db. Result: READY. Merge of main only, no content change since 7b0b56c.
Command: git merge main (a10686b) on row20/guard-and-schema: clean, no conflict, no rebase. It brought in R20-3's and R20-5's files only (scripts/apply_corp_action_correction.py, tests/test_apply_corp_action_correction.py, tests/test_R20-3_tester.py, tests/test_R20-5_tester.py, and the R20-5 changes). Tree clean.
Tests: python -m pytest tests/test_history_guard.py tests/test_ingest_corporate_actions.py tests/test_apply_corp_action_correction.py tests/test_R20-3_tester.py tests/test_R20-1_tester.py -q -> 164 passed. No R20-3 test failed because of the rate limiter.
Does the correction script go through the limiter? Yes, from reading scripts/apply_corp_action_correction.py: it calls ing.ingest_symbol(session, ...) (line 125), which calls ing.fetch_symbol_year, which calls _rate_limit() before session.get; and ing.get_session() (line 180), which calls _rate_limit() before the homepage GET. Both resolve through the module attributes at call time, so the process-wide limiter (REQUEST_DELAY 0.6 s between request starts) applies. The script writes through its own _typed_table / _write_table_atomic (R20-3's code), not through refresh_symbol; I did not review or change it.
Merge commits did not run the pre-commit hook; TESTER runs the invariant suite.
