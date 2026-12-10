Task: R22-1
Role: DEV-A
Branch: row22/m4-inputs
Head SHA: 0277caa
Result: READY
Date: 2026-12-08

Two commits on main bc38c6a: 8ce3fbd (tests first, failing at import) and 0277caa (code plus one extra builder test).
Files: pitstore/latest.py (new), scripts/m4_inputs.py (new), tests/test_R22-1_m4_inputs.py (new). Nothing else changed.

## What was built
- pitstore/latest.py `select_latest(frames, specs, symbols, d, sessions, *, before_nightly_run, max_age_sessions=MAX_AGE_SESSIONS)`:
  - For each block, the row with the latest row date among the rows whose availability (store.compute_availability with the block's
    own spec, so lag_sessions and the source stamps both count) is <= d. Rows dated after d are never looked at.
  - Delivery and fno_oi therefore give the previous session's row; the other blocks give d's own row. No blanket shift.
  - The row is taken as it is: a NaN inside it stays NaN, and no older row is ever searched for a value.
  - MAX_AGE_SESSIONS = 5 (one constant). The age is the number of sessions after the row date up to d. Age 5 is kept; age 6 is absent
    (NaN values, every flag True, `<block>_row_absent` True).
  - Output per block: values, flags, `<block>_row_date`, `<block>_available_on`, `<block>_age_sessions`, `<block>_row_absent`.
  - Duplicate rows are refused, as in the store.
- scripts/m4_inputs.py:
  - M4_FEATURES = the M3 list without fut_oi: 39 inputs. The other six fno_oi columns stay.
  - `build_m4_inputs(df, sessions, loader=, indicators=)` returns (panel, cols). The panel holds the 39 inputs plus
    `<block>_age_sessions` for the record. Candidate features and indicators are the same as in M3 (indicator_panel is called, not
    changed).
  - Before selecting, the builder drops rows older than d's 5-session window. Such a row can never be selected, so this only saves
    work; a test checks the builder still matches the plain loop at ages 5 and 6.
  - `check_inputs` raises a ValueError naming the columns for: a missing column, a column with no non-missing value over the panel, or
    fut_oi in the list. It runs at the end of the builder.
  - `coverage_report(panel, cols, windows)` reports, and never refuses: each column's non-missing share and first date, constant
    columns, and the columns empty inside each given window (for example a fold's training window).
- Not touched: build_features, indicator_panel, _cached_loader, select_as_of, run_paper_log.py. Their source is pinned by sha256
  against main bc38c6a (run_paper_log.py with line endings normalised to LF). A test also checks that the new modules never call
  select_as_of.

## Tests (tests/test_R22-1_m4_inputs.py: 26 passed, 1 skipped)
- (2) released rows only:
  - An independent plain-loop check (availability recomputed by loops, the latest released row, the age cap) against every value,
    block, symbol and date.
  - Poisoning every unreleased row with 999 changes nothing.
  - Two mutants FAIL the check: lag treated as 0, and a one-session shift of every block. The lag-0 mutant also leaks a poisoned 999.
- (1) all-empty input:
  - Refused for a lagged block (delivery_qty_ratio_20d) and an unlagged one (price_band_pct).
  - A missing column (opt_pcr_oi) is refused, and a list holding fut_oi is refused.
  - The M3 path's own output (run_baselines.build_features with lookback 1, loader monkeypatched on the same fixture) fails the same
    check, naming delivery_pct, delivery_qty_ratio_20d, fut_oi_chg_1d and opt_pcr_oi, and not price_band_pct.
- Calendar cases:
  - A decision after a holiday (03-08 has no session, so the 03-11 delivery row comes from 03-07).
  - A Saturday session, both as d and as the previous session.
  - The first session in the calendar: delivery is absent, circuits are present.
  - source_period_end and source_date pushing availability later.
- Age cap at 5 and 6 sessions, both in select_latest and in the builder.
- A NaN inside the latest row stays NaN while the rest of the row is used.
- Truncating the data and the calendar after d changes nothing.
- The 39-input list, and duplicates refused.
- The real-data check skips unless LYNX_R22_REAL=1 and data are on disk (I did not run it).

Other runs:
- tests/test_pitstore.py, test_baselines*.py, test_paper_log*.py and test_run_paper_log_backfill.py: 100 passed.
- tests/invariants (pre-commit hook, on both commits): 841 passed.

## Mutation proofs (on the committed tree; restored with git checkout; tree clean afterwards)
- (a) Availability ignored (row date used instead): 11 tests FAIL, including the plain-loop, poisoning, lag, holiday and weekend tests.
- (b) Searching back for a non-NaN value (groupby.last): the plain-loop test and the NaN test FAIL.
- (c) Age cap off by one (>= 5): both age-cap tests FAIL.
- (d) An empty input not refused: the lagged, unlagged and M3-path tests FAIL.
- (e) fut_oi kept: the list test, the builder test and the fut_oi-refused test FAIL.
- (f) The "rows dated after d" filter removed: all tests still PASS. This mutant changes nothing: availability is never earlier than the
  row date, so the availability filter alone already excludes those rows. The filter stays as defence in depth.

## Item 7: other inputs with the fut_oi problem (a past value that changes when a later split or bonus is applied). Not dropped.
Found by reading the code (signals/indicators.py compute_indicators, on Stage 4 backward-adjusted bars):
- **macd_delta** = (EMA12 - EMA26) - signal of the adjusted close. It is in price units, so a later split rescales every earlier value
  (for example x0.5 for a 1:2 split).
- **obv_trend** = OBV.diff(5) / 5, where OBV is a cumulative sum of adjusted volume. It is in volume units, so a later split or bonus
  rescales every earlier value (x2 for a 1:2 split).
Checked and scale-free:
- Ratios: fut_oi_chg_1d/5d, fut_oi_ratio_20d, delivery_qty_ratio_20d, rsi_14, bb_position, atr_normalized, adx_14, volume_ratio,
  dist_from_52w_high/low, mom.
- Computed from raw, unadjusted figures: fut_roll_next_share, opt_pcr_oi, delivery_pct and its changes.
- liquidity_rank uses ADJ_CLOSE x ADJ_VOLUME (the scale cancels) and is a rank; univ_rank is a rank.
- Breadth (ADJ_CLOSE > SMA200) is scale-free. Circuits, pledging, flows and the ban list are not adjusted.
Remaining risk: in the ratios, rounding in ADJ_* (or in volume_adj_factor) can move a past value at float-noise level when a later
action is applied. That is not a scale leak. The R20-13 guard saw such reproducible changes in delivery_qty_ratio_20d.

## Notes
- Coverage expected on real data: delivery starts 2019-09, pledging 2022-01 and bands 2019-12, so early folds will show empty columns
  in coverage_report. They are reported, not refused.
- Real-data check for LEAD: `LYNX_R22_REAL=1 python -m pytest tests/test_R22-1_m4_inputs.py -k real_data -q`. It reads 5 symbols over
  2024-H1 weekly (light) and passes if the delivery and fno columns are non-empty and every delivery age is >= 1.
