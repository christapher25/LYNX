APPROVED

Task: R22-4
Role: TESTER (verifier checks, lean mode)
Branch: row22/m4-mech-folds (checked detached at 3a72f63)
Head SHA: 3a72f63
Result: APPROVED
Date: 2026-12-09

## Findings
None. There is no task brief file (tasks/R22-4.md); I checked against LEAD's message and DEV-A's report.

## Checks that passed
- The change is confined to the mechanics branch of `run_m4._folds` (3 lines). The real fold path, the M4 judging code and M4_PREREG are untouched. Mechanics output remains labelled and isolated (unchanged).
- The mechanics folds now test only 2021 and 2022, each with a training year inside the mechanics window. The first judged week is 2021-12-31, giving 53 judged weeks (DEV-A's test of the rule), so a mechanics cell is no longer REFUSED for lack of a judged week.
- Tests first: 396f722 before 3a72f63. Allowed paths only (scripts/run_m4.py, tests/**). No secrets.
