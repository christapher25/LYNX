APPROVED
Task: R20-3
Role: VERIFIER
Branch: row20/precutoff-correction
Head SHA: 41cb950
Result: APPROVED
Date: 2026-11-11

Supersedes the review of 317fe61 (APPROVED, 3 MINOR; kept below). 41cb950 = 317fe61 + one Round 1 commit; diff touches only scripts/apply_corp_action_correction.py (1 line) and tests/test_apply_corp_action_correction.py (+19). Tests re-run in LYNX_V1-verify: 23 passed in 1.7 s (no network).

## Round 1 check
- Previous MINOR 2 (pandas metadata lost on write): FIXED. `_typed_table` now ends `.replace_schema_metadata(stored.metadata)`. test_round1_pandas_metadata_and_dtypes_are_kept (3 cases: dividend, dividend+bonus, bonus only) asserts b"pandas" in the schema metadata before and after, and that every column's pandas dtype is unchanged except null-typed columns that gained a value; without the call the metadata assertion fails, as the author reports (3 failed on 317fe61).
- MINOR 1 (two dividends same day stays failed) and MINOR 3 (no marker file): kept by LEAD decision.
- No new findings. All other behaviour and checks below are unchanged at this SHA.

## Previous review (317fe61), full text
Task: R20-3
Role: VERIFIER
Branch: row20/precutoff-correction
Head SHA: 317fe61
Result: APPROVED
Date: 2026-11-10

No BLOCKING findings. git diff main...317fe61 = exactly the 3 allowed files (script, tests, corrections JSON); the ingester is not edited. Tests re-run in LYNX_V1-verify: 20 passed in 1.1 s (no network). I did not run the script against real data or NSE.

## Findings
1. MINOR (brief step 3): approved dividend entries carry no amount, and a dividend's key is (ex_date, action_type, null). If NSE lists two different dividends for one symbol on one ex_date, `fetched_sem` has 2 matches and the symbol is marked failed (scripts/apply_corp_action_correction.py, `len(matches) != 1`). That is the briefed, safe behaviour (never guess), but LEAD's real run may report such a symbol as failed; the fix is then an owner-approved list entry with the amount, not a code change.
2. MINOR (brief step 5): `_write_table_atomic` writes `pq.write_table` of a table built with `Table.from_arrays(...)` so the file loses the pandas metadata block that `write_parquet_atomic` writes. `pd.read_parquet` still reads it and the dtypes were tested (T9), but the file bytes/metadata differ from other files in the directory. Fix if it matters: carry `stored.metadata` onto the new table (`table.replace_schema_metadata(stored.metadata)`).
3. MINOR (brief step 8): in a non-dry run the summary JSON is written even when entries failed (good), but a failed run leaves no marker file other than the exit code 1 and that JSON. No action.

## Checks that passed
- Step 1: `load_approved` rejects non-object/empty list, malformed dates, non-number/bool/non-finite factors, empty symbol/type, ex_date after `history_cutoff`, duplicates; main returns 2 before `get_session`/any fetch (T7 parametrized plus not-JSON case assert fetch never called).
- Step 2: path comes from `ing.OUTPUT_DIR` (read at run time), symbol without file -> failed and nothing created (T6); fetch via `ing.ingest_symbol(..., raise_on_fetch_error=True)` for the min..max years of that symbol's entries.
- Step 3: match on (ex_date, type, factor rounded 12, null matches null); exactly one fetched row required; present-detection by (symbol, ex_date, raw_subject) or non-null semantic key; zero or >1 matches -> failed (T4 both cases, untouched file asserted).
- Step 4: only approved rows are appended; other fetched rows only counted as ignored (T2).
- Step 5: stored schema kept (non-null type cast; null-typed column takes a value only when merged column has one; stays null-typed otherwise), stable sort by ex_date, atomic tmp + os.replace with tmp cleanup (T1, T9 x2).
- Step 6: failed read/fetch/write leaves the file untouched; all of that symbol's would-add entries are reported failed; other symbols continue (T5 x2). All-or-nothing per symbol on any entry failure (disclosed deviation, consistent with T4).
- Step 7: --dry-run writes no data and no summary (T8).
- Step 8: exit 0 only if failed == 0 and added + present == approved; Loguru summary lists every added row; JSON summary under config LOG_DIR/corrections.
- Step 9: Loguru only; no new dependency; nothing deleted except its own tmp file (test_no_network_or_literal_data_path_in_source).
- Committed JSON: byte-identical (cmp) to out\R20-3\approved_precutoff_actions.json; I counted 113 entries, 112 dividend + 1 bonus (AASTHA 2026-09-28 factor 0.5), 113 distinct symbols, ex_dates 2026-07-07..2026-09-28, history_cutoff 2026-09-29 (T10 asserts the same).
- Mutation proofs M1-M4 reported by the author each map to a test I read (T2, T3, T4, T5) that would fail under the mutation.
- Pre-registered values/leakage: not applicable (data-correction script, no model inputs); no zero-fill (null factors stay null).
- Not re-run: tests/invariants (825 at the author's pre-commit; TESTER).
