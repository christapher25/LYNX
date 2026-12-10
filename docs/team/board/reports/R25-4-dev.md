# R25-4 DEV-A report (exact Kish ESS) - BUILD ONLY, merges on the owner's OK (item T)
Branch row25/ess-exact, tests first ab7fab1, code 9410dfc, then main merged. Nothing pushed.
- `vanta/gate.py` `kish_ess`: scale by the max, then `math.fsum` of u and u*u; n equal weights give exactly n; empty and all-zero give 0; non-finite weights keep the old formula's result (NaN weights give 0.0 as before). Same floor, same strict `<`, same callers.
- `scripts/check_ess_change.py`: read-only; for stored gate logs (columns effective_n, n_calibration, age_only_fallback, abstained) counts calls with n_calibration == floor and calls within 1e-6 of it, and the stored flags that differ from the exact rule; writes only logs/ess_change_<time>.txt. LEAD runs it on the real logs (expected 0 differences). Note: logs do not store the weights, so the check uses n_calibration as the exact ESS of an equal-weight call.
- Tests (1009): 1..1000 equal weights exact; 10,000 random values at n=200 exact and the floor behaves (not < 200, < 201); scale invariance; permutations bit-identical; edge cases; agreement with the old formula to 1e-12; the old formula pinned below 200 for 0.676982; script tests.
- Mutants, all killed: no max-scaling (584 fail); plain sum instead of fsum (1, the permutation test); script ignoring the n == floor rule (1).
- Disclosed: one edge-case test of mine assumed NaN weights give NaN; the old formula gives 0.0 and the code keeps that (fixed in the code commit). m2 tests still pass (1138 with test_m2_*).


## Round 2 (TESTER: 1 LOW, 2 INFO) - head 49355aa on row25/ess-exact (main d69ff5e merged, no rebase)
1. LOW fixed: a non-finite weight vector now returns `float(w.sum()**2 / (w**2).sum())` with no guard, so `[1, nan]` is NaN (it was 0.0) and `[1, inf]` matches the old formula bit for bit. All-zero and empty still give 0 through the finite path. The scale step uses `abs(w).max()`, so all-negative or mixed-sign finite input also still equals the old formula (checked by hand; not a production case).
2. INFO fixed: `check_ess_change.py` counts a boundary row only when `n_calibration == floor` and `|effective_n - n_calibration| < 1e-6`. An unequal-weight row at n = floor (effective_n 120 or 199.5) no longer counts.
3. INFO fixed: `docs/vanta/FP_DETERMINISM.md` row 15.
Tests first (cd7c85a), code after (49355aa). Mutants: guard kept fails 4 tests; script with `n == floor` only fails 1. Both restored.
Correction to an older test, disclosed: `test_the_old_edge_cases_are_unchanged` used a reference that carried the same guard, so NaN 0.0 matched 0.0. It now compares with an unguarded reference (`unguarded_old`).

## Round 3 - round-2 item 1 reverted (LEAD's correction)
Main d69ff5e is guarded, so a NaN weight gives 0.0 today and [1, inf] gives NaN. The non-finite path now returns main's exact expression; the reference in the tests is main's actual function (copied, d69ff5e). Pins: [1, nan] is 0.0; [1, inf], [inf, inf], [-inf, 1] are NaN. Mutant (unguarded, round 2) fails 6. Round-2 items 2 and 3 and the finite path are kept. The round-2 test-correction note above is superseded: the old test now uses main's function.
