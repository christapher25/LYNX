APPROVED (with one LOW)

# R20-15 test report (TESTER, 2026-12-09)
Head **9eb20c6** on row20/guard-new-actions (tests 831a712, b749938). Tester branch **tester/R20-15 at c618026** (on 9eb20c6).
Worktree LYNX_V1-test, tmp dirs only, no real data, nothing pushed. Free RAM 7.5–7.8 GB throughout.

## Suites run at the head
| Suite | Result |
|---|---|
| Guard suites: R20-15 dev + tester, R20-14 dev + tester, R20-13, test_history_guard (×3) | 217 passed, 1 xfailed, each run |
| tests/test_R20-15_tester.py + tests/test_R20-14_tester.py (after the last edit, ×3) | 20 passed, 1 xfailed, each run |
| tests/invariants (pre-commit gate on c618026) | 841 passed |
| Whole tests/ once | 3780 passed, 1 skipped (R22-1 real data), 2 xfailed (R21-7, and my tz-B finding), 0 failures (17:52) |

## My R20-14 tests updated (they pinned the gaps R20-15 closes; no assertion weakened, each now asserts the stricter behaviour)
- `test_d_KNOWN_GAP_a_wrong_adjusted_value_passes_for_an_announced_not_reached_action_too` → `test_d_FIXED_R20_15_a_wrong_adjusted_value_fails_for_an_announced_not_reached_action`: BONS wrong ADJ_CLOSE now FAILS, 0 new-action allowances.
- `test_d_KNOWN_GAP_a_wrong_adj_volume_also_passes_for_SPLT` → `test_d_FIXED_R20_15_a_wrong_adj_volume_fails_for_SPLT`: FAILS, 0 allowances.
- `test_b_KNOWN_GAP_a_bonus_after_the_baselined_split_gives_the_same_false_alarm` → `test_b_FIXED_R20_15_a_bonus_after_the_baselined_split_is_admitted_and_reproduced`: no failures; the reproduced lines name the 2026-10-23 bonus and not the baselined 2026-10-05 split.
- The two controls (raw VOLUME change fails; wrong derived feature caught; OTHR's first split admitted) are unchanged and pass.

## New edge cases: tests/test_R20-15_tester.py (15 tests, 20 with parameters)
1. The index key wins over a correction file with the same created and cutoff (file says B = 2026-10-01, which would make SPLT's split new): SPLT's wrong ADJ_CLOSE still fails.
2. B as int, list, dict, "", True, 1.5: one "wrong" failure line, no crash, no allowance.
3. B with a time of day ("2026-10-16T23:59:59") is its calendar day: no failure line, SPLT's split not new.
4. **B with a timezone offset ("2026-10-16T00:00:00+05:30"): strict xfail, LOW below.**
5. B == L (verify on the snapshot data): window (B, B], no failure line, a wrong ADJ_CLOSE of SPLT fails.
6. A newer bhavcopy file with only BE rows does not move L: BONS's 10-20 bonus stays unreached and its wrong ADJ_CLOSE fails.
7. A new split whose ex_date is stored as 2026-10-23 09:15, with L = 2026-10-23: new and reached as a calendar day; admitted and reproduced through the whole verify.
8. A NaT-dated factor action (in the baseline) beside a genuine new split: does not block it, is not counted.
9. Item 5 together with a new action: OTHR's late-published 10-12 split (<= B) plus a genuine 10-23 split. The run still fails through the derived rule's (c) (see INFO 1 for when it would not).
10. An unreached 'rights' action with a factor beside a new split: only NEW actions go into (a)'s split-or-bonus check, so the split is admitted, and the reproduced line does not mention the rights issue.

## Mutation proofs (scratch copy of 9eb20c6 plus my two files; kills counted only when a named test fails)
| Mutant | Result |
|---|---|
| w1 correction file used even when the index has the key | KILLED (15 tests, including the index-key test) |
| w2 L from every series, not EQ only | KILLED (BE-only test) |
| w3 `_is_new` without calendar days | KILLED (time-of-day ex-date test, after I fixed it to L = ex-date; it first survived because L was 10-30) |
| w4 (c) rebuilds with <= cutoff | KILLED (4, including the R20-14 bonus test and the late-action test) |
| w5 B keeps its time of day | KILLED (time-of-day B test) |
| w6 (a) takes every usable action after B (no <= L, NaT kept) | KILLED (rights test; it first survived, so I added that test) |
After the restore: 20 passed, 1 xfailed. My first mutant run was invalid (the runner's `python` did not resolve to the venv, so pytest never ran). I discarded it and reran with the venv's full path.
DEV-A's brief mutants (cutoff instead of B, <= L dropped, creation date, fallback to the cutoff) are in R20-15-dev.md, and all of them die.

## Findings
- **LOW: a timezone-aware B crashes verify.** `_date_text` accepts "2026-10-16T00:00:00+05:30" (from the index or a matching correction file). `new_action_window` then raises `TypeError: Cannot compare tz-naive and tz-aware timestamps` at `b < cutoff`, so verify does not give the single failure line item 4 asks for. It does not fail open: the run stops with a traceback, and `main` exits non-zero. snapshot() never writes such a value; only a hand edit could. Fix: in `_date_text`, reject a value with a tz (or `tz_localize(None)`) and treat it as "wrong". Pinned by the strict xfail test above.
- **INFO 1 (the gap the brief already reports, made concrete):** for a symbol with a NEW action, ADJ_* differences are admitted unreproduced. So a late-published action dated <= B (item 5) on that same symbol is caught only if a factor-derived feature column also changes. In this world features_fno's fut_oi does. For a stock with no F&O rows, the late action would pass. This strengthens the case for DEV-A's ~25-line `check_adjusted` follow-up.
- **INFO 2:** B is the bhavcopy's last date when the snapshot is taken, not the date the adjusted files were built. If adjust_prices had not been re-run since an earlier bhavcopy date, an action between the two would be treated as already in the baseline. The guard would then raise a false alarm, which is the safe direction.
