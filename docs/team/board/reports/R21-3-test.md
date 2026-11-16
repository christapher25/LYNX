APPROVED

Task: R21-3
Role: TESTER
Branch: row21/apply-reparse (tested detached at f04da58); tester tests on tester/R21-3
Head SHA: f04da58
Tester branch SHA: 6aa210b (one commit on f04da58: tests/test_R21-3_tester.py only)
Result: APPROVED
Date: 2026-11-16

## Findings (none blocking; the approved file is machine-built by build-approved from real stored symbols)
1. Low. scripts/apply_corp_action_reparse.py:148 (load_approved) accepts any non-empty `symbol`, and :253 opens `actions_dir / f"{symbol}.parquet"`. A hand-edited approved file with `symbol: "../OUT"` rewrites `OUT.parquet` one level above the actions dir, if that file has a row at the old values (exit 0, file changed). Minimal fix: in load_approved, refuse a symbol where `Path(symbol).name != symbol` (or one that does not match the stored-file naming pattern), with exit 2. The fix is pinned by `test_symbol_with_path_separator_is_refused`, which is xfail(strict=True) now and will XPASS→fail once fixed, so it must be un-marked with the fix.
2. Low (defence in depth). scripts/apply_corp_action_reparse.py:185-190 (_check_written): for a column stored null-typed (most real files: adjustment_factor, ratio_*, face_value_* are often `null`; see the survey below), any written type is accepted, and the cell comparison uses `_same`, which falls back to `float()`, so `"0.5"` equals `0.5`. A regression that writes the values as strings passes the in-code check and is caught only by the tests (mutant m1 below). Minimal fix: when the stored type is null, require the written type to be floating for the numeric FIELDS and string for action_type and parse_confidence. Alternatively, compare `type(g[f])` with `type(want[f])` for non-null cells.
3. Info, no action. `_date_str`'s null guard is cosmetic: without it `pd.Timestamp(NaT).date()` gives NaT, which becomes "NaT" and never matches a YYYY-MM-DD key (the first m5 mutant survived for this reason, so it was replaced, see below).

## Commands and results
- `git switch --detach f04da58`: no tracked changes (only the usual untracked data junction, caches, .env). Free RAM 7.84 GB.
- `python -m pytest tests/invariants -q` → `825 passed, 1914 warnings in 199.08s (0:03:19)`
- `python -m pytest tests/test_apply_corp_action_reparse.py tests/test_propose_corp_action_reparse.py tests/test_apply_corp_action_correction.py -q` → `92 passed in 7.58s`
- Passing check, real data, read-only (outputs in my scratchpad, outside the repo; proposal = main checkout logs/row21/proposed_changes.json, --sha256 544381d4…109ef):
  - build-approved --expect-count 297 → exit 0: 297 approved in 288 symbols, gain 293 / lose 4, 2 dated after 2026-09-29; held 44 (no_price 43, inconsistent 1). 0 entries with a factor of 0 in old or new.
  - second build-approved → byte-identical file.
  - apply --dry-run → exit 0: symbols 288, applied 288, already_applied 0, failed 0; entries 297 applied; by kind gain 293, lose 4; held_not_applied 44; dry_run true.
  - mtime+size snapshot of all 3,132 files in data/raw/corporate_actions before and after: 0 changed, 0 new, 0 gone. `git status --untracked-files=no` clean.
- Schema survey (read-only, first 400 stored files): null-typed parsed columns are the common case (e.g. 115 files with adjustment_factor, ratio_*, face_value_*, dividend_percent all `null`). The fixtures already model this; my first test checks the pandas readback of it.

## Tests added (tests/test_R21-3_tester.py, 7 + 1 xfail) and the mutant each killed
Mutants were applied to a scratch copy (git archive of HEAD), run, and restored. The restored copy gives 7 passed, 1 xfailed.
- test_pandas_readback_after_gain_into_null_typed_column: after a gain into null-typed columns, pd.read_parquet gives float columns with NaN for the untouched row and the new values for the changed one; ratio_new stays all-null. Killed m1 (values written as str: 5 failed; the in-code check did NOT stop it, see finding 2).
- test_interrupted_run_resumes: a run that finished AAA only, then the full file → AAA already_applied, BBB applied, exit 0. Killed m2 (`already_applied` branch removed).
- test_one_symbol_with_one_applied_and_one_already_applied_entry: two entries in one symbol, one already new → status applied, applied 1, already_applied 1, factors [None, 0.5, 0.2]. Killed m3 (status prefers already_applied).
- test_unicode_subject_round_trips_through_build_and_apply: a subject with an en dash and ₹ is written unescaped and still matches on apply (a field-only change: factor None→None, dividend NaN→2.0). Killed m4 (approved file read as latin-1).
- test_row_with_missing_ex_date_is_left_untouched: a stored row with NaT ex_date beside the target is kept unchanged and the apply succeeds. Killed m5 (undated rows dropped before matching). The first m5 (null guard removed in _date_str) survived; see finding 3.
- test_empty_stored_file_fails_only_that_symbol: a 0-row BBB file fails with "0 stored rows match", the file stays byte-identical, and AAA is still applied, exit 1. Killed m6 (row check only for >1).
- test_subject_differing_only_in_whitespace_is_not_matched: a trailing space on the stored subject → symbol failed, file byte-identical. Killed m7 (subjects compared after strip).
- test_symbol_with_path_separator_is_refused: xfail(strict) for finding 1 (fails on f04da58 as expected).

## Flakiness
`pytest tests/test_R21-3_tester.py tests/test_apply_corp_action_reparse.py -q` run 3 times: `32 passed, 1 xfailed` each time (4.78s, 4.90s, 4.92s).
The pre-commit hook on 6aa210b ran the invariant suite: 825 passed.

## For LEAD
Merge tester/R21-3 (6aa210b) with the task. If finding 1 is fixed, remove the xfail marker in the same commit.
