APPROVED

Task: R22-3
Role: TESTER
Branch: row22/m4-runner (tested detached at ec3d416, Round 1)
Head SHA: ec3d416
Tester branch SHA: 4e71a85 (tester/R22-3: two commits on ec3d416, tests/test_R22-3_tester.py only, staged by explicit path)
Result: APPROVED (one LOW for LEAD)
Date: 2026-12-09

## Round 1 (my 98d3471 findings)
- 1(i) is FIXED: meta takes b1_params from the run's own stamp; runs with different stamps, or with parameters that are not the committed ones, are refused.
- 1(ii) is FIXED: the report refuses a cell whose logs record a scored-file sha1 that differs from the file on disk (my test: rescore run 2 without --impact gives REFUSED, naming run 2).
- 2 is FIXED: the bootstrap week union is built as m1 builds it. One run equals m1.weekly_block_bootstrap_diff exactly, at block_len 1 and 4 (my test).

## Findings
1. LOW, for LEAD: --impact and --report check that the 5 stamps agree with EACH OTHER and that the parameters are the committed ones. They do not compare the stamps with the CURRENT inputs, labels and code.
   - Example: all 5 runs are scored, then scripts/m4_inputs.py, the hold-label code or the data change. `--impact` still builds cell logs. It uses labels rebuilt with the current code and data (label_dir carries the current hold-label fingerprint), joined to scores made from the old inputs and labels. The report then gives a verdict.
   - The 5 runs are still mutually consistent, and `--score` would STOP on the mismatch.
   - Your item 2 as written does not ask for more. Suggested hardening (one check): in run_cell and in cell_state, compare stamp["label_key"] with the current label_dir(h).name and stamp["code"] with the current file sha1s, and refuse on a difference. The panel key and label data key would need the data built, so leave those to --score.
   - LEAD decides.

## LEAD's list (a)-(f) at ec3d416
- (a) Each criterion from explicit logs, computed by hand:
  - c2 is the mean of the runs' FDR, with the values skewed so that the mean is not the median.
  - c3 for each year is the mean over the runs that published; run 4 has no 2018 trade and is left out; 2018 sits exactly on the 0.5 boundary.
  - c4 is the mean publication rate (0.132 < 0.20, fails).
  - c5 is the mean of the runs' diffs, with the mean not equal to the median.
  - The worst-year mean is reported only. In a separate case, c3 passes on the year means (0.2) while the worst-year mean is 1.0.
  - In another case, a 2018 mean of 0.8 fails c3 although the pooled 2018 FDR would be 0.17.
- (b) Tuning: a spy on choose_hyperparameters with a builder that also returns the age columns. The tuner gets exactly decision_date, symbol and the input columns, with every panel and label row before fold 0's test start. DEV-A's tests add the empty-before-2015 case and the poisoning test.
- (c) Run r's gate, comparator and scores are its own:
  - five identical runs give exactly the one-run bootstrap (one set of week picks for all runs);
  - per-run shifts of the gated and ungated y_net move every draw by exactly the mean shift;
  - the seeds are 5r..5r+4, and copying another run's stamp is refused.
- (d) One run through the M4 path gives M3's numbers: run_summary matches m2.go_criteria (FDR, n, per-year FDR, publication rate, diff), and the bootstrap equals m1's at block 1 and 4.
- (e) Isolation is covered by DEV-A's tests, which pass: every output under m4/ or logs/m4_report.md, routing restored, the liquidity-rank fallback impossible (bait files), M3 and shared files unchanged (`git diff e1f1400..ec3d416`: run_m4.py, m4.py, tests only).
- (f) Mixed, stale and partial runs:
  - a difference in any stamp field other than run and seeds is refused (panel_key, label_data_fp, folds, code, label_key);
  - a copied stamp carrying another run's seeds is refused;
  - a scored file without a stamp is refused for cells and the report;
  - stale cell logs are refused;
  - 4 of 5 runs gives INCOMPLETE for every arm, never GO.
  - The LOW above is the one remaining path.

## Commands and results
- `pytest tests/test_R22-3_m4_runner.py tests/test_R22-3_tester.py tests/test_m3_invariants.py tests/test_m3_toy.py tests/test_baselines_driver.py -q`: `182 passed`.
- Invariants: pre-commit hook on 4e71a85 gave `841 passed`.
- No real data was used and no run was made.

## Tests (tests/test_R22-3_tester.py, 17) and mutants
The mutants ran on a scratch copy of ec3d416 plus my file. Each was killed by a named test. After restoring: 17 passed.

| mutant | change | killed by |
|---|---|---|
| v1 | c2 median | hand-computed seed mean |
| v2 | c3: a missing year counted as 0 | hand-computed seed mean |
| v3 | c3 judged on the worst-year mean | c3 passes on the year means while the worst-year mean fails; hand-computed |
| v4 | c4 median | hand-computed |
| v5 | c5 median | hand-computed |
| v6 | bootstrap: each run draws its own weeks | five identical runs give exactly the one-run bootstrap |
| v7 | stamp comparison ignores panel_key | any stamp field differing is refused |
| v8 | no run/seeds check | a copied stamp with another run's seeds is refused |
| v9 | stale-log check off | the report refuses logs from an older scored file |
| v10 | tuner given the age columns | the tuner gets exactly the 37 inputs |
| v11 | tuner given all rows | same test (rows before the test start) |

A first mutant run left v1, v3, v5 and v6 alive: my hand runs were symmetric (mean equal to median), and no test separated the worst-year mean from c3 or one run from five. I strengthened the tests (second commit); all 11 are now killed.

## Flakiness
`pytest tests/test_R22-3_tester.py` 3 times: `17 passed` each time.

## For LEAD
Merge tester/R22-3 (4e71a85) together with the task. Decide on the LOW before the first real --impact.
