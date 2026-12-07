Task: R20-3
Role: DEV-B
Branch: row20/precutoff-correction (e59d08d + merge of main cafdf68, merge not rebase per BOARD)
Head SHA: 41cb950
Result: READY
Date: 2026-11-10

R20-1 is merged (main cafdf68). I merged main into the branch (317fe61, merge commit only, no conflicts) and re-ran the tests; READY.
Commands: python -m pytest tests/test_apply_corp_action_correction.py tests/test_ingest_corporate_actions.py -q -> 67 passed (20 of them R20-3). Invariants 825 passed at e59d08d (pre-commit hook); the merge added only main's already-reviewed files.

## Done
- Script scripts/apply_corp_action_correction.py, tests/test_apply_corp_action_correction.py (20 tests, all pass), docs/agent-team/corrections/2026-11-10_precutoff_corporate_actions.json (cmp-identical to out\R20-3\approved_precutoff_actions.json: 113 entries, 112 dividend + AASTHA bonus 0.5, 113 distinct symbols, no duplicates).
- Commit passed the pre-commit invariant suite (825 passed). No network call made, nothing written under data\ (tests use tmp_path and a faked ing.fetch_symbol_year).

## Mutation proofs (applied, run, restored with git checkout, git status clean)
- M1 (append every fetched row <= cutoff): test_t2_unapproved_fetched_rows_are_never_added fails (my mutation also broke T1, T3, T5-fetch, T9, being cruder than the brief's).
- M2 (no already-present check): test_t3_rerun_is_a_noop fails.
- M3 (zero fetched rows treated as ok): test_t4_entry_not_fetched_fails_and_file_untouched fails.
- M4 (write before checking failures): test_t5_write_error_fails_symbol fails.

## Differences from the brief (so far)
- Own private _write_table_atomic (tmp + os.replace, Arrow table) instead of write_parquet_atomic, which takes a DataFrame and cannot keep the stored null-typed Arrow columns.
- If any entry of a symbol fails, that symbol's file is left untouched even if other entries would have matched (brief T4); its would-add entries are reported failed.
- ex_date ON the cutoff is accepted; only after history_cutoff is exit 2. history_cutoff is read from the approved JSON.
- --dry-run writes no files at all (no JSON summary either); the summary JSON goes to config.LOG_DIR/corrections otherwise.

## For LEAD's job (final form after the rebase)
python -m scripts.apply_corp_action_correction --approved docs/agent-team/corrections/2026-11-10_precutoff_corporate_actions.json
Runtime estimate: 113 symbols x 1 request (year 2026) x REQUEST_DELAY 0.6 s plus latency, roughly 2-5 minutes. Expected: added 113, failed 0, exit 0. Try --dry-run first (it does hit the network).

## Round-trip facts for LEAD
- Imports from data.ingest_corporate_actions: ingest_symbol, get_session, _semantic_key, OUTPUT_DIR (module attribute, read at run time), fetch via ingest_symbol(raise_on_fetch_error=True). Nothing in that file is edited.
- R20-2 (b) (stored schema in the ingester) and (d) (global rate limit) are not merged; this script keeps the schema itself and uses the ingester's REQUEST_DELAY. If R20-2(d) changes how fetches are paced, re-check the runtime estimate.
- Suggested order for LEAD's real run: --dry-run (hits NSE, writes nothing), then the real run, then adjust_prices, then history_guard_verify with --expected-changes. Expected: added 113, present 0, failed 0, exit 0.

## Round 1 (DEV-B, 2026-11-10)
Head 41cb950 = 317fe61 + one commit. Result: READY.
REQUIRED 1 (verifier 2) done: _typed_table now ends with .replace_schema_metadata(stored.metadata), so the corrected file keeps the stored pandas metadata block and reads back through pd.read_parquet with the same dtypes as before, except a null-typed column that gained a value.
Test first: test_round1_pandas_metadata_and_dtypes_are_kept (3 cases: dividend only, dividend + bonus, bonus only) asserts (a) b"pandas" is in pq.read_schema(path).metadata before and after, (b) every column's pandas dtype is unchanged except null-typed columns that gained a value. 3 failed on 317fe61, 23 passed after the fix.
Commands: python -m pytest tests/test_apply_corp_action_correction.py -q -> 23 passed. Pre-commit invariants: 825 passed.
Mutation proof: removing the replace_schema_metadata call = the state at 317fe61, where the 3 new cases fail.
NOT done by design: items 2 (two different dividends on one ex_date stay failed) and 3 (no marker file).
Differences from the brief: none. No network, nothing under data\ touched.
