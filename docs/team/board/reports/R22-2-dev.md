Task: R22-2
Role: DEV-A
Branch: row22/m4-scale-test
Head SHA: 439e43e
Result: READY
Date: 2026-12-08

Two commits on main 526af12: ef38ab2 (tests first) and 439e43e (code). Files: scripts/m4_inputs.py,
tests/test_R22-2_m4_scale.py (new), tests/test_R22-1_m4_inputs.py (two places, below). The M3 and paper-log code is untouched; the
sha256 pins pass.

## Change
- scripts/m4_inputs.py: DROPPED is now a dict naming each dropped column with its reason (fut_oi, macd_delta, obv_trend). The
  indicator list is filtered by it, so M4_FEATURES has 37 inputs. check_inputs gives the reason when it refuses a dropped column.

## The general test (tests/test_R22-2_m4_scale.py)
- Parametrised over m4_inputs.M4_FEATURES itself x k in {1/2, 1/10, 1/3, 2, 1/5}: 185 cases. An input added later is tested
  automatically. An input that is missing from the panel, or has no value for the scaled stock, FAILS (never skips).
- Synthetic market:
  - 110 stocks (breadth needs MIN_EVALUABLE = 100 evaluable members) over 2020-01..2023-06, with distinct price levels and volume
    scales so turnovers never tie. 6 candidate names carry delivery and F&O data; 35 weekly-ish decision dates from 2022-03.
  - Scaled world: stock S001's ADJ_OPEN/HIGH/LOW/CLOSE are x k and its ADJ_VOLUME is / k over its whole history. Its raw OHLC and
    VOLUME, raw delivery quantity and raw open interest are unchanged.
- Real code end to end, nothing copied:
  - The Stage 4 files are written to tmp and read by the real loaders (delivery.load_price_panel, signals.indicators.
    load_adjusted_prices, breadth.load_adjusted_close_panel, build_universe.load_all_adjusted).
  - Blocks: delivery.build_symbol_features and fno.build_symbol_features (compute_delivery_features / compute_fno_features),
    compute_breadth_features.
  - Candidate features: vanta.m1.momentum_12_1, gates.liquidity.trailing_turnover_rank, data.build_universe.build_year_universe.
  - Indicators: run_baselines.indicator_panel (compute_indicators). Then scripts.m4_inputs.build_m4_inputs.
  - Only the glue is in the test: merging mom, liquidity_rank and univ_rank onto the candidate rows, as run_m1.build_candidates does.
  - Pledging, circuits and flows are not built from adjusted prices; they enter as fixed synthetic frames, identical in both worlds.
- "Unchanged" means missing in the same places and np.isclose at rtol 1e-9, atol 1e-12. Ranks, flags, counts and calendar fields
  must be exactly equal. Every candidate row of every stock is compared, so other stocks' cross-sectional ranks and the breadth are
  covered too.
- Result before the code (ef38ab2): exactly 10 cases failed, macd_delta and obv_trend at every k (plus the 37-count test). Every
  other input passed at 1e-9 for every k; no tolerance had to be loosened.
- Result after (439e43e): all pass.
- Negative controls (15 cases): macd_delta, obv_trend (from indicator_panel) and the raw fut_oi level (from the F&O block) FAIL the
  same comparison at every k, and only on the scaled stock's rows.

## Changes to the R22-1 tests (allowed: counting 39 inputs or naming the columns)
- test_m4_feature_list_is_the_m3_list_without_fut_oi: 37 inputs, the M3 list without fut_oi, macd_delta and obv_trend.
- test_1_the_m3_path_output_fails_the_same_check: it passed the M3 list minus fut_oi to check_inputs. That list still held the two
  new dropped names, so it was refused for the wrong reason. It now leaves out every DROPPED column and again fails only on the
  empty delivery and fno columns.

## Commands
- `python -m pytest tests/test_R22-2_m4_scale.py tests/test_R22-1_m4_inputs.py tests/test_pitstore.py tests/test_baselines_driver.py -q`:
  252 passed, 1 skipped (the real-data test, LEAD's). The scale file takes about 75 s.
- tests/invariants (pre-commit hook, both commits): pass.
- No real-data run.

## Item 4: other inputs that fail
None. All 37 pass.

## Item 5: does anything else depend on the scale of the adjusted price? (code reading, no change)
- Candidate selection: momentum_12_1 is a ratio of adjusted closes. The liquidity rank (trailing_turnover_rank) and the universe rank
  (build_year_universe) rank ADJ_CLOSE x ADJ_VOLUME, where the scale cancels. Both are scale-free, and this test confirms all three.
- Gates: the ban list (no prices), circuits (raw bands and the raw hit list) and the liquidity cliff (a rank) are scale-free.
- Labels: hold-to-horizon returns are ratios of adjusted prices within the holding window. Lock detection reads RAW prices. A later
  action scales both ends of a window equally, so the return is unchanged. Scale-free.
- Costs: every term is a fraction of entry notional (STT, stamp, exchange, SEBI, GST). The flat Rs.20 brokerage is divided by
  BROKERAGE_REFERENCE_NOTIONAL_INR (a fixed Rs.1,00,000), not by a price. The impact floor depends on the liquidity-rank tier.
  Scale-free.
- One scale-dependent check, which is bookkeeping and not an input: vanta.labels compares a delisted name's Stage 5 terminal value
  with the bars' own last adjusted close (TERMINAL_RTOL 1e-6). If an action were applied to a delisted name after its universe
  snapshot was built, the two would be in different price units and the label would stay NO_DATA instead of DELISTED. It never
  gives a wrong number, only a missing label, and delisted names rarely get later actions. Reported only.

## Round 1 (2026-12-08): head 5e611ed (tests fc3174e, then code 5e611ed)
1. `adx_14_tiesafe` (LEAD item 1) and 5. `bb_position_tiesafe` (item 5), both M4-only in scripts/m4_inputs.py (`tiesafe_indicators`, `tiesafe_panel`, `m4_indicator_panel`), in the places of adx_14 and bb_position: still 37 inputs. Same formulas, windows and warm-ups as signals.indicators, which is unchanged.
   - ADX: a day with |up_move - down_move| <= 1e-9 x |previous close| is a tie, so both DMs are 0.
   - Bollinger: a window whose 20-day close max minus min is <= 1e-9 x close is flat, so the value is NaN. This is found from the closes, not the band width.
   - Both are taken at the decision date's own bar, as indicator_panel does: NaN with no bar or no file, never carried forward.
   - adx_14 and bb_position are now in DROPPED, each with its reason.
2. Tick market: prices in integer ticks x 0.05. S001 (the scaled stock) walks between Rs. 0.40 and 0.95, and the scale-test file asserts there are at least 10 ADX ties. Every fifth stock (S001 included) is flat for 30 sessions (2022-09-07 to 2022-10-19, inside the decision range). k = 1/7 is added.
   - adx_14 and bb_position now FAIL on the M3 forms, as negative controls, at k = 0.1, 1/3, 1/5 and 1/7. The changes are on the scaled stock only, as the test asserts.
   - They never fail at k = 2 or 1/2: binary scaling is exact, and the test asserts that too.
   - The tie-safe forms pass at every k.
3. With no near-ties (the old off-tick market, 8 stocks), the tie-safe forms equal the M3 forms bit for bit. Truncation at 25, 120, 705, 731 and 800 rows changes nothing. The flat window is NaN exactly from its 20th row.
4. bb_position_tiesafe value: 1e-5 absolute (ABS_LIMIT), and missing or present must match exactly. The breadth limit is named in the docstring: this market never hits it, so it stays at the normal tolerance. Nothing else is looser.
6. S002's turnover ramps from 0.3x to 2x S001's. S001's liquidity_rank and univ_rank now move, and a test asserts it. universe_n_evaluable is named as constant by construction.
7. A static test checks that pledging.py and circuits.py read only `columns=["DATE"]` from ADJUSTED_PRICES_DIR and contain no `ADJ_`. flows.py does not touch the adjusted files at all.
- The R22-1 test now expects the tie-safe names in place. Its M3-path test gets its own stub with the M3 indicator columns.
- Tests: test_R22-2 + test_R22-1 + test_pitstore + test_baselines_driver: 300 passed, 1 skipped.
- Mutation proofs, run after the commit:
  - Tie rule removed from the ADX directional movements: 4 adx_14_tiesafe tests fail (the 4 non-binary k).
  - Flat mask removed from Bollinger: 3 fail (0.1, 1/3, 1/5; 1/7 happened to give no flip there). Restored with git checkout.

## Round 2 (2026-12-08): head 12d481f (test 65ba9f3, then fix 12d481f)
- The ADX tie threshold is now TIE_REL x max(|high|, |previous high|), using np.fmax, instead of the previous close. The docstring is updated. The DROPPED note does not name the threshold, so it is unchanged.
- New test test_a_tie_is_a_tie_when_the_previous_close_is_missing (TESTER's repro, k = 0.1, 1/3, 0.7, 1/7). It failed before the fix and passes after.
- Mutation proof after the commit: putting the previous-close threshold back makes the test fail again. Restored with git checkout.
- test_R22-2 + test_R22-1: 276 passed, 1 skipped.
- TESTER's strict xfail in tests/test_R22-2_tester.py (tester/R22-2) will now XPASS. I have not edited that file; TESTER removes the marker.
