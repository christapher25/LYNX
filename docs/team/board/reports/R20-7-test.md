APPROVED
Task: R20-7
Role: TESTER
Branch: row20/guard-late-fills (tester tests on tester/R20-7)
Head SHA: c40d643
Tester branch SHA: 252bf2a (adds tests/test_R20-7_tester.py only)
Result: APPROVED
Date: 2026-11-12

## Findings
No defect that lets a change through. Tried: fill dates after the cutoff (cannot excuse history dates), real -> missing on a listed date (fails), one of the two dates filled (allowed, correct), a column named in the fills file but absent from the data (ignored, unit still checked), an empty fills list (no-op, differences still fail), NaN written as a missing value, a name exempted that is not in the index (fails and does not hide circuits failures), a dataset both exempt and listed in fills (no crash).
1. LOW (fails closed, no action needed): masking resets BOTH listed dates for the whole unit. A symbol that already held a real band on 2026-09-28 at snapshot (unchanged) and gets a late fill on 2026-09-29 only will FAIL, because the unchanged real 09-28 row is also reset to missing. The dev's read-only dry check passed all 1,343 real units, so this does not occur in the real data. Pinned by test_an_unchanged_real_value_on_one_listed_date_beside_a_fill_on_the_other_fails_closed.

## Commands and results (head c40d643, tracked tree clean; untracked data junction and .env only)
- pytest tests/test_history_guard.py -q: 78 passed.
- pytest tests/invariants -q: 825 passed in 77s.
- tests/test_R20-7_tester.py (9 tests) run 3x: 9 passed each time.
- I did not re-run the dry check on the real snapshot (dev reported 0 failures, 1,343 ALLOWED); history_guard snapshot not run; nothing written under data\.

## Mutants
- mask every date: 3 of my tests fail (killed). Skip the unit-does-not-differ shortcut / no fills comparison (return early): 4 fail (killed).
- Not exempting a dataset (removing the exempt skip) survived MY tests only; the dev's test_f_T9 tests cover it.
Mutants applied in this worktree and restored from a backup; git diff of the script is clean.
LEAD merges tester/R20-7 with the task.
