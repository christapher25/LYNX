APPROVED

Task: R22-1
Role: TESTER
Branch: row22/m4-inputs (tested detached at 0277caa)
Head SHA: 0277caa
Tester branch SHA: b88fe64 (tester/R22-1, two commits on 0277caa: tests/test_R22-1_tester.py only, staged by explicit path, `git diff --cached --name-only` checked)
Result: APPROVED
Date: 2026-12-08

## Findings
None blocking.
1. Info. The real-data check was not run (it is fixtures only here, and there is no data access in the main checkout). It is LEAD's: `LYNX_R22_REAL=1 python -m pytest tests/test_R22-1_m4_inputs.py -k real_data -q`.
2. Nit. check_inputs counts inf as a value, so a column holding only inf would pass. No block writes inf today. No change needed.

## LEAD's attack points
(a) No unreleased row reaches an input. Each case was checked against DEV-A's independent plain loop, and each had a mutant where one fitted:
- a decision on a holiday (non-session) date;
- a decision before the first session;
- a row dated off the calendar (its age is counted in sessions, including the Saturday session);
- a source_period_end on the calendar's last session: there is no next session, so the row is never used. A NaT stamp falls back to the row date;
- rows arriving in any order;
- a mutant that treats a NaT availability as released fails.

DEV-A's tests already cover holiday, weekend, first-session, source_date and source_period_end, calendar truncation, poisoning, and the lag-0 and one-session-shift mutants. All of them pass at 0277caa.

(b) No all-empty input gets through:
- A column emptied only by the age cap (delivery stopping 6 sessions before the first decision) is refused. With the data stopping at age 5 instead, it is accepted.
- A None or pd.NA column is refused, and both columns are named.
- A boolean block missing for one symbol gives float 0/1/NaN inputs, not object.

(c) The M3 and paper-log path is untouched:
- `git diff --name-only bc38c6a..0277caa` lists only pitstore/latest.py, scripts/m4_inputs.py and tests/test_R22-1_m4_inputs.py.
- DEV-A's sha256 pin of build_features, indicator_panel, _cached_loader, select_as_of and run_paper_log.py passes.
- The new modules never call select_as_of (test).

## Item 7, checked independently: what a later split or bonus changes
- Indicators: I ran compute_indicators on synthetic OHLCV, then on the same OHLCV with prices ×f and volume ÷f (split 1:2, bonus 2:1, split 1:10). Only macd_delta (relative difference 0.5–0.9) and obv_trend (1–9) change. rsi_14, bb_position, atr_normalized, adx_14, volume_ratio, dist_from_52w_high and dist_from_52w_low match within 2e-10 (float noise).
- mom is momentum_12_1, a ratio of ADJ_CLOSE (run_m1), so it is scale-free. liquidity_rank and univ_rank are ranks.
- Block features: fut_oi and deliv_qty are adjusted with the per-row volume_adj_factor, so fut_oi_chg_1d/5d, fut_oi_ratio_20d and delivery_qty_ratio_20d are ratios of equally scaled values. A later factor cancels apart from rounding. fut_roll_next_share and opt_pcr_oi are same-day ratios, and delivery_pct is NSE's raw percentage. Breadth compares ADJ_CLOSE with its SMA200, which is scale-free.
- Result: I agree with DEV-A. Only macd_delta and obv_trend are affected.

## Commands and results (main venv)
- `pytest tests/test_R22-1_m4_inputs.py tests/test_R22-1_tester.py tests/test_pitstore.py tests/test_baselines*.py tests/test_paper_log*.py tests/test_run_paper_log_backfill.py -q`: `139 passed, 1 skipped` (the skip is the real-data check).
- Invariants, pre-commit hook on b88fe64: `841 passed, 1914 warnings`.
- No run and no data access.

## Tests added (tests/test_R22-1_tester.py, 13) and the mutant each killed
Mutants were run on a scratch copy (git archive of the tester branch) and restored afterwards; the restored copy gives 13 passed.

| mutant | change | killed by |
|---|---|---|
| v1 | no sort by row date before taking the last row | input row order does not matter |
| v2 | caller's frames not copied | the caller's frames are not changed |
| v3 | age-capped row's flags not forced True | an age-capped row forces every flag True |
| v4 | builder keeps object dtype | float inputs when a boolean block is missing for a symbol |
| v5 | age counted with side="left" | a column only the age cap empties is refused (and accepted at age 5) |
| v6 | a None/object column not treated as empty | check_inputs treats None and pd.NA as missing |
| v7 | builder pre-filter drops age-5 rows | same age-cap builder test (the accept half) |
| v8 | no age cap | age-capped flags; off-calendar row age |
| v9 | NaT availability treated as released | source stamp on the last calendar session; row order |

These also pass with no dedicated mutant:
- a decision on a non-session day;
- a decision before the first session;
- a fully missing latest row is taken as it is (not replaced by the older full row);
- a symbol with no rows and an empty market block;
- shuffled candidates keep their row order and values.

## Flakiness
`pytest tests/test_R22-1_tester.py` was run 3 times; each run gave `13 passed`.

## For LEAD
Merge tester/R22-1 (b88fe64) together with the task. Run the real-data check.
