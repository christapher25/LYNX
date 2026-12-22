Task: R27-P1
Role: DEV-B
Branch: r27/prism-p1
Head SHA: b1b0482
Result: READY
Date: 2026-12-15

## Commits
3597649 pipeline, lineage, tests; b1b0482 gap-threshold test. Base main 8663f5e (no rebase needed). Pre-commit ran the full invariants suite: 918 passed, 1 skipped (first commit).

## Commands and results
- python -m pytest tests/invariants/test_prism_pipeline.py tests/test_prism_real_calendar.py -q: 32 passed (31 invariant + the 12-cutoff real-calendar test, which ran here).
- python -I scripts/prism_corpus_check.py --limit 50 (SIGNALFORGE_OHLCV_DIR unset, so US skipped with the clear error): nse 50 series, 105,495 rows, 16,340 windows; indices (all 37, limit applies to names) 103,352 rows, 16,352 windows. Fold counts nse 2015..2027: 6119 6754 7419 8099 8776 9496 10243 10955 11741 12729 13621 14754. Indices: 160 256 354 1652 3122 4654 6283 7854 9452 11022 12620 14219. Cutoffs printed equal PRISM_PREREG section 3's 12 dates.
- Peak working set of the --limit 50 run: 166 MiB.

## Tests added (tests/invariants/test_prism_pipeline.py, synthetic, no data/.env)
Cutoff boundary (last date == cutoff refused); cutoff_for rule; 2027 uses 2026 cutoff; 31-day gap splits, 30 does not (series and segments); stride 5 from segment start, no window spans a gap; first row and row after gap give no input; window count = (n-250)//5+1; NaN price excludes windows, never filled; non-positive price NaN; missing/zero volume flagged, held at 0, only there; flagged volume out of loss mask; window with no volume day flagged whole (also when only masked days have volume); normalisation ignores later rows, scale invariant, masked raw values leave visible inputs unchanged, clip to +-5, no-mask case; mask exactly 20 of 50 and redrawn; replay no newer than previous cutoff, deterministic, without replacement; SIGNALFORGE_OHLCV_DIR error names the variable; no machine path in prism/; N14: clean chain, manifest fields, ancestor cutoff later than descendant, cutoff after embargo (59 vs 60 sessions), changed weights, changed ancestor manifest, missing ancestor, window end on/after cutoff.
tests/test_prism_real_calendar.py: the 12 cutoffs vs the table on the real bhavcopy calendar (skips if bhavcopy absent).

## Mutation proofs (committed first; restored with git checkout -- prism, tree clean after each)
| Mutant | Killed by |
|---|---|
| <= instead of < at cutoff | test_window_ending_on_the_cutoff_is_refused_and_the_day_before_is_kept |
| stats over all 50 patches | test_missing_volume_is_left_out_of_the_loss_mask_and_never_read_as_real_zero |
| volume 0 treated as real | test_zero_or_nan_volume_is_flagged_and_held_at_zero_and_nothing_else_is |
| replay from all windows (not previous cutoff) | test_replay_has_no_window_newer_than_the_previous_cutoff_and_is_deterministic |
| verifier skips parent hash | test_a_changed_ancestor_manifest_breaks_the_chain |
| gap threshold 31 (in windows.py AND corpus.py) | test_a_31_day_gap_splits_and_a_30_day_gap_does_not, test_segments_split_on_exactly_more_than_30_days and 2 more. Mutating windows.py alone survived the first version because corpus.py also drops the row after a gap; I added the segments test and re-ran |
| no clip | test_output_is_clipped_to_plus_minus_5 |

## Stride anchor (item 2)
Prereg 1.2 says a series is split at a >30-day gap, so each segment is a new series and the anchor is the segment's start. Input rows start at a segment's 2nd raw row (needs a prior close); the first window ends at input-row index 249 of the segment (251 closes), then every 5. Equals the section 2 formula (n-250)//5+1 per series. No NOTE needed.

## Differences from the brief
1. verify_chain(manifest_path, fold_test_start, sessions, embargo_sessions=60): needs the session calendar to convert 60 sessions; the brief's signature had none. I did not guess a calendar-day approximation.
2. verify_chain also checks max window end fed is strictly before the cutoff.
3. Std is population std (ddof=0); the prereg does not say.
4. Index loader: --limit N takes the first N of the 37 names.
5. Gap rule applied in corpus.build_series too (row after a gap has no previous close in its segment, so no input row).

## For LEAD
- Add to tests/invariants/ci_expected_skips.txt (not my path): tests/test_prism_real_calendar.py::test_the_12_fold_cutoffs_equal_the_prereg_table | equity bhavcopy not present. (Only if ci_equivalent flags it; in a clean clone it skips.)
- NOTE-DEV-B-20261215-1330.md: 9 index series have NaN open/high/low rows, so index windows are below section 3's counts by more than the gap rule (e.g. fold 2018: 1,652 vs 1,987).
- Real-data run (LEAD, main checkout, SIGNALFORGE_OHLCV_DIR set): python scripts/prism_corpus_check.py (full; index-only, writes nothing; runtime not measured, loads all NSE files and 3,658 index files). Passing check: counts at or just below section 3 for NSE/US; index shortfall explained by the NOTE.
- Never touched data/, no torch, no new dependency.
