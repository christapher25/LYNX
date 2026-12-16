APPROVED

Task: R22-1
Role: TESTER (verifier checks, lean mode)
Branch: row22/m4-inputs (checked detached at 0277caa)
Head SHA: 0277caa
Result: APPROVED
Date: 2026-12-08

## Findings
None blocking. See R22-1-test.md: the real-data check is LEAD's, plus one nit (inf counts as a value).

## Checks that passed
a. Every behaviour maps to owner order J and the brief:
   1. It is a new, separate path (pitstore/latest.py, scripts/m4_inputs.py). build_features, indicator_panel, _cached_loader, select_as_of and run_paper_log.py are unchanged and pinned by sha256.
   2. before_nightly_run=False. For each block, the latest row with availability <= d is taken, using store.compute_availability with the block's own spec. Delivery and fno_oi give the previous session's row; the other blocks give d's own row. There is no blanket shift.
   3. The row is taken as it is. A NaN stays NaN, there is no search back and no zero-fill (DEV-A's test, and TESTER's fully missing row test).
   4. MAX_AGE_SESSIONS = 5 is one constant: age 5 is kept and age 6 is absent. The age is recorded per block (`<block>_age_sessions`).
   5. fut_oi is out, and there are 39 inputs. The other six fno_oi columns stay.
   6. A missing column, an all-empty column or fut_oi in the list is refused, and the columns are named. coverage_report reports constant and window-empty columns without refusing them.
   7. Two inputs are reported, not dropped: macd_delta and obv_trend. TESTER confirmed the list independently.
b. Nothing missing from tests-first:
   - (1) an empty lagged input, an empty unlagged input, and the M3 path failing the same check;
   - (2) a plain-loop check, poisoning, and the lag-0 and shift mutants;
   - the calendar cases;
   - the age cap at 5 and 6;
   - NaN kept;
   - fut_oi absent;
   - truncation changes nothing;
   - a real-data check that skips without data.
   The tests were committed before the code (8ce3fbd, then 0277caa).
c. Pre-registration: M3_PREREG.md and all M3 reports are untouched. There is no paper-log change, no backfill and no run.
d. Data rules: every value comes from a row released by the 19:00 run of d. Rows dated after d are filtered out before they are looked at. A NaT availability (beyond the calendar) is never used.
e. Conventions:
   - only the allowed paths;
   - no new dependency and no secrets;
   - staged by explicit path.
f. The tests assert exact values against an independent loop, plus exact row dates, ages and named columns.
g. Hand check: at d=2024-03-11 (after the 03-08 holiday), delivery's row 03-07 is released on the next session, 03-11, so it is used with age 1. At d=03-08 (the holiday itself), 03-07's row is released on 03-11, after d, so 03-06's row is used. Both match the output (TESTER tests).

- At 0277caa with the TESTER file: 139 passed, 1 skipped. Invariants: 841 passed.
