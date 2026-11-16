Task: R21-3
Role: DEV-A
Branch: row21/apply-reparse
Head SHA: f04da58
Result: READY
Date: 2026-11-16

## Commits (on main d894e5c; main is an ancestor, so the rebase was a no-op)
- 5c16dff tests first (collection error without the module)
- 515a75d scripts/apply_corp_action_reparse.py; optional `verify` hook in `_write_table_atomic`
- f04da58 dry run tolerates a locked temp check file on cleanup (found on the real dry run, see below) + its test

## Commands and results
- `python -m pytest tests/test_apply_corp_action_reparse.py tests/test_propose_corp_action_reparse.py tests/test_apply_corp_action_correction.py -q` -> 92 passed (R20-3 tests still green).
- Pre-commit invariant suite on every commit: 825 passed.
- Real data, outputs in my scratchpad (outside the repo), against `C:\Users\chris\PycharmProjects\LYNX_V1\logs\row21\proposed_changes.json` (sha256 544381d4...109ef, checked):
  - `python -m scripts.apply_corp_action_reparse build-approved --proposal <that file> --sha256 544381d44a1689dc630cb79fd0e74650f26a65e27fe025849f1d4c30095109ef --expect-count 297 --out <scratchpad>\approved_real.json` -> exit 0: 297 approved in 288 symbols (gain 293, lose 4; 2 dated after 2026-09-29); held 44 (no_price 43, inconsistent 1).
  - `python -m scripts.apply_corp_action_reparse apply --approved <scratchpad>\approved_real.json --dry-run --summary <scratchpad>\apply_summary_real.json`:
    - first run (515a75d): exit 1: 286 applied, 2 failed (AUSTRAL, TIMETECHNO): `PermissionError [WinError 32]` when deleting the dry run's own check file in the system temp dir (`%TEMP%\tmp...\<SYM>.parquet`), not a data file. Fixed in f04da58 (see differences).
    - rerun (f04da58): exit 0: 288 symbols applied, 0 already_applied, 0 failed; 297 entries applied; by kind gain 293, lose 4; held_not_applied 44.
  - No file under data/ changed: mtimes of all 3,132 files in data/raw/corporate_actions were snapshotted before and after each dry run: 0 changed, 0 new. `git status --untracked-files=no` clean. (The data_refresh job was running at the same time; it touched none of these files during my runs.)

## Tests added (tests/test_apply_corp_action_reparse.py, 25)
build-approved: wrong sha, wrong count, stored factor differs from the proposal, re-parsed factor differs, no row / duplicate rows (all exit 2, nothing written); output content + held list; null stays null (no NaN, no 0); byte-identical rerun; selects on check_combined, not check; read-only on the actions dir.
apply: only listed fields of listed rows change (every other column by Arrow type and equality, untouched rows cell by cell); lose -> factor null, not 0; second run no-op with already_applied; value equal to neither fails the symbol, file byte-identical, other symbol still applied, exit 1; mix of old and new fails; duplicate rows fail; missing file fails; dry run leaves bytes and mtimes identical and no temp file; held never applied; invalid file (duplicate, in both lists, malformed, missing field) -> exit 2, nothing written, no summary; the in-code check keeps the original when the built table differs (record_date tampered via `_build_table`); dry run tolerates a locked temp check file.

## Mutation proofs (applied, run, restored with `git checkout -- scripts/apply_corp_action_reparse.py`; tree clean after)
- (a) a lose writes 0.0 -> 7 fail, incl. test_apply_lose_sets_factor_null_not_zero
- (b) record_date also rewritten -> 7 fail, incl. test_apply_changes_only_listed_fields_of_listed_rows
- (c) old-value check skipped -> test_apply_value_matching_neither_fails_symbol_file_untouched, test_apply_mix_of_old_and_new_fails, test_apply_second_run_is_noop
- (d) build selects on `check` -> test_build_selects_on_check_combined_not_check
- (e) held list applied -> test_apply_never_applies_held (+5 others)
(a) and (b) are also stopped by the in-code check before the replace (the symbol fails and the original file stays).
f04da58's test fails without its fix (1 failed) and passes with it.

## Long job for LEAD (not run by me)
`python -m scripts.apply_corp_action_reparse build-approved --proposal logs/row21/proposed_changes.json --sha256 544381d44a1689dc630cb79fd0e74650f26a65e27fe025849f1d4c30095109ef --expect-count 297 --out <committed path LEAD chooses>` (seconds), then `apply --approved <that file>` (under a minute; local I/O only). Passing check: exit 0, summary 288 applied / 0 failed, 297 entries; a rerun reports 288 already_applied. If a symbol fails with a Windows lock on the `.tmp` next to its data file, its original is kept; rerun once (idempotent). Needs a job-allowlist entry (I may not edit scripts/jobs.json).

## Differences from the brief
1. `_write_table_atomic(table, path, verify=None)`: new optional callback, called on the temp file before `os.replace`; raising keeps the original. Default None = old behaviour (R20-3 tests green). LEAD accepted this at 14:45.
2. `--dry-run` writes its check file to a system temp dir (`tempfile.TemporaryDirectory(ignore_cleanup_errors=True)`), never next to the data file, so a dry run writes nothing under data/. A failure to delete that temp file after the check has passed is not a symbol failure (f04da58). Most likely cause is a scanner or indexer briefly locking the new file (a test showed pyarrow itself does not keep a handle open).
3. Risk for the real apply: the same external lock could hit `os.replace` on the `.tmp` next to a data file. Then `_write_table_atomic` removes the temp file and re-raises, the symbol fails with its original intact, the exit code is 1, and a rerun finishes it as `already_applied` + `applied`. I added no retry loop (the brief says none are needed).
4. Summary JSON also carries `dry_run`, `by_kind`, per-symbol `kinds`, and entry-level counts besides the per-symbol status, counts and approved sha256.
5. The approved file ends with a newline and uses `ensure_ascii=False`; building it twice from the same inputs gives byte-identical files (tested).
