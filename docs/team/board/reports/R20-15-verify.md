APPROVED (with one LOW)

# R20-15 verify (TESTER, lean mode, 2026-12-09)
Head **9eb20c6** on row20/guard-new-actions, against tasks/R20-15.md, LEAD's item-4 ruling and reports/R20-15-dev.md.

## Allowed paths
The diff from main 3e00c27 touches only scripts/history_guard.py, docs/agent-team/corrections/2026-12-08_guard_baseline.json and tests/**.
No changes to scripts/run_data_refresh.py, the job list, logs/ or data. No CLI change.

## The brief, item by item
1. **NEW = usable factor and B < ex_date <= L, as calendar days.** Met: `_is_new` normalises both sides, and NaT is never new. This matches `split_reached_actions`, and `_market_last_date` uses the EQ-only newest date, which is what adjust_prices' `load_all_bhavcopy` gives. new_action_symbols uses it. Checked, and mutants w2, w3 and w6 die.
2. **DerivedChecker.** Met:
   - (a) takes only NEW actions;
   - (c) and (d) rebuild with `ex.notna() & ex <= B`;
   - (e) and (f) still use `split_reached_actions(usable, L)`;
   - with no window it admits nothing.
   Mutant w4 dies.
3. **snapshot() writes last_price_date.** Met. The correction file holds the real index's created, cutoff and last_price_date 2026-12-07, and DEV-A's test checks it read-only against the index. The file is used only when the index lacks the key and created and cutoff are equal. Mutant w1 dies. logs/history_guard/ is untouched.
4. **Fail closed, per LEAD's ruling.** Met:
   - "unknown" (null, no key and no file, file for another snapshot, L unreadable) gives the line only when a post-cutoff factor action exists;
   - "wrong" (unparseable, B < cutoff, B > L) gives it always;
   - there is never a fallback to the cutoff.
   Exception: a tz-aware B raises TypeError instead of the line (LOW, see R20-15-test.md). It fails closed only by stopping the run.
5. **A late-published action dated <= B is a changed history.** Met: DEV-A's test, plus my case with a genuine new action on the same stock. Limit: INFO 1 in the test report.
6. **--expected-changes, --expected-reparse, --expected-fills, --exempt-dataset.** The code paths are unchanged in the diff, and their suites pass.
- **Old tests changed by DEV-A:**
  - test_history_guard World: adds a bhavcopy dir with B = cutoff.
  - R20-13 `test_missing_raw_input_fails`: keeps the bhavcopy, so the same intent still holds.
  - R20-14 dev KNOWN_GAP tests become FIXED.
  Each change follows from the new definition, and none removes a check.
- **"Not changed, report only":** reported by DEV-A (about 25 lines and 6 tests). I agree with the estimate.

## Leakage and rule check
The guard reads data only, and the tests use tmp dirs. There is no new network or DB access, and nothing is written outside the out_dir in snapshot(). snapshot() now refuses before writing anything when a configured bhavcopy dir gives no date.

## Verdict
APPROVED at 9eb20c6. The LOW (tz-aware B) can be a follow-up of one or two lines in `_date_text`; my strict xfail will flag the fix.
