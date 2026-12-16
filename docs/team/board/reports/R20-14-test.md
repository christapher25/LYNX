APPROVED

Task: R20-14
Role: TESTER
Branch: row20/refresh-guard-baseline (tested detached at bde3752)
Head SHA: bde3752
Tester branch SHA: ccd9698 (tester/R20-14, one commit on bde3752: tests/test_R20-14_tester.py (new) and tests/test_R20-10_tester.py (stale test updated, as LEAD asked); staged by explicit path)
Result: APPROVED (part 1). Part 2 is report-only: DEV-A's four cases are confirmed, plus one wider gap, all for LEAD and the owner.
Date: 2026-12-08

## Part 1: the guard command
- `downstream_commands` gives exactly `python -m scripts.history_guard verify --skip-db --expected-fills docs/agent-team/corrections/2026-12-08_guard_expected_fills.json`. There is no --expected-changes, no --expected-reparse and no exemption. GUARD_CORRECTIONS is removed.
- The fills file loads with history_guard.load_fills: cutoff 2026-09-29, features_flows, 2026-09-28 and 2026-09-29.
- Mutant: --expected-changes put back is killed by DEV-A's two pin tests.
- Code paths: there is no other reference to the old corrections or fills files (only old board reports mention them). scripts/history_guard.py is unchanged.

## Part 2: the new-action rule on a baseline that already holds a reached post-cutoff split (confirmed independently)
| case | today | TESTER check |
|---|---|---|
| (a) nothing new, and more sessions | passes | confirmed (DEV-A's tests pass) |
| (b) second SPLIT of SPLT | delivery and fno units FAIL with check (c): a false alarm | confirmed; also with a BONUS as the second action (same failure, adjusted still admitted) |
| (b) control: the FIRST split of a stock with nothing in the baseline (OTHR) | admitted, derived "reproduced" | the R20-13 rule still works |
| (c) the announced BONS bonus is reached (SPAL / KAPSTON) | admitted | confirmed |
| (d) wrong pre-cutoff ADJ_CLOSE of SPLT | passes | confirmed; ADJ_VOLUME x1.5 also passes |
| (d) wider, NEW: wrong pre-cutoff ADJ_CLOSE of BONS, which has only an ANNOUNCED, unreached action | **passes** | new_action_symbols counts any action with ex_date > cutoff and a factor, whether reached or not. Today that covers SPAL and KAPSTON (ex 2026-12-10) and any stock with an announced split or bonus, not only INTERARCH and TECHM. |
| (d) control: a raw VOLUME change in SPLT's adjusted file | fails | the allowance covers ADJ_* only |
| (d) control: a wrong delivery_qty_ratio_20d of SPLT (relative error 1e-6) | fails | still caught, but through check (c), the same check behind the (b) false alarm, so the reason line is not specific |

What this means for LEAD and the owner (no guard change was made):
- (b): any further split or bonus of INTERARCH or TECHM stops the refresh until it is cleared by hand.
- (d): every ADJ_* column of every symbol with a post-cutoff factor action, reached or only announced, is effectively unguarded.
- DEV-A's suggested direction would close (b) and most of (d): count only actions newer than the SNAPSHOT (or absent from its action list). To close the announced-only part as well, also require the action to be reached (adjust_prices.split_reached_actions), which matches what adjust_prices applies after R20-13.

## Stale test (LEAD's request)
- test_R20-10_tester.py::test_chunk_ending_today_means_already_current asserted the pre-R20-11 rule. I split it into two tests:
  - test_chunk_ending_yesterday_means_already_current: the original intent under the current rule.
  - test_chunk_ending_today_is_ignored_with_a_warning_and_the_step_runs_from_start: R20-11 follow-up A. The step runs from --start 2026-11-09, and a WARNING names the ignored chunk.
- Mutant: R20-11's "end >= today is ignored" rule removed is killed by the new test.
- test_R20-10_tester.py: 10 passed.

## Commands and results
- `pytest tests/test_R20-14_tester.py`: 6 passed (62 s).
- `pytest tests/test_R20-10_tester.py`: 10 passed.
- DEV-A's test_R20-14_guard_baseline.py: passes; the pin tests also pass in the mutant check.
- Invariants: pre-commit hook on ccd9698 gave `841 passed`.
- Full tests/ suite: NOT run yet. Free RAM was 2.1 GB (below the 3 GB rule). I started the run by mistake, saw the reading and stopped it at once. It will run when RAM allows.

## Flakiness
Not repeated: the investigation tests take about 60 s each run, and they assert today's guard behaviour deterministically (fixed synthetic world).
