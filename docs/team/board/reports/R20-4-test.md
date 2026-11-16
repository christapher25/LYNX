APPROVED
Task: R20-4
Role: TESTER
Branch: row20/unexplained-moves-report (tester tests on tester/R20-4)
Head SHA: f6deaac
Tester branch SHA: 393a17a (adds tests/test_R20-4_tester.py only)
Result: APPROVED
Date: 2026-11-10

## Findings
1. LOW scripts/report_unexplained_moves.py (~line 100, `if removed != len(new_rows)`): the check is unreachable. Each logged row is either removed or raises first, so removed always equals the logged count. Harmless defensive code; mutant M5 (check disabled) survives for that reason. No fix required.
2. LOW unexplained_moves(): `ADJUSTMENT_APPLIED.astype(bool)` would treat a NaN flag as True (hidden move). The column is bool in the real files, so no action; noting it only.
No correctness defect found in the definition, bracket logic, cutoff handling or the log reconciliation.

## Commands and results (head f6deaac, tracked tree clean; untracked data junction and .env only)
- RAM free 4.7 GB.
- pytest tests/test_report_unexplained_moves.py -q: 14 passed.
- pytest tests/invariants -q: 825 passed in 172s.
- I did not re-run the script on real data (the dev's preliminary run is in out\R20-4; LEAD re-runs it for the owner). Fixture-only checks above.
- Flakiness: tests/test_R20-4_tester.py run 3x: 12 passed each time.

## Tests added (tests/test_R20-4_tester.py, 12 tests) and mutants killed
- empty current list through top200_exposure and build_report; one-row and empty frames; NaN close: pin behaviour (no mutant).
- move after the last decision date uses only the previous side; rank exactly 200 counts, 201 does not (killed `<= TOP_N` -> `< TOP_N`).
- move on a decision date uses that date as previous (killed `side="right"` -> `"left"`).
- qualifying side must itself be >= 2013 (killed removing the prev_dd >= thr condition).
- duplicate candidate rows raise (killed removing the duplicate check).
- logged symbol with no adjusted file, same NEW line in two logs, missing log file: all raise rather than approximate.
- move exactly on the cutoff counts in "<= cutoff" and not in "after cutoff".
Mutants were applied to the script in this worktree and restored from a backup; git diff of the file is clean.
LEAD merges tester/R20-4 with the task.
