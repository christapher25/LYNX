APPROVED

Task: R22-2
Role: TESTER
Branch: row22/m4-scale-test (tested at 12d481f, Round 2)
Head SHA: 12d481f
Tester branch SHA: f28a31a (tester/R22-2: 5987cbd on 5e611ed, a merge of 12d481f (857937f, no rebase), then f28a31a; tests/test_R22-2_tester.py only, staged by explicit path)
Result: APPROVED
Date: 2026-12-08

## Round 2
- Diff 5e611ed..12d481f:
  - scripts/m4_inputs.py: one line plus the docstring. The ADX tie threshold is now `TIE_REL * np.fmax(|high|, |previous high|)`, not the previous close.
  - tests/test_R22-2_m4_scale.py: DEV-A's own repro (test first, 65ba9f3).
  - Nothing else changed. signals/, pitstore/ and the M3 and paper-log code are untouched.
- My Round 1 finding (a tie after a missing previous close) is FIXED. test_a_tie_on_a_day_whose_previous_close_is_missing_is_still_a_tie is now a normal test and passes. Mutant z1, which puts the threshold back on the previous close, is killed by it.
- The new threshold is relative to a price that exists whenever up_move does (high[t] and high[t-1]), so it scales with k exactly as the moves do.

## Findings
None.

## Commands and results at 12d481f with the merged tester file
- `pytest tests/test_R22-2_m4_scale.py tests/test_R22-2_tester.py tests/test_R22-1_m4_inputs.py tests/test_R22-1_tester.py tests/test_pitstore.py tests/test_baselines_driver.py -q`: `320 passed, 1 skipped` (the skip is the real-data check).
- Invariants: pre-commit hook on f28a31a gave `841 passed`.
- No real data was used.

## Tests (tests/test_R22-2_tester.py, 6) and mutants
The mutants ran on a scratch copy of the 12d481f code plus my file. Each was killed by a named test. After restoring: 6 passed.

| mutant | change | killed by |
|---|---|---|
| z1 | tie threshold back to the previous close | a tie on a day whose previous close is missing is still a tie |
| y1 | ADX tie rule off | the same; tick bars with ties, a flat stretch and missing bars are scale-free |
| y2 | flat rule off | tick scale test |
| y3 | TIE_REL 1e-2 | equality with the M3 forms without ties; the first bar after a flat stretch |
| y4 | tiesafe_panel carries the last bar forward | the panel takes the decision date's own bar |
| y5 | centred (non-causal) flat window | tick scale test |

## Earlier rounds (still holding at 12d481f)
- With missing bars and no ties, the tie-safe forms equal the M3 forms exactly.
- Truncation after missing bars changes nothing.
- The tick market exercises both tie rules, and the M3 forms fail there as negative controls.
- At k = 1/100 ... 1000 and at Rs 0.0003 prices, all 37 inputs pass.
- The ranks move.
- The non-price builders are pinned as DATE-only.
- Candidates, gates, labels and costs are scale-free.

## Flakiness
`pytest tests/test_R22-2_tester.py` 3 times: `6 passed` each time.

## For LEAD
Merge tester/R22-2 (f28a31a) together with the task. The final 37-input list for M4_PREREG.md is M4_FEATURES at 12d481f. Three columns are dropped (fut_oi, macd_delta, obv_trend). Two are replaced in place: adx_14 by adx_14_tiesafe and bb_position by bb_position_tiesafe.
