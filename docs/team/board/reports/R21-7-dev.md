Task: R21-7
Role: DEV-A
Branch: row21/m3-no-futoi
Head SHA: 92bbf22
Result: READY
Date: 2026-12-08

One commit on main d0113c3 (main has not moved). Files: scripts/run_m3.py (+140/-5), tests/test_run_m3_nofutoi.py (new).
scripts/run_baselines.py is NOT changed: the feature list is passed to bl.make_fit_fn and bl.make_score_fn from run_m3.run_score, so it
can be narrowed there. M3_PREREG.md, vanta/ and logs/m3_report.md are untouched.

## What was built
- Tag `nofutoi` (NOFUTOI_TAG) is isolated exactly like datafix: own data/processed/m3_nofutoi/ (inputs/ and labels_hold/ inside it),
  --data-end required, no --tune, --end only up to --data-end, fold schedule fixed. check_args now applies the datafix rules to
  RERUN_TAGS = (datafix, nofutoi); for datafix the messages and behaviour are unchanged.
- The ONLY model difference: `model_columns(cols, tag)` leaves out the columns in DROPPED_FEATURES[tag] = ("fut_oi",) and nothing
  else. fut_oi_chg_1d, fut_oi_chg_5d and fut_oi_ratio_20d stay, and the column order is kept. If the panel has no fut_oi, the run is
  refused (a diagnostic that drops nothing is an error). The feature panel, its builder and its cache key are untouched: the panel
  still holds fut_oi, the model is simply not given it. The fold report's features line lists the columns actually used, plus a
  line "NOT PRE-REGISTERED diagnostic (tag nofutoi): left out of the model: fut_oi".
- Untagged and datafix: model_columns returns every column, and paths, scored names, report paths and hold-label dirs are pinned
  by tests. The code of _features_key and feature_panel is pinned by sha256 against main d0113c3, so existing caches stay valid.
- Share of scaled rows: during --score, nofutoi writes m3_nofutoi/fut_oi_scaling_b1hold_h{H}_end{data_end}.json via
  `fut_oi_scaling(panel, CORPORATE_ACTIONS_DIR)` (read-only). A candidate row counts when its fut_oi is present and its symbol has a
  factor-bearing action (factor present and not 1) with ex_date after the decision date. The adjusted prices on disk apply every such
  action, so those rows' fut_oi is scaled by a later action. The JSON holds n_rows, n_with_fut_oi, n_scaled and both shares.
- Report logs/m3_report_nofutoi.md (report_path("nofutoi")):
  - The first line is "# NOT PRE-REGISTERED: diagnostic only, changes no verdict".
  - An opening block says what differs (datafix data, same --data-end, same committed parameters, ONE column removed, the three
    ratios kept), why (fut_oi = raw OI x ADJ_VOLUME/VOLUME carries later actions into past rows), and that M3_PREREG.md is unchanged.
  - Then the usual M3 sections.
  - Then "## Original, datafix and nofutoi (NOT PRE-REGISTERED)": one row per cell of the original table (judged and not judged),
    with "original / datafix / nofutoi" for c2 FDR, c3 worst year, c4 publication rate, c5 diff, c1 and GO, and "not run" where a
    table lacks the cell. Beside it, the three required sentences: datafix against nofutoi is the clean comparison; original against
    nofutoi also contains the data corrections; dropping the column removes its legitimate information together with the leak, so
    the difference bounds the leak's effect only loosely.
  - Then "## fut_oi feature importance per fold". The stored fold reports (m3, m3_datafix, m3_nofutoi) are searched for an importance
    field. Today none exists (fields: fold_id, dates, embargo, seeds, n_train, rank_ic, n_ic_dates, net_per_signal, counts) and no
    fitted model is saved, so the report says it is not stored. I did NOT add importance capture: the brief asks only "if the saved
    models or fold reports hold it".
  - Then the scaled-rows share per horizon.
  - The original and datafix go tables are only read.

## Commands and results
- Tests written first: 11 of 23 failed before the code (the other 12 pin today's untagged and datafix behaviour and passed already).
- `python -m pytest tests/test_run_m3_nofutoi.py -q`: 23 passed.
- `python -m pytest tests/test_run_m3*.py tests/test_R21-5_tester.py tests/test_R21-6_tester.py -q`: 111 passed.
- `python -m pytest tests/test_m3_invariants.py tests/test_m3_toy.py tests/test_baselines_driver.py -q`: 102 passed.
- tests/invariants (pre-commit hook on 92bbf22): 841 passed.

## Mutation proofs (not required by the brief; applied on the committed tree, restored with git checkout, git status clean)
- A ratio column dropped too: test_exactly_one_column_is_dropped_and_the_three_ratio_columns_stay and
  test_nofutoi_score_fits_without_fut_oi FAILED.
- datafix also drops fut_oi: test_untagged_datafix_and_other_tags_keep_every_column[datafix] and
  test_untagged_and_datafix_score_fit_every_column[datafix-2026-09-30] FAILED.
- The heading loses its label: test_report_label_wording_and_three_columns FAILED.

## Long jobs for LEAD (not run by me), after the datafix report
Same --data-end as datafix (2026-09-30):
  python -m scripts.run_m3 --score --horizon 20 --tag nofutoi --data-end 2026-09-30   (and 5, 60)
  python -m scripts.run_m3 --horizon H --impact floor|zero --tag nofutoi --data-end 2026-09-30   (every cell)
  python -m scripts.run_m3 --report --tag nofutoi --data-end 2026-09-30
Runtime: like the datafix run (same labels, built again under m3_nofutoi since it is isolated; a slightly smaller model).
Passing check: the leak check is clean (no LEAKFLAGGED_ prefix), the fold report's features line has no fut_oi but has the three
ratios, the fut_oi_scaling_*.json files exist, and the report opens with the NOT PRE-REGISTERED heading and carries the three-way
table. Note: m3_nofutoi rebuilds its own candidate table and labels (the isolation rule); it does not reuse m3_datafix/.

## Differences from the brief
- None in behaviour. Feature importance is reported as not stored, because no saved model or fold report holds it.
