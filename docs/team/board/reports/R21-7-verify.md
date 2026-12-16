APPROVED

Task: R21-7
Role: TESTER (verifier checks, lean mode)
Branch: row21/m3-no-futoi (checked detached at 92bbf22)
Head SHA: 92bbf22
Result: APPROVED
Date: 2026-12-08

## Findings
1. LOW (see R21-7-test.md, finding 1). The scaled-rows share counts actions not yet reached by the market. After R20-13 these are not applied (today SPAL and KAPSTON), so the share is slightly high. Either fix it with one line or state it in the report.

## Checks that passed
a. Every behaviour maps to owner order H and the brief:
   - Item 1:
     - Tag nofutoi is isolated like datafix: m3_nofutoi/, --data-end required, no --tune, --end <= --data-end, committed parameters.
     - The ONLY model difference is that fut_oi is left out. fut_oi_chg_1d, fut_oi_chg_5d and fut_oi_ratio_20d stay, and fit and score get the same list (TESTER).
     - Untagged and datafix keep identical features, paths and cache keys (sha256-pinned code).
   - Item 2:
     - The first line of logs/m3_report_nofutoi.md is "NOT PRE-REGISTERED: diagnostic only, changes no verdict".
     - The table shows original / datafix / nofutoi for each cell.
     - The three required sentences are present (clean comparison; data corrections included; loose bound).
   - Item 3: feature importance is reported as not stored, which is true of today's fold reports and models. The share of scaled rows is written per horizon at --score, with the LOW above.
   - Item 4: M3_PREREG.md, vanta/ and logs/m3_report.md are untouched (`git diff --name-only main...92bbf22`: scripts/run_m3.py and tests/test_run_m3_nofutoi.py).
b. Nothing missing:
   - Every tests-first item has a test: exactly one column dropped, the three ratios kept, path isolation, untagged and datafix unchanged, the report label and wording.
   - The dev shows 3 mutations; TESTER killed 9 more.
c. Pre-registration:
   - M3_PREREG.md is unchanged and no parameter is re-tuned (--tune refused for the tag).
   - The run is labelled NOT PRE-REGISTERED in the report heading and opening block, in the fold-report features line and in the score log.
   - The original and datafix tables are only read (TESTER test).
d. Data rules:
   - nothing is computed from future data;
   - the diagnostic removes a leaking input and adds none;
   - fut_oi_scaling reads the corporate actions read-only.
e. Conventions:
   - Allowed paths only. run_baselines.py is not changed, and the dev says why: the column list is passed at run_m3.run_score.
   - No new dependency, no secrets. Staged by explicit path.
f. Tests read: they assert exact column lists, file names, report lines and counts.
g. Hand check: the probe panel ALL_COLS has 7 columns, so nofutoi gets 6 (fut_oi gone, the three fut_oi ratios present) and datafix gets 7. This matches the fit and score lists captured in the tests.

- At 92bbf22: 289 passed, 1 xfailed (TESTER file included); invariants 841 passed.
