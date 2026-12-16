Task: R27-P1
Role: TESTER
Branch: tester/R27-P1 (from r27/prism-p1)
Head SHA: b1b0482 (tested). Tester branch SHA: 0351b3e (b1b0482 + tests/test_R27-P1_tester.py), nothing pushed.
Result: APPROVED
Date: 2026-12-15

APPROVED at b1b0482: every brief test and mutant reproduces, and nothing I found is reachable by the current design. Three LOW defects in not-yet-used code paths (training and the verifier's first real use) are pinned as strict xfail; DEV-B should fix them before R27-P2 uses them.

## Findings
1. LOW, prism/normalise.py:29-34: `normalise_window` with every patch masked (mask all True) takes the mean/std of an empty slice and returns NaN (RuntimeWarning "Mean of empty slice"). `draw_mask` always leaves 30 unmasked, so it is unreachable today. Fix: raise ValueError when `unm` is all False. Test: test_all_patches_masked_gives_finite_output (xfail strict).
2. LOW, prism/lineage.py:68-93: a manifest that parses but lacks `weights_file`, `weights_sha256`, `parent_manifest` or `parent_manifest_sha256` raises KeyError, not LineageError (only cutoff and max_window_end are inside the try). A caller catching LineageError for "chain is bad" would crash instead. Fix: read all keys inside the try, or catch KeyError around the loop body. Tests: test_a_manifest_missing_a_field_raises_lineage_error_not_keyerror, test_a_manifest_missing_the_parent_key_raises_lineage_error (xfail strict).
3. LOW, prism/lineage.py:70: `weights_file` is joined as `path.parent / rec["weights_file"]`, so an absolute path or `../x` is accepted and hashed. A manifest can therefore vouch for a file outside its folder. Fix: require `Path(weights_file).name == weights_file`. Same for `parent_manifest`, which is deliberately relative (write_manifest uses relpath), so only reject absolute there. Test: test_a_weights_file_pointing_outside_the_manifest_folder_is_refused (xfail strict).
4. INFO, prism/corpus.py:build_series: duplicate dates are kept as separate input rows (no dedup, diff=0 is not a gap). The loaders sort but do not dedupe; a duplicated bhavcopy day would feed a window with a repeated day. Pinned by test_duplicate_dates_do_not_create_a_gap_or_crash_and_are_not_silently_deduplicated. Real-data check by LEAD: count duplicate (series, date) pairs.
5. INFO, prism/corpus.py:77: values are stored float16; log1p(volume) near 15 has resolution about 0.008 and returns about 5e-4. Matches the stated design; LEAD should confirm prereg 1.2 allows it.
6. INFO: the worktree has an untracked catboost_info/ directory (not ours, not ignored). `git status` is therefore not literally clean; no tracked changes.

## Commands and results (detached at b1b0482, RAM free 7.7 GB)
- python -m pytest tests/invariants -q: 919 passed, 1 skipped, in 163 s (warnings only: numpy stddev).
- python -m pytest tests/invariants/test_prism_pipeline.py tests/test_prism_real_calendar.py -q: 32 passed.
- python -I scripts/prism_corpus_check.py --limit 50: identical to the DEV report (nse 50 series, 105,495 rows, 16,340 windows; indices 37, 103,352 rows, 16,352 windows; 12 cutoffs equal PRISM_PREREG section 3; US skipped with the named-variable error); peak 166 MiB. Read-only, nothing written under data\.
- Tester file, three runs: 21 passed, 4 xfailed each time (no flakiness). Pre-commit invariant suite passed on my commit.

## Tests added (tests/test_R27-P1_tester.py, 25 tests) and mutants killed (scratch edit of prism/, restored with git checkout, tree clean after each)
| Mutant | Killed by |
|---|---|
| NaN-window prefix sum off by one (`csum[e - WINDOW]`) | test_nan_on_the_first_row_of_a_window_excludes_it_and_the_row_before_does_not |
| `cutoff >= limit` in verify_chain | test_embargo_boundary_cutoff_equal_to_the_limit_passes_and_one_day_later_fails |
| `max_end > cutoff` instead of `not max_end < cutoff` | test_equal_cutoffs_in_a_chain_pass_and_max_window_end_equal_to_cutoff_fails |
| volume `<= 0` weakened to `== 0` | test_negative_volume_is_flagged_like_zero |
| replay `replace=True` | test_replay_frac_zero_and_one_and_other_seed_differs |
| calendar-too-short check removed | test_a_test_start_too_early_for_the_calendar_is_refused |
Other edge tests (all pass): empty and one-row series; exactly 250 vs 249 input rows; infinite price becomes NaN; empty index through eligible and replay; replay frac 0 and 1; cutoff_for with fewer than 60 sessions; constant prices (std floor); wrong window and mask shapes refused; input window not modified; float16 in, float32 out; flagged rows are 0 and keep the flag; draw_mask deterministic per seed; equal ancestor and descendant cutoffs pass; corrupt manifest JSON and a chain loop raise LineageError; input_files_hash ignores order and tracks content.

## For LEAD
- Merge tester/R27-P1 (0351b3e) with the task if wanted; the 4 xfail tests become hard failures once DEV fixes findings 1-3, at which point the xfail marks should be removed.
- Real-data run per the DEV report (full prism_corpus_check) remains yours.
