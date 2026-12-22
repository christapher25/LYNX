Task: R24-6
Role: TESTER
Branch: tester/R24-6 (from row24/fit-from-holiday-list 06fe7e3)
Head SHA: 06fe7e3. Tester branch SHA: 52d4b7e (06fe7e3 + tests/test_R24-6_tester.py, 12 tests), nothing pushed.
Date: 2026-12-15
Result: APPROVED

APPROVED at 06fe7e3: the list path gives the same models as the bhavcopy path on a synthetic world, including the harder case where the files end in mid-December, every refusal names the list and writes nothing, and the manifest records the source and the list hash. No defect found.

## Findings
1. INFO (DEV's point 1, confirmed): equality is shown with a deterministic stand-in trainer on the fit inputs (training rows, fold dates, embargo, seeds), not with a real CatBoost fit. The determinism claim for real models rests on R24-2's probe. LEAD should run one tiny real fit through both paths when the owner has verified the 2027 list, as DEV suggests.
2. INFO: the rehearsal's own up-front check (scripts/rehearse_forward_log.py) still refuses a model year the calendar does not reach, so after this merge the rehearsal is stricter than fit-models. Outside this task's paths; LEAD to decide if it matters before the real 2027 fit.
3. INFO: with the bhavcopy files ending before 31 Dec of Y-1 (I tested 18 Dec), `fit-models` also needs the Y-1 holiday list and refuses naming it if it is missing. This is by design (the same as `decide`), and I confirmed the message names 2026; with a Y-1 list that has no holidays the result is byte-identical to the files-reach-Y fit.
4. INFO: the bhavcopy path now also writes `year_boundary_source: "bhavcopy"` and `year_boundary_list_sha256: null` into the manifest, so a manifest fitted by the real m4_training path after this merge differs from one fitted before it (a new model hash). Matches the brief ("the manifest records the source"). A trainer injected by a test has no provenance and writes none (tested).
5. INFO: catboost_info/ untracked in the worktree (not ours).

## Commands and results (detached at 06fe7e3, then my branch)
- python -m pytest tests/test_R24-*.py -q: 354 passed, 1 skipped (125 s). This includes DEV's 15 tests and every R24-1..R24-5 file unchanged.
- Tester file three runs: 12 passed each time (about 4 s).
- Pre-commit hook on my commit passed the invariant suite (full suite not rerun separately).
- Nothing written under data\ or the real model folder; synthetic tables and tmp_path only; no real fit.

## Tests added (tests/test_R24-6_tester.py, reuses DEV's `world` fixture) and mutants killed (scratch edits of scripts/, restored by git checkout, tree clean)
Tests: a January with no session (all weekdays holidays) refuses naming the list, in the function and through the CLI, nothing written; the fitted store passes `ModelStore.verify` and the manifest carries the list's SHA-256; two fits from one list give identical manifests; changing the list changes the recorded hash; files ending 18 Dec need and name the 2026 list; with that list the 50 model files equal the files-reach-Y fit; the two earlier boundaries come from the files, not the list; the boundary is strictly after every bhavcopy session; unsorted or duplicated sessions give the same boundaries; the assertion refuses a panel ending exactly on the boundary and accepts the day before; no provenance means no new manifest keys.
| Mutant | Killed by |
|---|---|
| purge counts embargo in the bhavcopy sessions, not the extended calendar | 3 tests (store verify, same-hash, changed-list) |
| `later[1]` (second session as boundary) | test_a_mid_december_end_with_both_lists_gives_the_same_models... |
| sessions not sorted | test_unsorted_or_duplicated_sessions_give_the_same_boundaries |
| provenance not passed to the store | 3 tests |
| no "no session in January" refusal | 2 tests |
| assertion `<=` instead of `<` | test_the_assertion_refuses_a_nat_free_panel... |
| list hash recorded as a constant | 2 tests |
DEV's own mutants (first weekday, skip list check, boundary minus one, source not recorded) were not repeated.

## For LEAD
- Merge tester/R24-6 (52d4b7e) with the task. The tester file imports DEV's test module by name (`tests.test_R24-6_fit_from_holiday_list`) for its fixture; if that file is ever renamed, update the import.
- The brief's date: merged by Thu 2026-12-24; the real fit waits for the owner's verification of the 2027 list.
