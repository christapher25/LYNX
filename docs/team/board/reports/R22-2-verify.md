APPROVED

Task: R22-2
Role: TESTER (verifier checks, lean mode)
Branch: row22/m4-scale-test (checked at 12d481f, Round 2)
Head SHA: 12d481f
Result: APPROVED
Date: 2026-12-08

## Findings
None. The Round 1 finding is fixed (see R22-2-test.md).

## Checks that passed
- Owner's order, "every model input unchanged" under x k prices and / k volume: met for all 37 inputs.
  - Shown by the synthetic tick market through the real code.
  - Shown by TESTER's tie, flat and missing-bar series at six values of k.
  - The only looser tolerance is the named one (bb_position_tiesafe at 1e-5 absolute, missingness exact).
- Inputs that failed were dropped (fut_oi, macd_delta, obv_trend) or replaced by scale-free forms (adx_14_tiesafe, bb_position_tiesafe), as LEAD decided. DROPPED names every one of them with its reason.
- The test is parametrised over M4_FEATURES. An input that cannot be produced fails. The non-price builders are pinned as DATE-only.
- Negative controls fail: macd_delta, obv_trend, fut_oi, and the M3 forms of adx_14 and bb_position.
- signals/indicators.py and the M3 and paper-log code are unchanged (sha256 pins).
- Tests first in every round: ef38ab2, fc3174e and 65ba9f3, each before its code commit.
- Allowed paths only. No secrets.
