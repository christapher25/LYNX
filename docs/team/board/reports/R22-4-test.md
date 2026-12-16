APPROVED

Task: R22-4
Role: TESTER
Branch: row22/m4-mech-folds (tested detached at 3a72f63)
Head SHA: 3a72f63
Tester branch SHA: none (a 3-line change; no tester tests were needed, and committing would run the invariants hook during LEAD's M4 tuning)
Result: APPROVED
Date: 2026-12-09

## Checks
- Diff 17bdbef..3a72f63: scripts/run_m4.py +3 lines, all inside the `if mechanics:` branch of `_folds`, plus the new test file. The real path (`else:` branch), vanta/m4.py and m4_inputs.py are unchanged.
- The real path is unchanged: DEV-A's test that `_folds(mechanics=False)` equals `wf.make_folds` (4/1/1 from the candidates' first year, running past 2022) passes.
- The mechanics folds, printed on the business-day calendar 1994-11-03..2026-09-30, for h = 5, 20 and 60:
  - fold 0: train 2020, test 2021-01-01..2021-12-31;
  - fold 1: train 2021, test 2022-01-03..2022-12-30;
  - embargo = h.
  Every test year lies inside MECH_START..MECH_END.

## Findings
None.
- Info: the `test_start >= MECH_START` half of the filter is redundant today. With first_year 2020 and 1 training year, no fold's test year starts before 2021. A mutant that drops that half survives all tests. It is harmless defence and needs no change.

## Mutants (scratch copy of 3a72f63)
| change | result |
|---|---|
| filter removed | 6 of 12 R22-4 tests fail (killed) |
| only `test_end <= MECH_END` kept | 12 pass (survives; the info item above) |

## Commands
- `pytest tests/test_R22-4_m4_mech_folds.py tests/test_R22-3_m4_runner.py tests/test_R22-3_tester.py -q`: `92 passed`.
- No full invariants and no heavy run, as LEAD asked: M4 tuning is running in the main checkout.
