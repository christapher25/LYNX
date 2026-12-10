APPROVED

Task: R20-13
Role: TESTER
Branch: row20/future-actions-guard-rule (tested detached at 4fe1a08)
Head SHA: 4fe1a08
Tester branch SHA: bd94ee6 (tester/R20-13, one commit on 4fe1a08: tests/test_R20-13_tester.py only, staged by explicit path, `git diff --cached --name-only` checked)
Result: APPROVED
Date: 2026-12-08

## Findings
None blocking. My G3/G4 points (current side unchecked; factors from the current ADJ_ columns) became Addendum 1 and are built as checks (e) and (f).
- Info 1 (defence in depth). The raw-column check is the first of three checks that all catch a tampered raw VOLUME. Removing it (mutant t2) still fails the unit through (c), because (c) digests every column of the rebuild against the snapshot, and through (f). Nothing to change.
- Info 2. A NaT ex-date row with a factor counts as a history row in the corporate_actions dataset, so corporate_actions fails for that symbol (as before R20-13). The derived rule ignores the row; it neither crashes nor counts.
- Info 3. The action type is matched after strip and lower case: " Split ", "SPLIT" and "Bonus" qualify. "consolidation", "stock split", "rights", "demerger", "nan" and a missing type do not.
- Info 4. LEAD's LOW is recorded in the dev report: new_action_symbols still exempts ADJ_ changes from a future-only action.

## Commands and results (main venv; RAM 6.5 GB free)
- `pytest tests/test_R20-13_future_actions.py tests/test_history_guard.py tests/test_R20-*_tester.py tests/test_R21-*_tester.py tests/test_fno_features.py tests/test_delivery_features.py tests/test_fno_pipeline.py tests/test_fno_ban.py tests/test_report_unexplained_moves.py tests/test_run_data_refresh.py -q` → `697 passed` (my file included; 391 s).
- Invariants: pre-commit hook on bd94ee6 → `841 passed, 1914 warnings in 75.75s`.
- I did not run the guard on real data. The tester check is fixtures only. DEV-A's read-only run is in R20-13-dev.md: 1 FAIL (SPAL, a), 1487 ALLOWED, and 2 admitted by the new rule (INTERARCH, TECHM).

## Tests added (tests/test_R20-13_tester.py, 28) and the mutant each killed
The mutants ran on a scratch copy (git archive 4fe1a08 plus my file) and were restored after each run.

| mutant | change | tests that kill it |
|---|---|---|
| t1 | new action is `ex >= cutoff` | an action dated exactly on the cutoff does not qualify (a) |
| t2 | raw-column check removed | SURVIVES. (c) and (f) still fail the unit; see Info 1 |
| t3 | (f) checks ADJ_VOLUME only | a 1-ulp ADJ_CLOSE change on one history row fails (f), although the old rule admits adjusted:SPLT |
| t4 | (d) skipped | raw F&O OI changed on one history day, carried consistently into the stored features, fails (d) "snapshot digest" and keeps NEW_ACTION_LABEL |
| t5 | type not normalised | " Split ", "SPLIT" and "Bonus" are admitted |
| t6 | last date counts every SERIES | a later BE-only bhavcopy row does not make an announced split "reached" |
| t7 | (e) rebuilt with every usable action, future ones included | a reached split plus a future split, built by the new adjust_prices, is admitted and names only the reached action |
| t8 | process_symbol(last_date=None) uses the symbol's own last bar | a suspended symbol in a full panel still gets the action |
| t9 | errors="coerce" removed | an unparseable ex-date is skipped, not raised |
| t10 | type check disabled | consolidation, stock split, rights, demerger, "nan" and a missing type fail (a) |

Also passing, with no dedicated mutant:
- with --only features_fno/features_delivery, a raw VOLUME change in the adjusted file fails both units;
- a raw change on a post-cutoff row only is still admitted (no false FAIL);
- no adjusted unit in the snapshot fails, and a missing adjusted.json fails closed with "not reproduced (";
- a reached split plus a future split applied by the OLD code fails (f);
- an undated factor row neither crashes nor counts;
- once the market reaches the ex-date, adjust_prices applies the action with no other step and the guard admits it;
- an ex-date given as a Python date, or a last date with a time of day, still behaves by calendar day;
- a symbol without an action file is unchanged;
- main logs "0 future-dated" and the last price date.

DEV-A's mutation proofs (a) to (g) are in R20-13-dev.md.

## Flakiness
`pytest tests/test_R20-13_tester.py` 3 times at 4fe1a08: 28 passed each time.

## For LEAD
Merge tester/R20-13 (bd94ee6) with the task.
