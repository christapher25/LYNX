Task: R20-4
Role: DEV-B
Branch: row20/unexplained-moves-report
Head SHA: f6deaac
Result: READY
Date: 2026-11-10

## Commits
8899c9f script + tests; f6deaac makes the strict-band test exact (needed for the M1 proof). Both passed the pre-commit invariant suite (825 passed).

## Commands run
- python -m pytest tests/test_report_unexplained_moves.py -q -> 14 passed. Before the script existed: collection ImportError (tests fail without the code).
- Preliminary run (reads data\ only, writes only the two files in out\R20-4\): exit 0, 102 s, peak RSS 228 MB.

## Tests added (tests/test_report_unexplained_moves.py)
T1 band/flag/first row (strict > proven on an exactly representable 0.25 band; 120/100-1 is not exactly 0.2 in float, so a 20.0% case cannot test strictness), T2, T3, T4, T5 (5 cases), T6 (2 cases), T7, T8, plus a log-parser test.

## Mutation proofs (each applied, run, restored with git checkout, git status clean)
- M1 (>= instead of >): test_t1_band_and_flag fails. (First attempt with 100->120 survived; T1 rewritten, then caught.)
- M2 (ignore ADJUSTMENT_APPLIED): test_t1_band_and_flag and test_t2_pre_refresh_differs fail.
- M3 (keep refresh-added actions in pre-refresh state): test_t2_pre_refresh_differs and test_t3_logged_row_missing_exits_1 fail.
- M4 (NaN rank treated as <= 200): test_t5_bracket_nan fails.

## PRELIMINARY headline numbers (LEAD re-runs for the owner)
- Log parser: 163 NEW action lines (matches). All 163 removed from the actions files, none missing.
- A. current total 21,321 (matches LEAD). Dates <= cutoff 2026-09-29: 21,290.
- B. pre-refresh total 21,290; no symbol differs between pre-refresh and current for dates <= cutoff.
- C. after cutoff: 31 (21,290 + 31 = 21,321).
- D. iii-bracket >=2013: 214 (>=2016: 165). iii-any >=2013: 1,271 (>=2016: 1,049). Top-20 tables are in the report.
- E. AASTHA: never rank <= 200 at any decision date (all, >=2013, >=2016); not in the M1 file at all.
Output: LYNX-team\out\R20-4\row20_unexplained_moves.md and .csv (21,321 rows).

## Command for LEAD (re-run on the real data)
python -m scripts.report_unexplained_moves --refresh-logs C:\Users\chris\PycharmProjects\LYNX_V1\logs\jobs\refresh_corporate_actions_20261110_135846.err.log C:\Users\chris\PycharmProjects\LYNX_V1\logs\jobs\refresh_corporate_actions_20261110_145146.err.log C:\Users\chris\PycharmProjects\LYNX_V1\logs\jobs\refresh_corporate_actions_repl_20261110_154401.err.log
Defaults write logs\row20_unexplained_moves.md and .csv. About 2 minutes, under 300 MB. Passing check: exit 0, "current total: 21321", 163 lines parsed.

## Differences from the brief
- Added CLI args --adjusted-dir, --actions-dir, --m1-candidates (defaults are the real paths) so tests run on tmp_path.
- The count in every frame is cross-checked against adjust_prices.validate_adjustment instead of copying its logic; the band is imported. A drift raises and the CLI exits 1.
- A logged NEW row with ex_date before --refresh-from only logs a warning (not an error); none occurred in the real run.
- Top-20 tables are for the >=2013 sets only; the >=2016 counts are given as numbers. The CSV has all flags (bracket_2013/2016, any_2013/2016).
- "Differ" (B) compares the pre-refresh count with the current count restricted to dates <= cutoff, per symbol.
- Note: one 30% jump is hidden in the current file by any later action because ADJUSTMENT_APPLIED is set on every earlier row regardless of factor (T2 relies on this). Not changed; out of scope.
