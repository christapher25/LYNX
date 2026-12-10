APPROVED

Task: R21-5
Role: TESTER
Branch: row21/m3-datafix-rerun (tested detached at 8e92af0); tester tests on tester/R21-5-r2
Head SHA: 8e92af0
Tester branch SHA: 6e7d530 (one commit on 8e92af0: tests/test_R21-5_tester.py only, the two strict xfail markers removed + 5 round-1 tests). Supersedes tester/R21-5 (ea34fc4, on 7ebdc52).
Result: APPROVED
Date: 2026-12-08

## Round 1 findings from 7ebdc52: status at 8e92af0
1. (was MEDIUM) Isolated run reading m1/liquidity_rank_* through run_m1b's own M1_DIR: FIXED (route_inputs sets run_m1b.M1_DIR for an isolated route, and restores data/processed/m1 for an untagged one). My test_isolated_liquidity_rank_never_falls_back_to_shared_m1 now passes without its marker; test_untagged_liquidity_rank_fallback_still_works still passes, so the untagged fallback is unchanged.
2. (was LOW) --data-end not in the cache keys: FIXED for an isolated run. Label chunks go to `..._hold_<fp>_end<date>/`, and scored and fold-report files are `b1hold_h<H>_end<date>`. The skip check, run_cell, load_b1_scores and report() all use the same stem. test_changing_the_cap_within_a_tag_does_not_reuse_chunks passes without its marker. Untagged and mechanics names are unchanged (pinned by my test and the dev's).
3. (wording) Part B headline: FIXED in R21-5-dev.md ("whole window 22 ...; judged window 18 (M2 13, M3 5)"), which matches my real-data run.
4. (info) The datafix header now names the other data changes and that terminal values are not capped (LEAD items 4 and 6); both are pinned by the dev's tests.

## New findings
None.
- Info: a nested capped_bars restores the outer cap (tested).
- Info: an isolated label directory without an active cap has no suffix, a different directory from the capped one. Every isolated stage that builds labels runs inside capped_bars, so this happens only for `--tune` of a non-datafix isolated tag. That case is not a datafix job, and the tune output name is not cap-keyed either. No action.

## Commands and results
- `git switch -c tester/R21-5-r2 8e92af0`, my test file taken from ea34fc4: no other tracked changes. Free RAM 5.61 GB.
- `python -m pytest tests/invariants -q` at 8e92af0 → `825 passed, 1914 warnings in 86.74s (0:01:26)`. The pre-commit hook on 6e7d530: 825 passed.
- With the markers removed: `tests/test_R21-5_tester.py` → 32 passed, then 37 passed with the round-1 tests.
- Flakiness, 3 runs of `tests/test_R21-5_tester.py tests/test_run_m3_datafix.py tests/test_count_row21_affected_trades.py tests/test_m3_invariants.py tests/test_m3_toy.py -q` → `156 passed` each time (30.82s, 28.20s, 27.80s).
- Branch contains main (2abbf74). `git diff --stat main...8e92af0`: only scripts/count_row21_affected_trades.py, scripts/run_m3.py and their two test files.
- Part B code is unchanged since 7ebdc52, so the real-data result in my earlier report still holds: whole window 22, judged 18, held 0, every gated arm 0, and a 4-cell independent recount matched.

## Tests added this round (5) and round-1 mutants killed
Mutants were applied to a scratch copy (git archive of 8e92af0) and run against my file plus tests/test_run_m3_datafix.py. Restored copy: 65 passed.
- r1 cap suffix also on mechanics names → test_r1_mechanics_and_untagged_names_never_carry_the_cap (+ the dev's untagged-key test)
- r2 cap not restored after the capped_bars block → test_r1_nested_caps_restore_the_outer_cap, test_r1_isolated_label_dir_without_an_active_cap_differs_from_one_with_it (+2 dev)
- r3 suffix from the raw value (a Timestamp gives "2026-09-30 00:00:00") → test_r1_cap_suffix_is_the_same_for_a_string_and_a_timestamp and 7 others
- r4 run_m1b.M1_DIR not redirected → test_isolated_liquidity_rank_never_falls_back_to_shared_m1 (+ dev)
- r5 label dir ignores the cap → test_changing_the_cap_within_a_tag_does_not_reuse_chunks (+2)
- r6 load_b1_scores reads the unkeyed file → the dev's test_r1_cell_reads_the_scored_file_of_its_own_cap. My test_r1_leak_flagged_scores_are_never_loaded passes under r6 too, because both names are absent. It checks that a `scored_LEAKFLAGGED_..._end<date>` file is never loaded.
- The round-0 mutants m1-m10 and b1-b8 from my 7ebdc52 report still apply: the code they target is unchanged, apart from the cap bookkeeping now covered by r2/r3.

## For LEAD
Merge tester/R21-5-r2 (6e7d530) with the task, not tester/R21-5 (it still carries the two markers, which would now XPASS-fail).
