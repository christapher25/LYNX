Task: R21-2
Role: DEV-A
Branch: row21/reparse-proposal
Head SHA: 23597ce
Result: READY
Date: 2026-11-12

63ff086 = 5d3965c (the task commit) + merge of main 28448dd. Merge of main only, no content change since 5d3965c. Changed files vs main: scripts/propose_corp_action_reparse.py and tests/test_propose_corp_action_reparse.py (new), nothing else. No rebase used.

## Commands run
- python -m pytest tests/test_propose_corp_action_reparse.py -q -> 26 passed (before and after the merge). The task commit's pre-commit hook passed the invariants; the merge commit did not trigger the hook, so TESTER runs the full suite.
- Mutation proofs (at 5d3965c; each applied, tests run, file restored, tree clean): M1 session ON the ex-date as prev -> test_T5_prev_is_strictly_before_the_ex_date_and_ex_session_is_on_it (+4 more); M2 list unchanged rows -> test_T6_unchanged_factor_is_counted_not_listed_and_value_to_value_is_a_change (+1); M3 drop the 10-day gap rule -> test_T4_a_gap_of_more_than_ten_days_is_no_price; M4 compare lose against the old factor -> both test_T3 lose tests.
- REAL read-only run (RAM 5.2 GB, no pytest or job running at the time; writes only the two output files; data\ untouched, git tree clean):
  python -m scripts.propose_corp_action_reparse --out-dir C:\Users\chris\PycharmProjects\LYNX-team\out\R21-2
  exit 0, generated_from_commit 63ff0868b266b5731771bd2b02c8a008642adacc. Outputs: out\R21-2\proposed_changes.json (161 KB) and proposed_changes.md (59 KB).

## Totals (exactly what LEAD expected: 337 gain + 4 lose + 0 change)
- rows scanned 36,836 in 3,132 files; unchanged factor 36,495 (of which another parsed field differs: 0); proposed changes 341.
- by kind x check: gain/consistent 284, gain/inconsistent 10, gain/no_price 43, lose/consistent 4. change 0.
- by action_type: split 337, bonus 4. by year of ex-date: 2006 22, 2007 35, 2008 38, 2009 18, 2010 29, 2011 7, 2012 8, 2013 9, 2014 10, 2015 10, 2016 8, 2017 5, 2018 8, 2019 1, 2020 4, 2021 8, 2022 23, 2023 25, 2024 30, 2025 26, 2026 17.
- no_price (43): gap_gt_10_days 33, no_prev_session 10 (no adjusted file / no_ex_session: 0).
- same_day flag set on 17 changes (a factor-bearing row shares the ex-date).
- The 4 bonuses that lose a factor are all consistent (price did not drop by the old factor).

## For the owner's reading: the 10 inconsistent gains
Nine of the ten are also same_day, and their observed ratio is well BELOW the new split factor, which is what a split plus a bonus on the same day looks like (the proposal lists the split factor only; the other row already carries its own factor):
360ONE 2023-03-02 (new 0.5, observed 0.249), BAJAJFINSV 2022-09-13 (0.2 vs 0.104), BAJFINANCE 2025-06-16 (0.5 vs 0.101), BESTAGRO 2026-01-16 (0.1 vs 0.068), CGCL 2024-03-05 (0.5 vs 0.30), DANGEE 2022-09-06 (0.1 vs 0.069), EASEMYTRIP 2022-11-21 (0.5 vs 0.15), FCL 2025-10-31 (0.5 vs 0.12), SHRENIK 2020-10-08 (0.5 vs 0.183).
Checked in the stored files: each of the nine has a same-day bonus that already carries its own factor (360ONE Bonus 1:1 0.5, BAJAJFINSV 1:1 0.5, BAJFINANCE 4:1 0.2, BESTAGRO 1:2 0.667, CGCL 1:1 0.5, DANGEE 1:2 0.667, EASEMYTRIP 3:1 0.25, FCL 4:1 0.2, SHRENIK 2:1 0.333), and split factor x bonus factor matches the observed ratio (e.g. 360ONE 0.5 x 0.5 = 0.25 vs 0.249; BAJFINANCE 0.5 x 0.2 = 0.10 vs 0.1005; BAJAJFINSV 0.2 x 0.5 = 0.10 vs 0.104). So these look like plain split + bonus days, not parser errors; the owner decides.
One is not same_day: JINDALSTEL 2008-01-21, split Rs 5 -> Re 1 (new 0.2, observed 0.1465).
The check band (0.25) only sorts the list; I did not approve or reject any line. The full list, worst first, is in proposed_changes.md.

## Differences from the brief
- The injected parser is parser(raw_subject, face_value) -> Reparse(factor, fields) so the "factor unchanged but another parsed field differs" count can be given (it is 0 on the real files). The default is parse_subject then adjustment_factor, as the ingester does.
- no_price rows carry a reason (no_adjusted_file, no_prev_session, no_ex_session, gap_gt_10_days, bad_close, no_ex_date); when both sessions exist their dates and closes are still recorded.
- An unreadable or duplicate-key file exits 1 and nothing is written.
- Default --out-dir is config.LOG_DIR/row21; the real run passed --out-dir explicitly.

---

## Round 1 (DEV-A, 2026-11-12 14:46)
Head SHA: 1882509 (one commit on top of 63ff086; allowed paths only: scripts/propose_corp_action_reparse.py, tests/test_propose_corp_action_reparse.py). Result: READY.

### Changes
1. (required) A NaN, infinite or zero previous close, a NaN or infinite ex close, or a non-finite ratio no longer crashes the run: the row is no_price with reason bad_close; prev_close / ex_close / observed_ratio are written as null where not finite (a finite close of the pair is still written). The JSON stays strict (allow_nan=False).
2. (required) A new factor that is zero, negative or infinite -> no_price with reason bad_factor, no division; new_factor is written as null when not finite. A NaN factor from a parser is treated as "no factor" (nothing to propose). The shipped parser never produces these; it only matters for an injected parser.
3. (required) Two fields on every proposed change, `check` unchanged: combined_factor = product of the NEW factors of ALL of the symbol's rows on the same ex-date that have a new factor (this row included; a lose row contributes nothing; null if nothing on the day has a new factor) and check_combined = the same 0.25 band against combined_factor (against 1 when it is null); no_price when check is no_price or the combined factor is not a positive finite number. Markdown: two new columns, a second totals table "By kind and check_combined", and the sort is now check_combined inconsistent/no_price first, then same_day, then the rest. JSON totals gain by_kind_check_combined.

### Commands and results
- python -m pytest tests/test_propose_corp_action_reparse.py -q -> 44 passed (26 old + 18 new; the new ones failed before the code). Pre-commit hook: invariants passed.
- The tester's tests (tester/R21-2 b4c9f03, tests/test_R21-2_tester.py, run from a temporary copy, not committed): 10 passed, including test_new_factor_zero_does_not_crash_the_run, test_infinite_close_does_not_crash_the_write and test_nan_close_on_the_previous_session_is_no_price.
- Mutations (applied to a backed-up file, tests run, file restored byte-identical, tree clean after each):
  - M5 OLD factors of the other rows in the combined product -> test_R1_split_with_a_same_day_bonus_gain_is_consistent_when_combined (the first test, as the brief says; 8 tests fail in all).
  - M6 remove the bad_close guards -> test_R1_a_non_finite_or_zero_close_is_no_price_bad_close_and_the_run_completes and test_R1_the_finite_close_of_a_bad_pair_is_still_written.
  - M7 remove the bad_factor guard -> test_R1_a_zero_negative_or_non_finite_new_factor_is_no_price_bad_factor.
  - M8 sort by check instead of check_combined -> test_R1_the_markdown_has_the_new_columns_a_second_totals_table_and_sorts_by_combined (the first version of that test passed by alphabetical luck; the symbols were renamed so the order really tests it).
  - M9 check_combined compared with the row's own factor -> test_R1_split_with_a_same_day_bonus_gain_is_consistent_when_combined and 3 more.
- REAL read-only run, repeated (overwrites the files in the team folder under out, R21-2; data folder untouched, git tree clean; RAM 4.9 GB, no suite running):
  python -m scripts.propose_corp_action_reparse --out-dir C:/Users/chris/PycharmProjects/LYNX-team/out/R21-2 -> exit 0, generated_from_commit 18825093d4e305d5eba2ee23d07a9e4e0bcf42b5.

### Totals (341 proposed = 337 gain + 4 lose + 0 change; 36,836 rows, 3,132 files, 36,495 unchanged factor, other-field differences 0)
| kind | check: consistent | inconsistent | no_price | check_combined: consistent | inconsistent | no_price |
|---|---|---|---|---|---|---|
| gain (337) | 284 | 10 | 43 | 293 | 1 | 43 |
| lose (4) | 4 | 0 | 0 | 4 | 0 | 0 |

- The 9 split + same-day-bonus days move from inconsistent to consistent under check_combined (360ONE, BAJAJFINSV, BAJFINANCE, BESTAGRO, CGCL, DANGEE, EASEMYTRIP, FCL, SHRENIK), as LEAD predicted.
- The one remaining inconsistent line is JINDALSTEL 2008-01-21 (split Rs 5 -> Re 1, new 0.2, combined 0.2, observed ratio 0.1465, not same_day); it goes to the owner as it is (not investigated in code, per the brief).
- no_price (43) reasons: gap_gt_10_days 33, no_prev_session 10 (unchanged).
- Not done, per LEAD: JINDALSTEL not investigated; rows after the history cutoff stay in the list.
- Main has not moved since 28448dd, so 1882509 is a normal commit on top of the earlier merge commit 63ff086; no new merge was needed.

---

## Merge of main (DEV-A, 2026-11-12)
Head SHA: 23597ce. Result: READY. Merge of main only, no content change since 1882509.
Command: git merge main (91790e9) on row21/reparse-proposal: clean, no conflict, no rebase. It brought in R20-9's files only (run_data_refresh changes and tests).
Checks: python -m pytest tests/test_propose_corp_action_reparse.py -q -> 44 passed. git diff --stat main...HEAD: the same two files as before (scripts/propose_corp_action_reparse.py, tests/test_propose_corp_action_reparse.py). Tree clean.
All three reviews were issued for 1882509 (TESTER APPROVED, SECURITY CLEAR, VERIFIER APPROVED); light re-issues are needed for 23597ce. The merge commit did not run the pre-commit hook; TESTER runs the invariant suite.
The real run in out/R21-2 was made at 1882509 (generated_from_commit 18825093d4e305d5eba2ee23d07a9e4e0bcf42b5); the merge changed no code, so it still stands.
