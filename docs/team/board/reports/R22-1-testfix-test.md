APPROVED

Task: R22-1 test fix
Role: TESTER
Branch: row22/m4-inputs-testfix (tested detached at 6f1a16f, from main 3de1d5d)
Head SHA: 6f1a16f
Tester branch SHA: none (no new tests needed; this is a change to one test)
Result: APPROVED
Date: 2026-12-08

## Scope
`git diff --stat 6f1a16f~1 6f1a16f` shows one file changed: tests/test_R22-1_m4_inputs.py, +13 -6, all inside test_real_data_delivery_and_fno_are_filled_and_lagged.

## Did any assertion get weaker? No.
| before | after |
|---|---|
| the first 5 names (alphabetically) that have both delivery and F&O files | fixed: INFY, RELIANCE, TECHM, 20MICRONS |
| notna().any() for delivery_pct, delivery_qty_ratio_20d, fut_oi_chg_1d, opt_pcr_oi | the same four, unchanged |
| delivery_age_sessions: non-empty and all >= 1 | the same for delivery, and now also for fno_oi (stronger) |
| none | the three F&O names have a fut_oi_chg_1d and an opt_pcr_oi value (new) |
| none | price_band_pct or is_no_band has a value (new; weak because of the `or`, but it only adds) |

build_m4_inputs still runs check_inputs on the panel, so every one of the 39 inputs must still be non-empty.

## Findings
1. LOW: the skip condition is broader. Before, the test skipped only when no name had both delivery and F&O files. Now it skips if any of 16 files is missing (4 names × delivery, fno, circuits, pledging). That is not a weaker assertion, but a missing file now turns the check into a skip, not a failure.
   - The skip reason lists the missing files.
   - LEAD: confirm the LYNX_R22_REAL=1 run reports `1 passed`, not `1 skipped`.
2. Nit: `price_band_pct.notna().any() or is_no_band.notna().any()` adds nothing beyond check_inputs, which already refuses an all-empty price_band_pct. No change needed.

## Commands and results (main venv)
- `pytest tests/test_R22-1_m4_inputs.py tests/test_R22-1_tester.py -q -rs` at 6f1a16f gave `39 passed, 1 skipped`. The skip is the real-data check: "set LYNX_R22_REAL=1 with data on disk (LEAD runs it)".
- The real-data run is left to LEAD, as asked: the worktrees' data links to the main checkout.
- Full invariants were not run, because DEV-A is running Expo bundles (LEAD's instruction). The change is one test function in a non-invariant file.

## Flakiness
Not applicable: the changed test skips without data, so there is nothing to repeat.
