Task: R20-8
Role: DEV-B
Branch: row20/breadth-compare (from main bdb9ee5)
Head SHA: d80327c
Result: READY
Date: 2026-11-12 (Round 1)

## Commands run
- python -m pytest tests/test_compare_breadth.py -q -> 15 passed. Before the script existed: collection ImportError.
- Pre-commit hook on both commits (95ad3d7, 7df04ab): tests/invariants 825 passed.
- Self-comparison, read only, both --old and --new = the kept old file (universe_breadth_before_row20.parquet): "HISTORY DIFFERENCES: 0", same 7935, added 0, removed 0, changed 0, old last date 2026-09-30, old last non-missing date 2026-09-29, exit 0. Output: LYNX-team\out\R20-8\self_compare.md (+ .csv, header only).
- Same run with the default --new (config.BREADTH_FEATURES_DIR/universe_breadth.parquet, i.e. the live file as it is today): also 0 differences, so the live file is still identical to the kept old one (no rebuild has happened yet). Output: out\R20-8\default_new_compare.md.

## Tests (tests/test_compare_breadth.py)
T1 identical -> 0, exit 0; T2 extension past the old last date plus the old last (missing) row gaining a value -> exit 0, both listed on-or-after; T3 one value changed two years before... (a date before the old last date) -> exit 1, old -> new shown; T4 date added before the old last date -> exit 1 (and one added after it -> exit 0); T5 removed date -> exit 1 (removed old last date itself -> exit 0); T6 NaN==NaN (also with a NaN row before the old last date), NaN->value changed, flag flip alone changed; T7 1e-12 difference is changed (exit 1) but counted 0 as > 1e-9; T8 duplicate date in old or new -> exit 2, nothing written; T9 writes only --out and its CSV (bytes and mtimes of everything else unchanged); plus report content (old last date, old last non-missing date, counts split before/after, by-year counts), datetime units ms vs us, source conventions.

## Mutation proofs (each applied, run, restored with git checkout, git status clean)
- M1 tolerance (np.isclose atol 1e-9) -> test_t7_tiny_float_difference_is_changed_but_not_counted_as_material fails (and the no-isclose source test).
- M2 <= old last date in the STOP rule -> test_t2 (extension/old last row), test_removed_old_last_date_is_not_a_history_difference and the report test fail.
- M3 ignore added dates -> test_t4_added_date_before_old_last_date_stops (and the after variant, test_t2) fail.
- M4 NaN != NaN -> test_t6_nan_equals_nan, test_t1_identical_files and test_t4_added_date_after... fail. (First version of T6 only had the NaN on the old last date, so M4 did not trip it; T6 strengthened in 7df04ab.)

## Command for LEAD (after the rebuild)
python -m scripts.compare_breadth --old C:\Users\chris\PycharmProjects\LYNX_V1\logs\history_guard\pre_rebuild\universe_breadth_before_row20.parquet
Defaults: --new = the breadth output path, --out = logs\row20_breadth_compare.md plus the CSV beside it. Exit 0 = no history difference; 1 = STOP (first report line "HISTORY DIFFERENCES: N (STOP)"); 2 = unreadable input or duplicate dates. About 1 s, small memory.

## Differences from the brief
- Report counts are given as "class: total (before the old last date: b, on or after it: a)"; the by-year section counts history differences only (dates before the old last date), the on-or-after dates are listed in full in their own section.
- Dates from both files are normalised to datetime64[ns] before comparing, so ms vs us units cannot create false differences.
- Exit 2 writes no report.
Nothing under data\ written; no rebuild run.

## Round 1 (DEV-B, 2026-11-12, from reports\R20-8-test.md, CHANGES REQUIRED)
Head 1f4e645 = 7df04ab + one commit. Result: READY.
Finding 1 (MEDIUM, gate failed open) fixed: read_breadth raises CompareError (exit 2, nothing written) when any row has a missing (NaT) date, in either file; a NaT row can no longer hide from the STOP rule.
Finding 2 (LOW) fixed: an old file with no rows is CompareError (exit 2): a gate must not pass on nothing. An empty NEW file is left as it was: every old date is "removed", so it stops (exit 1); a test now pins that.
Tests first: 4 new tests (NaT in new, NaT in old, empty old, empty new = STOP); 3 failed on 7df04ab, all pass now.
Commands: python -m pytest tests/test_compare_breadth.py -q -> 19 passed. Tester's tests/test_R20-8_tester.py from tester/R20-8 b8289f6 (copy in my scratchpad) -> 9 passed, including test_nat_date_row_in_new_file_does_not_hide_from_the_stop_rule and test_empty_old_file_is_not_a_silent_pass. Pre-commit hook: tests/invariants 825 passed.
Mutation proofs (applied, run, restored, git status clean): drop the NaT check -> the two NaT tests fail; drop the empty-old check -> the empty-old test fails.
Differences from the brief: none (exit code 2 for both, consistent with unreadable input). Command for LEAD unchanged. Nothing under data\ written.

## Main merged (DEV-B, 2026-11-12)
Merged main (3d02c5b, R20-7) into the branch as d80327c: merge commit only, no conflicts, no file overlap with the two R20-8 files (scripts/compare_breadth.py, tests/test_compare_breadth.py unchanged; the fix commit is still 1f4e645). python -m pytest tests/test_compare_breadth.py -q -> 19 passed. Result: READY at head d80327c ("merge of main only").
