APPROVED

Task: R21-5
Role: TESTER (verifier checks, lean mode)
Branch: row21/m3-datafix-rerun (checked detached at 8e92af0)
Head SHA: 8e92af0
Result: APPROVED
Date: 2026-12-08

## Findings
1. MINOR (naming note for LEAD's job entries). An isolated run's scored, fold-report and label-chunk names now end in `_end<data_end>`, for example scored_b1hold_h20_end2026-09-30.parquet. The cell logs and meta (log_h20_floor_*.parquet, meta_h20_floor.json) keep their names; they are protected by the fingerprint, which includes data_end. The job commands in the dev report are unchanged and still correct. Anyone reading m3_datafix/ by hand should expect the suffix.

## Earlier findings (7ebdc52), status
1. BLOCKING (liquidity-rank fallback to m1/): resolved. scripts/run_m3.py route_inputs sets `run_m1b.M1_DIR = d` for an isolated route and data/processed/m1 otherwise. Brief item 1 and LEAD answer 2 now hold for every cache in the inventory.
2. MINOR (--data-end not in keys): resolved. `_end_suffix` applies only to isolated runs, so untagged and mechanics names and keys are byte-for-byte as before (brief item 3).
3. MINOR (22 vs 18 wording): resolved in R21-5-dev.md.
4. MINOR (terminal values not capped): resolved. It is now stated in the report header's "known, bounded difference" line (LEAD item 6).

## Checks that passed
a. Round 1 changes map to LEAD's items 1-6 in tasks/R21-5.md and nothing more.
   - Item 4 changes the header wording: "in the input data: mainly 297 ..." plus the sentence on the three other data changes since 2026-11-02. LEAD corrected its own wording, so this is in scope.
   - Item 3: the forward merge of main brings no change outside the task's files (`git diff --stat main...8e92af0`: 4 files, all allowed paths).
b. Nothing missing. Each item has a test that fails without it: the dev showed 5 mutation proofs, and TESTER killed 6 round-1 mutants (r1-r6).
c. Pre-registration untouched: no change under vanta/ or docs/vanta/. Tuned parameters, folds, arms, q, cap and floor are unchanged. Re-tuning for datafix is still refused.
d. Leakage and data:
   - The cap still bounds the calendar and every label input.
   - The cap is now also in the label-chunk and score keys, so outputs from a different cap can never be reused.
   - The original m3/ outputs are only read (comparison block).
e. Conventions are unchanged from the first review: config paths, Loguru, no new dependency, job entries given as text only.
f. The new dev tests assert directory names, the skip behaviour per cap, which file the cell and the report read, and the exact header wording.
g. Hand check: the dev's revised Part B headline (whole 22 = M2 16 + M3 6; judged 18 = M2 13 + M3 5) equals my real-data counts.csv sums from the first review.
- At 8e92af0: invariants 825 passed. Task, tester and M3 suites: 156 passed (3 runs).
