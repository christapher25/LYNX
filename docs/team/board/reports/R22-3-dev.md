# R22-3 dev report (DEV-A, 2026-12-09)
Branch row22/m4-runner, from main e1f1400. Head **98d3471**: tests bcaf4ab first, then the code 98d3471.
New files: vanta/m4.py, scripts/run_m4.py and tests/test_R22-3_m4_runner.py. The M3 code and every other shared file are unchanged; a test runs `git diff e1f1400` on them.

## LEAD's confirmed readings (2026-12-09) and where they live
- **c5 bootstrap:** one set of moving-block picks per draw (block ceil(h/5); the sorted union of all runs' gated and ungated weeks), applied to all 5 runs. The draw is the mean over the runs of (gated minus ungated mean y_net). A draw where any run has no trade is NaN and is dropped; the report counts the dropped draws.
  - n_boot is 2000 and the seed is 11, both fixed in vanta/m4.py.
  - The interval is reported only; c5 is judged on the mean difference.
- **Different judged weeks** across the runs: the cell is REFUSED (`cell_state`).
- **Passing alone:** c3 uses the run's own worst year.
- **h = 5 and the zero runs** use the same columns and are marked "NOT JUDGED (would be ...)".
- **Tolerance:** 1e-12 on the seed means of c2, c3 and c4; none on c5.
- **One filled trade** counts as defined; only zero trades makes c2 and c5 fail.
- **Liquidity-rank fallback:** inside `routed()`, run_m1b's own M1_DIR points at an empty folder (`m4/inputs/_no_m1_fallback`) that nothing writes. So the mtime fallback to an older liquidity_rank file can never fire. A test plants bait files, newer than the prices, in m1/, m1b/ and m4/inputs/, and checks the rank is computed instead.

## What the runner does (brief items 1-5)
1. **Paths and caches**
   - Everything is under data/processed/m4/ plus logs/m4_report.md. A mechanics check uses data/processed/m4_mechanics/ only, with MECHANICS_ names.
   - The candidates, liquidity rank, regime posterior and Nifty cache are rebuilt in m4/inputs. Hold labels go in m4/labels_hold, keyed on the label code and the cap. The M4 input panel is cached in m4/features, keyed on m4_inputs.py, the data and the rows.
   - `routed()` restores the run_m1/run_m1b globals afterwards. Importing run_m4 changes no path (pinned by a test).
2. **Fixed in code:** DATA_END is 2026-09-30, used for the calendar, the price bars (run_m3.capped_bars) and the last decision date. Also fixed: the runs and seeds, the 4/1/1 folds, the arms, q and the thresholds. The command line offers only --tune, --score, --impact, --report, --horizon, --force and --mechanics-check, and a test pins that the plan's fixed values are not options.
3. **Stages**
   - `--tune` reads only candidates before fold 0's test year (test-pinned), uses the M3 grid object and tuning seed 0, and writes b1m4_tuned_h{H}.json.
   - `--score` checks the placeholders BEFORE any data is read or any folder is made. It then runs r = 0..4, each a 5-model mean with seeds 5r..5r+4. Each run's scored file is written atomically, and its presence means the run is done. A re-run redoes only missing runs and gives identical files (tested).
   - The score stage also writes the per-fold input coverage and the delivery/F&O row ages.
   - `--horizon H --impact` is refused unless all 5 runs are scored. It runs every run through arms a, b, c and that run's own ungated top 10, and is resumable per run.
4. **`--report`** follows M4_PREREG sections 1 and 4 to 6. It contains:
   - The GO table on the seed means, with the c5 interval.
   - c3 per year, with the number of runs behind each mean.
   - The seed spread: 5 values, min, max, sample std and passes alone.
   - The mean of the runs' own worst years, marked NOT JUDGED.
   - The bootstrap table with dropped draws.
   - Input coverage per fold and row ages.
   - Per-year FDR and net as seed means, counts per run, IC per fold per run, and the Nifty 50 diagnostics as seed means.
   - The M3 original / M3 data-corrected / M4 table, with the warning.
   - Fewer than 5 runs gives INCOMPLETE, never a verdict.
5. **`--mechanics-check`** uses the LightGBM stand-in on decision dates 2020-2022, 1 year train, no validation, under m4_mechanics/. **I have not run it:** it reads the real data and writes under data/, which in my worktree is the main checkout's. That run is yours.

## Choices to check
- **std** is the sample standard deviation (ddof = 1); the report labels it "sample standard deviation (std)".
- **Mechanics window:** 2020-2022 rather than M3's 2010-2012. m4_inputs refuses a panel with an empty input, and delivery starts on 2019-09-30.

## Tests and mutation proofs
- tests/test_R22-3_m4_runner.py: 48 passed. Unit tests read no real data; the Nifty 50 is a synthetic series behind a `_nifty` hook.
- Mutants, each run after the commit and restored with git checkout:
  - median instead of mean: 3 tests fail.
  - pooled FDR instead of the mean of the runs: 2 fail.
  - worst-year mean judged instead of reported: 2 fail.
  - a run dropped in the runner: 1 fails (the report test).
  - completeness check removed: 3 fail.
- Fixtures changed after the tests-first commit. These are fixes to the test data; no assertion was weakened:
  - The worst-year case's other years went from 0.3 to 0.2, because each run's own FDR at 0.36 failed c2.
  - The c4 rounding values: my first set's float mean was above 0.20, not below it.
  - cost_impact, n_scored_weeks and entry/label dates were added, which the real pipeline carries.
- Full suite at 98d3471 (without the slow, already-merged tests/test_R22-2_m4_scale.py): 3421 passed, 1 skipped, 1 xfailed.

## Round 1 (2026-12-09): head ec3d416 (tests 3ec2e2d, then code ec3d416)
1. **Tuning (BLOCKER):** `--tune` now builds (or reads) the M4 input panel for ALL candidates, where check_inputs applies; check_inputs is unchanged. Labels are built for fold 0's rows only, and choose_hyperparameters receives only rows before fold 0's test start.
   - **Found while doing this:** the tuner was also getting the `<block>_age_sessions` columns as inputs, because choose_hyperparameters uses every non-key column. It now gets only the 37 inputs.
   - Tests:
     - An input that is empty before 2015 and filled later now tunes; the real check_inputs runs on the stub panel.
     - Poisoning every input and label from the test start on leaves the tuned JSON byte-identical (with the real choose_hyperparameters and a stub model).
     - A spy checks that the panel covers all candidates, while the labels and the tuner's rows stay before the test start.
2. **Stamps** (LEAD item 2 and TESTER 1):
   - **What a stamp holds:** `stamp_b1m4_h{H}_r{r}.json` holds the parameters, the seeds, a content key of the 37-input panel, the label key, a content key of the labels (y_net, label_end_date, fill_status), the folds, and the sha1 of m4.py, m4_inputs.py and baselines.py.
   - **`--score` without --force:** a matching stamp is skipped. A different or missing stamp STOPS and overwrites nothing; the message names the differing fields.
   - **Write order:** old stamp removed, then the scored file (atomic), then the new stamp (atomic). A crash in between leaves "scored file without a stamp", which stops the next run.
   - **`--impact` and `--report`** refuse a cell when:
     - any run is unscored or has no stamp;
     - its stamp differs from run 0's apart from run and seeds;
     - its parameters are not the committed vanta.m4 ones;
     - or (report) a run's cell logs record a scored-file sha1 that is not the file now on disk, which covers `--score --force` without `--impact`.
   - Cell meta takes b1_params from the run's own stamp, and the cell fingerprint uses file content, not mtimes.
3. **Report additions** (M3 sections 7 and 9; compared with logs/m3_report_datafix.md):
   - The comparator table: net per signal as the seed mean with the runs' range, the ungated net and FDR, and filled / NO_FILL / NO_DATA counts.
   - Per-year FDR, net and n per run.
   - Publication rate by year, as the seed mean plus each run.
   - FDP in up and down weeks against the Nifty 50, with the up/down week counts, as the seed mean plus each run.
   - Gates applied and not applied, the candidates and the arms.
- **TESTER 2:** the bootstrap week union is now built as m1 builds it (first appearance, sorted only when block_len > 1). It is tested at block_len 1 with gated weeks that are not a prefix of the ungated weeks, for one run and for 5 identical runs.
- **Tests:** test_R22-3: 63 passed.
- **Mutants** (run after the commit, restored with git checkout). Each is caught by the tests named:
  - Tuner given the whole panel: the spy test. The poisoning test cannot see it, because choose_hyperparameters filters by date itself.
  - Panel built for fold 0 only: 3 tests.
  - Score skip on mere existence: 3.
  - Missing stamp tolerated: 1.
  - Report ignoring stale logs: 1.
  - Meta parameters taken from the current file: 1.
  - No committed-parameters check: 1.
  - Bootstrap union always sorted: 1.
