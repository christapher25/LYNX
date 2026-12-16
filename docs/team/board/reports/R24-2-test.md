APPROVED at 73ebb10 (round 2); one LOW (the probe is a narrow slice) and three INFO items

# R24-2 round 2: test report (TESTER, 2026-12-10)
Head **73ebb10** on row24/rehearsal (round 2 tests a91939c; my tester/R24-2 was merged in first). Tester branch **tester/R24-2 at b45791e** (on 73ebb10), nothing pushed. Fakes only; the driver and the probe were **not run on real data** (LEAD's). Replaces the round 1 report.

## Suites at the head (single files, 3 passes)
| Suite | Result |
|---|---|
| tests/test_R24-2_tester.py (mine, 24), tests/test_R24-2_round2.py (12), tests/test_R24-2_rehearsal.py (14 passed, 1 skipped) | all passed every pass |
| tests/invariants (pre-commit on b45791e) | 841 passed |

## Round 1's findings, now
| Finding | At 73ebb10 |
|---|---|
| MEDIUM determinism by file hash | FIXED. `--check-determinism` and the report compare the PREDICTIONS of every saved model (h, run, seed) on a probe matrix. The report prints max abs difference, `identical: YES/NO` and a SHA-256 fingerprint of the float64 predictions (nothing rounded), also without the flag. The manifest hash is labelled an integrity hash that differs between fits. A probe or load failure is written in the report, not raised. |
| LOW Ctrl-C leaves no report | FIXED. BaseException writes the report with `INTERRUPTED at step N (...)` and the steps so far, then re-raises. |
| LOW damaged chain loses the report | FIXED. The weeks section is guarded ("could not be read: ...") and the rest, including the models section, is written. |
| peak RSS may miss a spike | `peak_wset` added beside the sampler (n/a where psutil has no such field). LEAD's INFO: it is the process peak so far. |

**Do DEV-A's replacement tests (tests/test_R24-2_round2.py, 12) cover what my three pinned tests pinned? Yes.** The interrupt test checks the report is written with the steps so far and the interrupt re-raised (replaces my "no report" pin). The damaged-chain test checks the report exists with the "could not be read" line (replaces mine). The determinism tests check YES with differing file bytes and identical predictions, NO with a changed prediction and its max difference, the fingerprint without the flag, one flipped bit in one model, and the failure paths (replace my hash-based line test). My CatBoost test (identical fits give different bytes) stays as the reason for the design and now writes into `tmp_path` (`train_dir`, `allow_writing_files=False`), so no `catboost_info/` is created by it.

## New findings (probe and report)
1. **LOW, the probe is one narrow slice.** `probe_matrix` takes the first 200 rows ordered by (decision_date, symbol). On a panel with about 500 candidates per date that is the alphabetically first 200 symbols of the single earliest date. Two fits that differ elsewhere (other dates, other symbols, other regions of feature space) can agree on this slice, so `identical: YES`, and the fingerprint as a comparison with the real fit, are weaker than they read. Evenly spaced rows across the whole panel cost the same. Pinned (`test_the_probe_is_one_narrow_slice...`; update it when the probe changes).
2. **INFO, NaN in predictions reads as different.** `np.array_equal` treats NaN as unequal, so identical predictions that contain NaN report `identical: NO` and a NaN max difference. CatBoost does not return NaN for NaN inputs; `equal_nan=True` fixes it for any other loader.
3. **INFO, the interrupted step has no row.** The report written on Ctrl-C lists the finished steps; the interrupted step (the long fit, whose RAM is the number being watched) has no row, because its StepResult is only built after `rfl.main` returns. Its sampled peak and `peak_wset` are lost.
4. **INFO (LEAD's), `peak_wset` is the process peak so far**, not per step. Add "(process, cumulative)" to the column header.

## Mutants (scratch copy of 73ebb10 plus my file; each fails a named test)
| Mutant | Killed by |
|---|---|
| h1 length mismatch ignored (zip truncates) | the length-mismatch test |
| h2 interrupt report not written | the interrupted-step test |
| h3 probe unsorted | the probe test |
| h4 an empty pair reads as not identical | the empty-pair test |
After the restore: 24 passed. DEV-A's six mutants (identical never YES, fingerprint rounded, no report on interrupt, weeks error unguarded, no peak_wset, probe unsorted) are in R24-2-dev.md.

## Note
An untracked `catboost_info/` remains in my own worktree from the old test; my attempt to delete it was denied by my permission settings, so it needs removing by hand (it is not tracked).
