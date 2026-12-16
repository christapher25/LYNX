APPROVED

Task: R21-6
Role: TESTER
Branch: row21/followups (tested at f7f7e54); tester tests on tester/R21-6
Head SHA: f7f7e54
Tester branch SHA: 59d06c5 (one commit on f7f7e54: tests/test_R21-6_tester.py new; the strict xfail markers removed from tests/test_R20-12_tester.py and tests/test_R21-3_tester.py; staged by explicit path)
Result: APPROVED
Date: 2026-12-08

## Findings
None blocking, none new.
- Info: a vanished symbol is never retried in a later round. It leaves the failed list after the round it vanished in, so retrying it was never possible; mutant s2 is equivalent.
- Info: a symbol name that is a Windows device name (CON, NUL ...) passes `_plain_stem`. NSE has no such symbol, and the approved file is built from stored file names. No action.

## My two earlier xfails
- tests/test_R20-12_tester.py::test_file_removed_before_retry_is_not_counted_recovered: marker removed, passes.
- tests/test_R21-3_tester.py::test_symbol_with_path_separator_is_refused: marker removed, passes.
Both files now have no xfail. Before removal both showed XPASS(strict) → FAILED at f7f7e54, as the dev said.

## Commands and results
- `git switch --detach f7f7e54`: no tracked changes. The branch is from main 17e3f27; main has since moved to 068d1f6 (APP-1 only), with no overlap with these files.
- Invariants: the pre-commit hook on 59d06c5 (f7f7e54 + test files outside tests/invariants) → `825 passed, 1914 warnings in 85.44s`. 825 rather than 841 because this branch predates the APP-1 invariant.
- Brief's passing check plus the tester files: `tests/test_ingest_corporate_actions.py tests/test_apply_corp_action_reparse.py tests/test_paper_log.py tests/test_paper_log_toy.py tests/test_run_paper_log_backfill.py tests/test_apply_corp_action_correction.py tests/test_R20-6_tester.py` → 222 passed.
- Item 2 on real data, read-only: `apply --dry-run` with the new type check, against my 297-entry approved file (built from the official proposal, sha256 544381d4…). Result: 288 applied, 0 failed, 297 entries, held 44. The stricter null-type check does not fail any real symbol. 0 corporate-action files are newer than that approved file, so the inputs are unchanged since it was built. The summary went to my scratchpad.
- Item 3, read-only, no paper-log path touched: `universe_prices_end` on real data gives 2026-11-09 for T = 2026-11-06, 2026-11-11 and 2026-12-04. So T = 2026-12-04 would now be refused cleanly ("adjusted prices end 2026-11-09, before ...") instead of crashing, which matches the 11-16 to 12-07 crashes. Took about 4.7 s.
- The paper-log tests use tmp_path only (the dev's `_Main` harness, which I reuse). data\processed\paper_log was never read or written.

## Tests added (tests/test_R21-6_tester.py, 23) and the mutant each killed
Mutants were applied to a scratch copy (git archive of f7f7e54), run, and restored. The restored copy gives 23 passed.
- s1 recovered computed again as first-pass-failed minus failed → test_one_recovered_one_vanished_are_kept_apart_and_vanished_is_not_retried_again
- s2 vanished symbols put back into the next round: SURVIVED, equivalent (see Findings)
- s3 colon allowed in a symbol → test_more_non_stems_are_refused[AAA:B]
- s4 any non-null type accepted for a numeric null-typed column → test_numeric_field_written_as_int_is_refused
- s5 large_string refused for text → test_float32_and_large_string_are_accepted
- s6 any recorded decision date excuses T → test_a_different_recorded_date_does_not_excuse_t
- s7 an empty adjusted file counted as current → test_an_empty_adjusted_file_does_not_hide_staleness
- Also passing, no dedicated mutant:
  - recovered only in the last round
  - a vanished symbol keeps exit 0 through cli
  - more refused names: UNC path, `C:`, `AAA/`, `./AAA`, `sub/../AAA`
  - accepted stems: `..AAA`, `AAA..`, `M&M`, `ÄBC`, `A.B`
  - text written as a number is refused
  - prices past T are current
  - prices ending one day before T are refused before ensure_model
  - --check with stale prices creates no log directory
- The dev's mutation proofs (a)-(d) are in R21-6-dev.md.

## Flakiness
The tester files plus the five task files, 3 runs: `223 passed` each time (11.24s, 10.94s, 9.96s).

## For LEAD
Merge tester/R21-6 (59d06c5) with the task. It carries the two marker removals, so main stays green after the merge.
