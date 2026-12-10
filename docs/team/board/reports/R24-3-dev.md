# R24-3 DEV-A report (rehearsal follow-ups)
Branch row24/rehearsal-2 from main 46365b0. Tests first ad1d761, code 79014a0. Only scripts/rehearse_forward_log.py and tests changed. Nothing pushed.
1. Probe: PROBE_ROWS = 2000, rows at positions round(i*(N-1)/(k-1)) of the panel sorted by (decision_date, symbol), deduplicated (a panel of at most k rows is taken whole); independent of input order. The report names the date range and the numbers of distinct dates and symbols covered.
2. `compare_predictions`: NaN against NaN is equal and left out of the max; NaN against a number is different with max |diff| = inf.
3. An interrupted step gets its own row (exit INTERRUPTED, wall time, sampled peak and peak_wset so far); the step number in "INTERRUPTED at step N" now refers to that row. The exception is re-raised unchanged.
4. Header renamed "OS peak working set so far (MB)".
Mutants, all killed: probe from the first rows; probe depends on input order; NaN unequal; one-sided NaN ignored; no interrupted row; old header. Restored: 56 passed, 1 skipped.
Disclosed: the code was already drafted in the working tree when the tests-first commit was made (committed separately, in order). The tester's KNOWN_GAP tests for the narrow probe, NaN and the missing interrupted row, and the first-N probe test of test_R24-2_round2.py, are replaced by tests/test_R24-3_rehearsal2.py (10 tests). Not run on real data.
