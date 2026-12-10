APPROVED

# R20-16 test report (TESTER, 2026-12-09)
Head **25372bc** on row20/guard-adj-recompute (tests e6e6072 and 0176925; code af52e35 and 25372bc). Tester branch **tester/R20-16 at b2a35fa** (on 25372bc), nothing pushed.
Worktree LYNX_V1-test, tmp dirs only, no real data.

## Suites at the head
Run one file at a time in the foreground (LEAD's ruling after a background run was reaped for low memory at 25372bc; that earlier run produced no results and is not counted). Free RAM 8.7 GB at the start of the passes, 6.9 GB after.
| Pass | Result |
|---|---|
| 1, 2, 3 (each pass runs all 13 files) | all passed, no kill, no rerun |
Per file: R20-16 tester 14, R20-16 dev 28, R20-15 tester 15, R20-15 dev 50, R20-14 tester 6, R20-14 dev 9, R20-13 32, test_history_guard 107, R20-2 tester 9, R20-7 tester 9, R20-9 tester 14, R21-4 tester 6, run_data_refresh 166.
tests/invariants (pre-commit on b2a35fa): 841 passed. Whole tests/ not run: this row touches only scripts/history_guard.py and guard tests, and every guard suite was run three times.

## Confirmations asked for
- **My file tests/test_R20-15_tester.py:** at af52e35 only the two-line strict xfail decorator of `test_B_with_a_timezone_fails_closed_with_one_line_not_a_crash` is removed (checked with git diff); the test body is unchanged. It passes.
- **My tz-aware L test** (test_R20-16_tester.py): was a strict xfail at af52e35 (TypeError at `b > last`, finding below). At 25372bc it passes with the marker removed.

## Finding in round 0, closed in round 1
- **LOW, af52e35: a tz-aware L crashed verify** with `TypeError: Cannot compare tz-naive and tz-aware timestamps` at `b > last`. Fixed at 25372bc: a tz-aware L is a wrong L, one failure line, no localising. Pinned by `test_a_timezone_aware_L_in_the_bhavcopy_is_one_failure_line_not_a_TypeError` (passing).

## Tests: tests/test_R20-16_tester.py (14)
- A wrong value on the first or last history row (ADJ_CLOSE +1e-6) fails naming (f).
- A wrong ADJ_VOLUME, and a flipped ADJUSTMENT_APPLIED, fail naming (f).
- Two new splits on a non-F&O stock (L = 10-23): one allowance describing both.
- A new split beside a new 'rights' factor action: the adjusted unit is admitted and the line names both actions.
- A NaT-dated factor action already in the baseline does not stop a correct new split.
- A late-published split dated <= B beside a genuine new split on a non-F&O stock, where no feature column can catch it: fails naming (c), no allowance. This is the INFO gap from R20-15, now closed.
- A new-action symbol with no adjusted file: failure, no crash.
- A correct announced action on its ex-date for a stock with no F&O rows: admitted as reproduced by the adjusted unit alone.
- tz in the index's B (+05:30, Z, +00:00, -04:00): one "wrong ... timezone" line each, no crash.
- tz-aware L: one failure line.

## Mutants (scratch copy of 25372bc plus my file; kills counted only when a named test fails)
| Mutant | Result |
|---|---|
| x1 (c) check skipped | KILLED (late split on a non-F&O stock) |
| x2 tz-aware L accepted | KILLED (tz-aware L test) |
| x3 (f) compares only ADJ_CLOSE | KILLED (ADJ_VOLUME / ADJUSTMENT_APPLIED test) |
| x4 (c) rebuild keeps NaT-dated actions | SURVIVED, equivalent: `apply_backward_adjustment` compares row dates with the ex-date, and a comparison with NaT is false, so a NaT action changes nothing |
After the restore: 14 passed. DEV-A's mutants (skip (f), (f) factors from the current ADJ_* columns, allow on raise, drop the timezone check) are in R20-16-dev.md and die.
My first mutant run did not start (a syntax error in my runner: escapes turned into line breaks). Nothing ran; I rewrote it and reran. Also, one of my own tests first failed through a helper bug (flipping a boolean column with a number); fixed, no assertion changed.

## Notes (no action)
- Run time, from DEV-A: +~0.1 s on the World fixture. I did not re-measure.
- (f) and (c) digest the history rows only (<= cutoff). Rows after the cutoff are not compared at all by the guard; that is as before.
