APPROVED

Task: R21-4
Role: TESTER
Branch: row21/guard-reparse (tested detached at 483f315); tester tests on tester/R21-4
Head SHA: 483f315
Tester branch SHA: 6fcff28 (one commit on 483f315: tests/test_R21-4_tester.py only)
Result: APPROVED
Date: 2026-11-16

## Findings (none blocking)
1. Info. scripts/history_guard.py:347 (rule 4): `universe:<year>` is admitted whenever an applied list exists and only AVG_TURNOVER differs, for ANY row of that year, including symbols not in S (e.g. a delisted row). Per-column digests cannot attribute a change to a symbol, so this is inherent to rule 4 as briefed. In practice a non-S symbol's turnover can only move if its adjusted prices moved, and that still fails as `adjusted:<SYM>`, so I see no hole today. Worth remembering if adjusted is ever exempted or a symbol's adjusted file goes away.
2. Info. scripts/history_guard.py `load_reparse`: JSON `true`/`false` pass the "null, a string or a number" check (bool is an int in Python), and `_same_value` would treat `true` as 1.0. A machine-built file never contains booleans; no action needed.
3. Confirming the dev's points for LEAD (differences 1 and 3): factor-derived feature columns of symbols with an entry dated after the cutoff have no admission rule (not hit by this list: JSWDULUX and KMEW have no delivery or fno files). The Postgres indicators of S symbols will change after an indicator rebuild, and they stay strict. The post-apply verify plan needs to account for both.

## Commands and results
- `git switch --detach 483f315`: no tracked changes. Free RAM 7.42 GB. BOARD: "NO JOB RUNNING (16:02)", so the real-data run was allowed (the dev had skipped it).
- `python -m pytest tests/invariants -q` → `825 passed, 1914 warnings in 202.66s (0:03:22)`
- `python -m pytest tests/test_history_guard.py -q` → `107 passed in 38.52s`
- `python -m pytest tests/invariants -q -k "guard or history"` → `6 passed, 819 deselected in 4.27s`
- Passing check, real data, read-only, NOT yet applied. `history_guard.main(["verify", "--skip-db", "--expected-changes", docs/agent-team/corrections/2026-11-10_precutoff_corporate_actions.json, "--expected-fills", docs/agent-team/corrections/2026-11-12_guard_expected_fills.json, (+ "--expected-reparse", <my R21-3 dry-run approved file, 297 entries>)])`. Sources were default_sources(skip_db=True) with out_dir = the main checkout's logs\history_guard snapshot, because my worktree has no snapshot.
  - WITHOUT the flag: exit 0, `history guard passed: history unchanged (1476 allowed)`; ALLOWED counts: new-action adjusted=5 empty-column type=14 owner-approved=114 late fill=1343 owner-approved reparse=0 reparse (derived)=0.
  - WITH the flag: exit 0, the same 1476 allowed and identical counts, plus exactly one WARNING: `reparse list given but not applied: all 295 approved row(s) dated <= the cutoff still hold their old values; history compared strictly` (297 entries minus the 2 dated after 2026-09-29).
  - Snapshot file mtimes unchanged; `git status --untracked-files=no` clean. verify writes nothing (only `snapshot` writes).

## Tests added (tests/test_R21-4_tester.py, 6) and the mutant each killed
Mutants were applied to a scratch copy (git archive of HEAD), run, and restored. The restored copy gives 6 passed.
- test_entry_dated_exactly_on_the_cutoff_is_admitted_as_history: a CCC entry dated 2026-09-29 is in S; corporate_actions:CCC and adjusted:CCC are admitted as reparse. Killed m1 (`<= cutoff` → `< cutoff`).
- test_reparse_with_only_a_derived_dataset_fails_closed: `only=["adjusted"]` with an applied list → FAIL "corporate_actions is not being verified" and nothing admitted. Killed m2 (that check removed: adjusted changes admitted without checking the action rows).
- test_second_entry_of_one_symbol_not_applied_fails_naming_it: AAA has two approved rows, one applied and one still old → "approved change not applied" naming the dividend row. Killed m3 (the still-old branch silently accepted).
- test_universe_turnover_plus_delisted_status_change_fails: AVG_TURNOVER plus a TERMINAL_VALUE change → universe:2026 fails and is not admitted. Killed m4 (rule 4 as `"AVG_TURNOVER" in changed`).
- test_new_value_within_float_noise_is_admitted_and_old_is_restored_exactly: a stored factor of 0.5+1e-14 counts as holding `new`, and the restore reproduces the snapshot digest. Killed m5 (exact float compare in `_same_value`).
- test_reparse_entry_for_a_symbol_without_a_file_fails_closed: an approved entry for a symbol with no file → corporate_actions:ZZZ fails. Killed m6 (a missing-unit reparse symbol skipped).

## Flakiness
`pytest tests/test_R21-4_tester.py tests/test_history_guard.py -q` run 3 times: `113 passed` each time (43.12s, 43.49s, 45.94s).
The pre-commit hook on 6fcff28 ran the invariant suite: 825 passed.

## For LEAD
Merge tester/R21-4 (6fcff28) with the task.
