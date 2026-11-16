APPROVED
Task: R20-10
Role: TESTER
Branch: row20/refresh-announcements-range (tester tests on tester/R20-10)
Head SHA: 398e3c5
Tester branch SHA: f472274 (adds tests/test_R20-10_tester.py only)
Result: APPROVED
Date: 2026-11-12

## Findings
No defect against the brief. One design note:
1. LOW (briefed behaviour, worth knowing) effective start = later of --start and E + 1. If the chunks on disk have a HOLE before the newest chunk's end (e.g. chunks 10-01..10-10 and 11-01..11-09, run with --start 2026-10-20), the wrapper requests from 2026-11-10 and the days 2026-10-20..10-31 are never fetched, and nothing in the log says so (it only says "starting at 11-10 instead of 10-20"). The ingester itself would have refused that overlapping request, so nothing is lost silently by the wrapper that was not already unreachable, but a WARNING listing uncovered days between --start and E would make it visible. Pinned as the briefed behaviour by test_start_inside_a_hole_before_E_moves_to_E_plus_1_as_briefed. No change required.

Everything else the brief asks for holds: the child gets E+1, "already current" without a child, unparseable/reversed chunk names ignored with a warning, the excuse only when the step is a range-chunk step, the error starts with the overlap phrase, the key is a valid range, and every day is covered; one real failure beside an excused one still fails the step.

## Commands and results (head 398e3c5, tracked tree clean; untracked data junction and .env only)
- pytest tests/test_run_data_refresh.py tests/test_R20-5_tester.py tests/test_R20-9_tester.py -q: 165 passed.
- pytest tests/invariants -q: 825 passed in 159s.
- tests/test_R20-10_tester.py (9 tests) run 3x: 9 passed each time.
- No real child, no network, nothing written under data\ (chunk files are empty tmp files).

## Mutants
- Accept a reversed range key as excusable: killed. Ignore coverage (treat every day as covered): killed.
- Two survived my tests only: accepting reversed chunk names (my fixture did not change the newest end) and the "already current" threshold off by one day (the dev's T3 covers the boundary).
Mutants applied in this worktree and restored from a backup; git diff of the script is clean.
LEAD merges tester/R20-10 with the task.
