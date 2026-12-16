Task: R21-5
Role: DEV-A
Branch: row21/m3-datafix-rerun
Head SHA: 8e92af0
Result: READY
Date: 2026-12-07

## Cache inventory (item 1): what an untagged M3 run reads, its key, where the tagged run will put it
| # | cache | where now | key covers | prices/features? | tagged datafix run |
|---|---|---|---|---|---|
| 1 | M1b candidate table `candidates_cliff200_<d0>_<d1>_<key>.parquet` | READ from data/processed/m1b/ (run_m3/run_m2 never build it; SystemExit if missing) | code of gates.io/liquidity/override_gates, vanta.m1/m1b, build_candidates, liquidity_rank_frame + `_stat_fp`(universe dir, ADJUSTED dir, circuits dir, fno dir) (name, size, mtime_ns) + cliff + date grid | YES (liquidity rank = turnover from ADJ_CLOSE*ADJ_VOLUME; momentum from adjusted prices) | BUILD into m3_datafix/ via run_m1b.build_candidates with run_m1b.M1B_DIR / run_m1.M1_DIR pointed at m3_datafix/ |
| 1a | liquidity rank `liquidity_rank_<start>_<fp>` (sub-cache of 1) | m1b/, with a FALLBACK to m1/liquidity_rank_* chosen by an mtime heuristic | stat(ADJUSTED dir) + gates/liquidity code | YES | m3_datafix/ only; the m1/ fallback is disabled for a tag |
| 2 | hold labels `labels_hold/h{h}_cliff200_hold_<fp>/<SYM>_<key>.parquet` | READ AND WRITTEN in data/processed/m3/ ("shared by every tag") | symbol, dates, horizon, k, terminal kwargs, label code version, stat(adjusted/<SYM>, circuits/<SYM>) | YES | m3_datafix/labels_hold/... |
| 3 | feature panel `features_<key>.parquet` | m3[_tag]/ (already per tag) | feature code + block defs + stat(block paths + ADJUSTED dir) + candidate cache NAME + request rows | YES | m3_datafix/ (already) |
| 4 | B1 scores, fold report, leak report | m3[_tag]/ (already per tag) | - | YES | m3_datafix/ (already) |
| 5 | regime posterior `regime_h{h}_{end}_{fp}` | READ AND WRITTEN in m1b/ | stat(raw/indices, flows/fii_flows, breadth/universe_breadth, raw/macro/usdinr) + vanta/regime.py | INDIRECTLY: universe_breadth is built from adjusted prices (features/blocks/breadth.py uses ADJ_*) | m3_datafix/ |
| 6 | Nifty 50 closes `nifty50_close_<stat(raw/indices)>` | m1b/ | stat(raw/indices) | NO: raw index files, not adjusted by corporate actions | may stay read from m1b/ (read-only); I would still write any rebuild to m3_datafix/ |
| 7 | terminal values (`vanta.labels.load_terminal_values`) | to check | - | to check | - |
| 8 | cell fingerprint | globs m1b/candidates_cliff200_*.parquet | - | - | glob m3_datafix/ instead |
| 9 | tuned B1 params | committed constant vanta.m3.B1_HOLD_PARAMS_BY_HORIZON | - | - | used as is (no --tune for a tag) |

## Two questions for LEAD before I build part A (NOTE-DEV-A-20261116-1600.md)
1. Label maturity. `--end 2026-09-30` limits decision dates only. Prices on disk now run to about 2026-11-13, so hold labels whose horizon ends after 2026-09-30 now mature on real post-cutoff bars (h=60: decision dates from about early July; h=20: from about early September). In the original run those were immature or NO_DATA. Then the re-run would differ from the recorded run in more than the 297 corrections. Should the tagged run cap the session calendar and price bars at 2026-09-30, so labels, matured_at and fold schedule see exactly what the original saw? This is result-affecting, so I will not guess.
2. Premise of item 4. Caches 1, 2, 3, 5 are already keyed by (size, mtime_ns) of the price/feature files, so a tagged run on rewritten prices would NOT silently reuse old labels; the test as written would pass on the current code. The real defects of a tagged run today are: (i) it writes hold labels into the shared data/processed/m3/labels_hold; (ii) it needs m1b/ candidates and regime caches, which it cannot build, so someone would have to rebuild m1b/ (writing there); (iii) the keys are stat-based, not content-based; (iv) the m1/ liquidity-rank fallback uses an mtime heuristic. Proposal: the "fails on current code first" guard test becomes a PATH-ISOLATION test (record every path read or written under data/processed by a tiny tagged fixture run; assert none is under m3/, m1b/, m1/, m2/, baselines/; on the current code it fails because labels go to m3/labels_hold and candidates come from m1b/). I would keep the two-price-fixtures test as well, as a regression check. OK?

## Handoff (context is long; asking LEAD to restart this tab)
- Branch row21/m3-datafix-rerun exists, clean, no commits. Next: answers to Q1/Q2, then the tests first (path isolation, untagged path set unchanged, report path/header, --end), then a `_TaggedCaches` switch in run_m3 (M1B_DIR/M1_DIR pointed at m3_<tag>/ for candidates, liquidity rank and regime; hold_label_dir under m3_<tag>/; fingerprint glob). Then `--end` allowed for a non-mechanics TAGGED run only (today refuse_schedule_overrides and main() refuse it); report path/header/comparison block; then part B (scripts/count_row21_affected_trades.py, read-only).
- Part B does not depend on the questions and can start independently.
- Earlier tasks: R21-3 (f04da58), R20-12 (92526cb) APPROVED by TESTER, each with one low finding pinned by an xfail; R21-4 (483f315) READY, real-data guard run skipped while the data_refresh job runs.

## Part B (commit 9aa0287): real-data run, read-only, 2026-11-16 16:34
`python -m scripts.count_row21_affected_trades --approved <R21-3 dry-run approved file> --out <scratchpad>/affected/affected_trades.md`. Outputs are outside the repo: C:\Users\chris\AppData\Local\Temp\claude\d2ffad4de72a15c7\c2aecae3-8002-4f67-9358-c4f98e0891b2\scratchpad\affected\ (affected_trades.md, .counts.csv with whole and judged windows per arm, .csv with the 22 spanning trades).
- Inputs: 295 approved entries dated <= 2026-09-29 (297 less 2 after the cutoff); the 44 held, listed separately. Floor run only. Judged window: M2/M3 from each cell's meta first_judged_week; M1/M1b from vanta.m1.OOS_START 2013-01-01 (they have no meta files).
- M1/M1b logs record no entry or exit dates, so their window = next session .. +h-1 sessions. That is the maximum window (barrier labels may exit earlier), so their spanning count is an upper bound. M2/M3 use the recorded entry_date and label_end_date.
- Interpretation of "contains": the closed window [entry, exit] contains the ex-date. A separate column counts trades whose entry IS the ex-date (both legs post-action, so the return is unaffected in fact): 0 everywhere.

Judged window, summed over arms (gated = a/b/c or gate_age/gate_age_regime/v4; ungated = the comparator; M2 sums its atr and hold variants):
```
                                    total  in_symbol  before_ex_date  spanning_ex_date  lookback_contains_ex_date
M1  5   gated   approved   4800  780  234  0  100 | held 4800  102   2 0 0
M1  5   ungated approved   7170 1214  475  0   56 | held 7170  123  25 0 0
M1  20  gated   approved   5285  853  268  0   98 | held 5285  113   2 0 0
M1  20  ungated approved   7170 1214  475  0   56 | held 7170  123  25 0 0
M1b 5   gated   approved    205   50   17  0   16 | held  205    5   0 0 0
M1b 5   ungated approved   7170 1214  475  0   56 | held 7170  123  25 0 0
M1b 20  gated   approved    452   93   41  0   22 | held  452   13   0 0 0
M1b 20  ungated approved   7170 1214  475  0   56 | held 7170  123  25 0 0
M2  5   gated   approved    432   86    5  0    7 | held  432    0   0 0 0
M2  5   ungated approved  10440 2422  626  0   92 | held 10440 138  36 0 0
M2  20  gated   approved   2151  539  107  0   97 | held 2151   18   3 0 0
M2  20  ungated approved  10440 2272  546  4  228 | held 10440 186  70 0 0
M2  60  gated   approved   4543 1043  268  0  157 | held 4543   65   5 0 0
M2  60  ungated approved  10440 2256  556  9  228 | held 10440 152  50 0 0
M3  5   gated   approved     97   25    8  0    8 | held   97    0   0 0 0
M3  5   ungated approved   5220 1161  248  0  104 | held 5220   48  17 0 0
M3  20  gated   approved    300   79    8  0   40 | held  300    7   1 0 0
M3  20  ungated approved   5220 1052  157  2  116 | held 5220   89  37 0 0
M3  60  gated   approved   4106  782  111  0   65 | held 4106   51   2 0 0
M3  60  ungated approved   5220 1058  122  3  105 | held 5220   68  17 0 0
```
Headline: published trades whose holding window contains an APPROVED ex-date (the label itself saw the move): whole window 22 (M2 16 over its two variants, M3 6); judged window 18 (M2 13, M3 5). ALL in the ungated comparator; 0 in every gated arm of M1, M1b, M2 and M3. HELD list: 0 spanning trades anywhere. The bigger exposures are price LEVELS (trades decided before an approved ex-date, whose adjusted prices get rescaled; this changes returns only through features and scores, not the trade's own label) and feature look-backs (the 252-session look-back contains an approved ex-date).

Part B tests: tests/test_count_row21_affected_trades.py, 9 passed (failed at collection before the module). Mutations, restored, tree clean:
- (c) a trade ending the session before the ex-date counted as spanning -> test_counts_for_a_hand_built_log, test_m1_style_log_without_dates_derives_the_window, test_trade_csv_lists_spanning_published_trades_with_factor_and_y_net
- (d) held merged into approved -> 5 tests, incl. test_held_symbols_are_kept_separate

## Next: part A
LEAD answered NOTE-DEV-A-20261116-1600: a required `--data-end` cap with tag datafix, and a fail-first path-isolation test. Part A not started; head 9aa0287 has part B only. (Superseded: part A is done, see below.)

## Part A, step 1: the original run's data end (evidence for `--data-end`; LEAD answer 1), 2026-11-16 16:50, read-only
- `data/processed/m3/meta_h{5,20,60}_floor.json`: `end` = 2026-09-30 in all three. In the judged run `--end` is refused (refuse_schedule_overrides and main()), and run_cell sets `end = sessions[-1]` when no `--end` is given. So `end` IS the last session on disk when the cells ran: **2026-09-30**. The meta files are dated 2026-11-02 08:47; the data on disk then ended 2026-09-30.
- logs/run_m3.log (main checkout), score stage 2026-11-02 11:23-11:45: "165,543 candidates 2010-01-08..2026-09-25; 11 folds, first test 2015-01-01" for h=20, 60 and 5. The last candidate week 2026-09-25 is the last Friday on or before 2026-09-30.
- Saved cells: the last scored week is 2025-12-26 for every horizon (11 folds, test years 2015-2025; 2026 is not a complete test year, so it is never scored). Newest entry_date 2025-12-29; newest label_end_date 2026-01-02 (h=5), 2026-01-27 (h=20), 2026-03-24 (h=60). fill_status in every floor cell: FILLED 108,762, NO_FILL_UPPER_LOCK 12, NO_FILL_NO_TRADE 6, no NO_DATA.
- So `--data-end 2026-09-30` (LEAD expected 2026-09-29 or 2026-09-30).
- Consequence worth knowing: every label in the saved cells, and every training label of the last fold (test 2025, embargoed before 2025), matured before 2026-03-24, well inside the cap. So the cap cannot change any judged number. It only stops post-2026-09-30 bars from entering any intermediate cache. I will still implement it as ordered (required with tag datafix, refused without a tag, stated in the report header).

## Part A: done (commit 7ebdc52; branch contains main d894e5c, rebase a no-op)
Only scripts/run_m3.py changed (no change to run_m2.py, run_m1b.py, vanta/ or docs/vanta/).
- **Routing (item 1).** `route_inputs(tag, mechanics)` runs at the start of every stage (tune, score, cell, report). For an untagged or mechanics run it sets `run_m1b.M1B_DIR = data/processed/m1b`, exactly what `load_candidates` did before, and leaves `run_m1.M1_DIR` alone. For a tagged non-mechanics run, both `run_m1b.M1B_DIR` and `run_m1.M1_DIR` point at `m3_<tag>/inputs`. So:
  - the candidate table is BUILT there with M1b's own `build_candidates` and `_candidate_key` (same code path), or read back from there;
  - the liquidity rank is built there, and its mtime fallback can only see that directory;
  - the regime posterior and the Nifty-50 cache are built there;
  - hold labels go to `m3_<tag>/labels_hold/...`;
  - the cell fingerprint globs the candidate table from the routed directory;
  - the feature panel and scores were already per tag, and the feature build reads data files directly (no shared cache).
- **Cap.** `--data-end` caps the session calendar (`capped_sessions`). `capped_bars` wraps the label loader `scripts.report_nel_coverage.load_symbol` so no bar, ATR value, circuit hit or published day after the cap reaches a label. Features are point-in-time at decision dates <= the cap, so they never read later rows.
- **Arguments (`check_args`, before any data is read):**
  - `--data-end` needs a tag; tag datafix needs `--data-end`.
  - No `--tune` for datafix.
  - `--end` is allowed in a tagged run with `--data-end`, only up to `--data-end`; untagged judged runs still refuse `--end`.
  - `refuse_schedule_overrides` still refuses first-year, train-years, val-years and max-folds for every non-mechanics run.
- **Report.** `report_path(tag)` gives `logs/m3_report_<tag>.md`; the untagged path is unchanged. With tag datafix the report opens with LEAD's block: the `--approved` file path and its sha256, 297 applied, 44 held, the original report kept, the data-end cap, and the known bounded difference for actions after the cap. It ends with "## Original vs data-corrected (judged cells)": for each judged row of the original `data/processed/m3/m3_go_table.csv` (read-only), c2 FDR, c3 worst year, c4 publication rate, c5 diff, c1 and GO, original / new.
- **Untagged behaviour (item 3).** Every path an untagged run reads or writes is the same expression as before: m1b candidate and regime caches, m3/labels_hold, m3/ outputs, the same fingerprint inputs and logs/m3_report.md. Pinned by test_untagged_routing_is_unchanged and test_a_mechanics_check_keeps_todays_routing.
- **Small API note.** The stage functions still call `load_candidates(sessions)` and `build_hold_labels(cands, h, sessions, terminal)`, because tests/invariants/test_m3_invariants.py stubs those signatures. The tag and mechanics flag come from the routing state set by `route_inputs`; explicit keyword arguments override it.

### Tests (tests/test_run_m3_datafix.py, 16; 15 failed before the code, the untagged-report test passed on both)
- path isolation (fail-first), with stubbed builders recording every directory they were pointed at
- untagged routing unchanged; mechanics routing unchanged
- two price fixtures never share labels (real build_labels + hold label code with a fake loader)
- data-end caps calendar and bars
- 8 argument-rule cases; `--end` respected for the tagged judged run
- tagged report path, header and comparison (original number shown, original table untouched); untagged report has no datafix block
- Related suites: tests/test_m3_toy.py, test_m3_invariants.py, test_m2_run_driver.py, test_m2_driver.py, plus both R21-5 files: 133 passed. Pre-commit invariant suite on 7ebdc52: passed.

### Mutation proofs (restored, tree clean)
- (a) tagged run uses the shared label dir -> test_tagged_run_never_touches_the_shared_directories
- (b) tagged report path = logs/m3_report.md -> test_tagged_report_path_header_and_comparison
- (c), (d): part B, above.

## For LEAD
### Small real-data check (main checkout, before the real jobs; minutes, plus the first liquidity-rank build)
Snapshot `dir /s /b data\processed\m3 data\processed\m1b data\processed\m1 > before.txt`, then:
`python -m scripts.run_m3 --score --horizon 5 --tag chkfix --data-end 2012-12-31 --end 2012-12-31`
Expected:
- the log shows "tag chkfix: building the candidate table from the data on disk into ...\m3_chkfix\inputs", the liquidity rank and labels being built, and label chunks under m3_chkfix\labels_hold;
- then it stops with "no complete fold in this window". This is expected: the fixed 4/1/1 schedule needs a full test year, and only a mechanics check may shorten it, but a mechanics check keeps today's shared routing by design;
- no "reusing cache" line naming a file under m3\, m1b\ or m1\;
- the same `dir` afterwards gives an identical listing for m3, m1b and m1.
Delete data\processed\m3_chkfix afterwards if you like (nothing reads it).

### Job entries for the allowlist (yours to add; all with `--tag datafix --data-end 2026-09-30 --end 2026-09-30`)
| name | module and arguments | expected time |
|---|---|---|
| m3fix_score_h20 | `-m scripts.run_m3 --score --horizon 20 --tag datafix --data-end 2026-09-30 --end 2026-09-30` | run FIRST: builds the candidate table and liquidity rank (est. 0.5-1.5 h, not measured), then labels (minutes) and scoring (about 15-20 min in the original) |
| m3fix_score_h60 | same with `--horizon 60` | about 0.5 h |
| m3fix_score_h5 | same with `--horizon 5` | about 0.5 h |
| m3fix_h20_floor, m3fix_h20_zero, m3fix_h60_floor, m3fix_h60_zero, m3fix_h5_floor, m3fix_h5_zero | `-m scripts.run_m3 --horizon H --impact {floor,zero} --tag datafix --data-end 2026-09-30 --end 2026-09-30` | about 10-30 min each (the first per horizon builds that horizon's regime cache) |
| m3fix_report | `-m scripts.run_m3 --report --tag datafix --data-end 2026-09-30 --approved <the committed approved file from R21-3>` | minutes (runs the invariant suite for criterion 1) |
Order: after the row 21 apply, re-adjust and rebuild, and after the guard passes. Score h20 first, then the other scores, the cells, the report.

### Points where I differ from or add to the brief
1. `--end` is allowed for a non-mechanics TAGGED run with `--data-end`, up to `--data-end`; the brief needs `--end 2026-09-30` for datafix, which today's code refuses.
2. The `--approved` option on `--report` supplies the file name and sha256 for the header. Without it the header says "NOT GIVEN".
3. Any tagged non-mechanics run (not only datafix) is now isolated, per item 1 ("with a non-empty tag and without --mechanics-check"). A mechanics check keeps today's routing, so it cannot be used to test isolation on real data (see the check above).
4. Terminal values (`vanta.labels.load_terminal_values`) are read from the universe snapshots and adjusted files on disk, with no cache. After the rebuild they reflect the corrected prices, as intended. The delisting rule uses the newest snapshot's cutoff, which the 2026-11 data refresh could move. That is bounded (it only affects symbols delisted between the two cutoffs) and is noted here rather than capped.


## Round 1 (2026-12-07): head 8e92af0, Result: READY
Commits: 2850b37 forward merge of main (2abbf74) into row21/m3-datafix-rerun (no rebase, no conflicts); 8ab445a the fixes.
TESTER and verify reports for R21-5 did not exist when I started (only R21-5-dev.md), so this round covers LEAD's items 1-4.

1. route_inputs: an isolated run now also sets run_m1b's OWN M1_DIR to m3_<tag>/inputs, so liquidity_rank_frame's mtime fallback can never read m1/liquidity_rank_*. A non-isolated route sets run_m1b.M1_DIR back to config.PROCESSED_DATA_DIR/"m1", its import-time value, which undoes an earlier isolated route in the same process. run_m1.M1_DIR is still left as it is for untagged runs.
2. --data-end in the keys, isolated runs only:
   - capped_bars records the cap in _ROUTE["data_end"] and restores it in finally.
   - hold_label_dir appends `_end<YYYY-MM-DD>` to the chunk directory.
   - score_stem/scored_name append `_end<date>` to the scored outputs. run_score's skip check and write_outputs stem, run_cell, load_b1_scores and report()'s fold_report lookup all use the same stem.
   - Untagged and mechanics runs keep their exact existing directory and file names (tests pin this).
3. main merged. TESTER's two strict xfails in tests/test_R21-5_tester.py now XPASS, so TESTER must remove the markers (I did not edit that file):
   - test_isolated_liquidity_rank_never_falls_back_to_shared_m1
   - test_changing_the_cap_within_a_tag_does_not_reuse_chunks
   I ran TESTER's file from a scratch copy of tester/R21-5 33f7966: 2 XPASS(strict), the rest pass.
4. datafix_lines now says "Differs from logs/m3_report.md in the input data: mainly 297 ...". It adds one sentence: the 2026-11-11 correction (AASTHA bonus ex 2026-09-28 and 112 dividends), circuit bands for 2026-09-28 and 2026-09-29 filled late (1,343 allowed guard differences), and corporate actions dated after 2026-09-29 added. The existing header test did not pin "only", so a new test pins the new wording and the absence of "only in the input data".

Tests added (tests/test_run_m3_datafix.py, test_r1_*, 12):
- isolated route sets run_m1b.M1_DIR; untagged after isolated points back to m1
- chunk dir carries the cap (two caps give two dirs); untagged chunk key ignores the cap; cap key restored after an exception
- scored_name with and without the cap
- run_score skip needs the same cap; untagged skip unchanged
- the cell loads its own cap's scored file; report() reads its own cap's fold report
- datafix wording
Six of these failed before the fix. The others are regression guards. The fixture now also pins run_m1b.M1_DIR and _ROUTE.

Mutation proofs (applied to scripts/run_m3.py, run, restored with git checkout; git status clean):
- (1) run_m1b.M1_DIR not set: test_r1_isolated_run_points_run_m1b_own_m1_dir_at_its_inputs
- (2a) chunk key without the cap: test_r1_hold_label_dir_carries_the_active_cap_for_an_isolated_run
- (2b) scored stem without the cap: test_r1_score_skip_needs_the_same_data_end
- (2c) report reads the old fold_report name: test_r1_report_reads_the_fold_report_of_its_own_cap
- (4) old "only" wording: test_r1_datafix_text_does_not_claim_only_the_297
In each run, TESTER's xfail whose fix is still present stays XPASS(strict) and shows as FAILED. The one whose fix the mutant removed goes back to xfail.

Commands:
- python -m pytest tests/test_run_m3_datafix.py tests/test_count_row21_affected_trades.py tests/test_m3_invariants.py tests/test_m3_toy.py tests/test_m2_driver.py tests/test_m2_run_driver.py -q → 144 passed
- the pre-commit hook ran tests/invariants: passed

Differences from the brief and notes for LEAD:
- Renamed outputs for an isolated run: scored_/fold_report_/... files are b1hold_h<H>_end<data_end>.*, and chunks go in ..._hold_<fp>_end<data_end>/. For the real datafix run the end date is 2026-09-30.
- No real run here. The long-job command from my earlier section is unchanged.

Items 5 and 6 (added by LEAD after 8ab445a), commit 8e92af0:
5. Part B headline above now reads "whole window 22 (M2 16 over its two variants, M3 6); judged window 18 (M2 13, M3 5)". This is a report change only.
6. datafix_lines: the "known, bounded difference" line now adds "Also, terminal values are not capped at --data-end, so the delisting rule uses the newest universe snapshot and can move only symbols delisted between 2026-09-30 and the refresh." New test test_r1_item6_header_says_terminal_values_are_not_capped failed before the change and passes after. tests/test_run_m3_datafix.py: 28 passed; the pre-commit invariant suite passed.
