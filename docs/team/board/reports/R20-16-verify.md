APPROVED

# R20-16 verify (TESTER, lean mode, 2026-12-09)
Head **25372bc** on row20/guard-adj-recompute, against tasks/R20-16.md and reports/R20-16-dev.md.

## Allowed paths
The diff from main 0be1e0b touches scripts/history_guard.py and tests/** only: the new tests/test_R20-16_guard_adj_recompute.py, tests/test_history_guard.py (DEV-A's own test) and the xfail removal in my tests/test_R20-15_tester.py (item 4 allows exactly that). No data, no refresh run, no jobs, no forward log.

## The brief, item by item
1. **Allowance only if reproduced (raw, c, f), shared with DerivedChecker.** Met. `_actions` and `_reproduce_once` are the single copy of (raw), (c) and (f); `_check` (features) and `check_adjusted` (adjusted) both call them. Factors come from `apply_backward_adjustment`, never from the current ADJ_* columns. It covers every symbol in allowed_adj with or without F&O rows, and every factor-bearing action type the window counts (checked with a split beside a rights action).
2. **Any failure, missing input or exception: a failure line naming symbol and check, no crash.** Met: `check_adjusted` catches everything; the lines name (f), (c), "no corporate-actions file", "no adjusted unit in the snapshot", or "not reproduced (exc)". (raw) for a new-action symbol is named by the compare step because a changed raw column also sits in `changed`; I checked that the line is produced.
3. **A late-published action dated <= B fails (c), even beside a new action.** Met and shown on a stock with no F&O rows (my test).
4. **Timezone in B or L.** Met after round 1: `_date_text` rejects a timezone; a tz-aware L is a wrong L (one line, not localised). My xfail finding is closed.
5. **One load per symbol, shared.** Met: `_acts` and `_repro` caches; DEV-A's test counts loads; runtime +~0.1 s.
- **Old test touched:** test_history_guard::test_r21_4_entry_dated_after_the_cutoff built the new ADJ_CLOSE by a hand scale, which is exactly the unreproduced case this row closes. It now rebuilds with the production adjustment; the assertions are the same. Fine.

## Leakage and rule check
Read-only on data. No new network or DB access. The checker still never writes.

## Verdict
APPROVED at 25372bc. The real-data verify is LEAD's.
