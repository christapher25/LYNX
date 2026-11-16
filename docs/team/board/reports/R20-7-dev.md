Task: R20-7
Role: DEV-A
Branch: row20/guard-late-fills
Head SHA: c40d643
Result: READY
Date: 2026-11-12

One commit on main bdb9ee5; only the three allowed paths changed (git diff --stat main...HEAD: scripts/history_guard.py, tests/test_history_guard.py, docs/agent-team/corrections/2026-11-12_guard_expected_fills.json).

## Commands run
- python -m pytest tests/test_history_guard.py -q -> 78 passed (14 new for R20-7: 10 test_e_*, 4 test_f_*; every new behaviour test failed before the code, only the fixture-dtype test and "nothing is exempt by default" passed before).
- Pre-commit hook at the commit: invariants passed (exit 0).
- Read-only dry check (verify(src, only=["features_circuits"], skip_db=True, fills=load_fills(docs/.../2026-11-12_guard_expected_fills.json)), out_dir C:\Users\chris\PycharmProjects\LYNX_V1\logs\history_guard, nothing written):
  failures 0; kinds {'owner-approved late fill': 1343, all others 0}; allowed 1343.
  Differing columns before masking: 1,142 units ['band_is_inferred','is_missing_circuit_band','is_no_band','price_band_pct'] and 201 units ['band_is_inferred','is_missing_circuit_band','is_no_band'] (the 201 had no price_band_pct change). Example: features_circuits:20MICRONS late fill on ['2026-09-28','2026-09-29'].

## Mutation proofs (script applied each mutant to a copy-backed file; file restored byte-identical afterwards; tree clean)
- M1 skip the every-respect check after masking -> test_e_T2 (also T3, T4, T5).
- M2 mask every date -> test_e_T1, test_e_a_unit..., test_e_T4, test_e_cli (T3 itself still passes because the unit fails either way; the mutant is caught).
- M3 accept changes of unlisted columns (compare listed columns only after masking) -> test_e_T4_a_column_that_is_not_listed_fails.
- M4 apply the fills to every features_* dataset -> test_e_T6_the_same_change_in_a_dataset_that_is_not_listed_fails.
- M5 accept any name in --exempt-dataset -> test_f_T9_only_features_datasets_can_be_exempted.

## Differences from the brief
- T6 uses a fills file whose admitted columns also include delivery_pct. With only circuits columns an "apply to every features_* dataset" mutant is inert (delivery has none of those columns), so the brief's M4 would not have been caught by a plain T6.
- The first version of the --exempt-dataset test failed for the wrong reason (breadth also differed), so M5 slipped through; fixed (world where only adjusted differs) and M5 is now caught.
- Exempt names that are not in the snapshot index and a fills dataset not in the index or not being verified are FAIL lines (as the brief says); a fills dataset that is also exempt is simply not compared.
- load_fills also rejects an empty dates list, an empty missing_values object, and non-null/bool/number missing values.
- Masking uses frame.loc[mask, col] = value, so the dtype of the file is kept (float64 and bool as in the real files); a value that cannot be set leaves the unit failing as before.

## For LEAD
Job args for history_guard_verify: --skip-db --expected-changes docs/agent-team/corrections/2026-11-10_precutoff_corporate_actions.json --expected-fills docs/agent-team/corrections/2026-11-12_guard_expected_fills.json [--exempt-dataset features_breadth for the one run after the breadth rebuild]
Final log lines now include "late fill=<n>" in the ALLOWED counts and "exempt datasets=<n>"; each exempt dataset prints "EXEMPT <name>: not verified in this run (owner-approved one-time exemption)".
Do NOT run history_guard snapshot. No long job needed from this task.
