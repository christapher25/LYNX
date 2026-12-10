APPROVED

Task: R21-7
Role: TESTER
Branch: row21/m3-no-futoi (tested detached at 92bbf22)
Head SHA: 92bbf22
Tester branch SHA: ed89413 (tester/R21-7, one commit on 92bbf22: tests/test_R21-7_tester.py only, staged by explicit path, `git diff --cached --name-only` checked)
Result: APPROVED
Date: 2026-12-08

## Findings
1. LOW: the scaled-rows count includes actions the market has not reached yet. Pinned by a strict xfail: test_an_action_not_yet_reached_does_not_count.
   - What happens: fut_oi_scaling counts a row as scaled when its symbol has any factor action with ex_date after the decision date.
   - Why that is wrong after R20-13: adjust_prices no longer applies an action dated after the last price date. SPAL and KAPSTON (ex 2026-12-10) therefore scale no fut_oi, yet every one of their candidate rows that has a fut_oi value is counted.
   - Wording: the report line "as the adjusted prices on disk apply every such action" will no longer be exactly true.
   - Effect: at most those two symbols' rows. The verdict is unaffected, since the run is a diagnostic.
   - Fix, one line: also require ex_date <= the market's last price date. data.adjust_prices.split_reached_actions with the bhavcopy panel's newest EQ date does this. The other option is to state the overcount in the report.
   - LEAD decides. Either can be done before LEAD's nofutoi job, which runs after the datafix report.
2. Info. Feature importance is reported as not stored, which is correct: no M3 fold report or saved model holds it. When a fold report does hold an importance field, the report lists it (TESTER test).

## Checks of the key point (LEAD): untagged and datafix exactly as before, nofutoi drops only fut_oi
- model_columns: nofutoi returns ALL_COLS minus fut_oi, in order, and does not change its input. "" and datafix return every column, including for a panel without fut_oi.
- run_score: the fit and score functions get the SAME list. nofutoi gets every column except fut_oi; untagged and datafix get every column, and nofutoi's mutant u5 (score keeps every column) is killed.
- DEV-A's tests pin the following:
  - paths, scored names, report paths and hold-label directories for "" and datafix;
  - the sha256 of _features_key and feature_panel's code against main d0113c3, so caches stay valid;
  - the argument rules (nofutoi needs --data-end, takes no --tune, and --end may not pass --data-end);
  - no fut_oi_scaling JSON for "" or datafix;
  - neither the untagged nor the datafix report contains any nofutoi wording.
- The diff touches scripts/run_m3.py and one test file only. M3_PREREG.md, vanta/ and logs/m3_report.md are untouched. Every other branch keys on `DROPPED_FEATURES.get(tag)` or `tag == NOFUTOI_TAG`; check_args uses RERUN_TAGS, with datafix's messages unchanged.

## Commands and results (main venv)
- `pytest tests/test_run_m3*.py tests/test_R21-*_tester.py tests/test_m3_invariants.py tests/test_m3_toy.py tests/test_baselines_driver.py -q` → `289 passed, 1 xfailed` (my file included).
- Invariants: pre-commit hook on ed89413 → `841 passed, 1914 warnings in 86.49s`.
- No M3 job run; that is LEAD's, after the datafix report.

## Tests added (tests/test_R21-7_tester.py: 16 + 1 strict xfail) and the mutant each killed
Mutants ran on a scratch copy (git archive 92bbf22 plus my file) and were restored. Restored: 16 passed.

| mutant | change | tests that kill it |
|---|---|---|
| u1 | an action on the decision date counts | a decision on the ex-date is not scaled |
| u2 | the earliest action instead of any later one | an earlier and a later action: the row still counts |
| u3 | factor 1 counted | factor "1", "1.0" and None do not count |
| u4 | factor read without to_numeric | a factor stored as text "0.5" counts (same test as u3) |
| u5 | score_fn given every column | nofutoi scores on the same columns it fits |
| u6 | fut_oi dropped for every tag | datafix and untagged keep every column and accept a panel without fut_oi; the score probe for both |
| u7 | three-way match ignores the arm | each cell matched by arm, horizon and impact; "not run" where datafix or nofutoi lacks it; GO column |
| u8 | importance never listed | a fold report with an importance field is listed for that fold only |
| u9 | model_columns changes its input | order kept and input untouched |

Also passing, no dedicated mutant:
- an undated factor row is ignored;
- no fut_oi values gives NaN and 0 shares without an error;
- scaling never writes to the actions directory;
- the three-way table never writes the original or datafix tables;
- the per-horizon scaling lines say "not found (score not run)";
- the nofutoi report path is its own.

DEV-A's mutation proofs (a ratio dropped too; datafix dropping fut_oi; the heading label) are in R21-7-dev.md.

## Flakiness
`pytest tests/test_R21-7_tester.py` 3 times: `16 passed, 1 xfailed` each time.

## For LEAD
Merge tester/R21-7 (ed89413) with the task. If finding 1 is fixed, the strict xfail turns into an XPASS failure; remove the marker then.
