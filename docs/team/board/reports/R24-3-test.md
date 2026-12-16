APPROVED at 79014a0 (R24-3); no defects, one INFO

# R24-3 test and verify report (TESTER, 2026-12-10)
Head **79014a0** on row24/rehearsal-2 (tests first ad1d761). Tester branch **tester/R24-3 at d079315**, nothing pushed. Fakes only; not run on real data (LEAD's). Allowed paths respected: only scripts/rehearse_forward_log.py and tests changed.

## Suites (single files, 3 passes for mine)
tests/test_R24-3_tester.py (mine, 24): 24 passed every pass. tests/test_R24-3_rehearsal2.py (DEV-A, 10), test_R24-2_round2 (11), test_R24-2_rehearsal (14 + 1 skipped), test_R24-2_tester (21): all passed. tests/invariants (pre-commit on d079315): 874 passed, 1 skipped.

## Items of the brief
1. **Probe over the whole panel: met.** 2000 rows at positions round(i*(N-1)/(k-1)) of the (decision_date, symbol)-sorted panel, deduplicated, a small panel taken whole; includes the first and last rows; independent of input order and index labels (5 shuffles); the note names the date range and the distinct dates and symbols (checked against an independent count). A 2000-date x 100-symbol panel (the aliasing case) covers more than 1900 dates and at least 50 symbols; degenerate shapes (one date, one symbol, 2500 symbols on one date, N = k+1) neither crash nor repeat rows.
2. **NaN: met.** NaN against NaN is equal and left out of the maximum; NaN against a number is a difference with maximum inf; equal infinities are equal; inf against finite or against -inf is a difference; shape mismatch and empty lists behave; a difference in a later array is found.
3. **Interrupted step row: met.** An interrupt in fit-models, calibrate, go-live and mature each gives that step its own row (exit INTERRUPTED, wall time, sampled peak) with the right step number, earlier rows all exit 0, the report still has its weeks and models sections, no sampler thread is left, and the same exception type is re-raised (GeneratorExit also gets a row). A SystemExit inside a step is still a failed step with its exit code, not an interrupt.
4. **Header: met** ("OS peak working set so far (MB)").

## Finding
INFO: duplicate (decision_date, symbol) keys would make the probe depend on the input order (stable sort keeps input order for equal keys). A training panel has unique keys, so it does not occur. Pinned.

## Mutants (scratch copy of 79014a0 plus my file; each fails a named test)
Probe takes the first rows (4 fail), probe unsorted (1), NaN treated unequal (1), one-sided NaN ignored (1), interrupted row dropped (4), old header (1): all killed. After the restore 24 passed. DEV-A's six mutants are in R24-3-dev.md.

## Verdict
APPROVED at 79014a0.
