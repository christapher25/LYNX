APPROVED

Task: R20-14
Role: TESTER (verifier checks, lean mode)
Branch: row20/refresh-guard-baseline (checked detached at bde3752)
Head SHA: bde3752
Result: APPROVED (item 1 and 2). Item 3 findings are for LEAD and the owner (see R20-14-test.md).
Date: 2026-12-08

## Findings (report only; the guard rules stay as they are until the owner decides)
1. (b) A further split or bonus of a stock whose post-cutoff action is already in the baseline gives a false alarm (check c).
2. (d) Any ADJ_* change passes for every stock with a post-cutoff factor action. This includes actions that are only announced and not yet reached (SPAL, KAPSTON today), which is wider than DEV-A's report states.

## Checks that passed
- Item 1: the exact command. No --expected-changes and no exemption.
- Item 2: a pin test for the command, and the file exists and loads with the guard's own loader.
- Item 3: cases (a), (b), (c) and (d) are each shown by a synthetic test built with the production code (adjust_prices.main, the blocks, history_guard). Each asserts today's behaviour, so a guard change will show up.
- Allowed paths only: scripts/run_data_refresh.py and tests/**. history_guard.py is unchanged. The job entries are untouched (LEAD's).
- Tests first: 8f42029 before bde3752. No secrets.
