APPROVED at ceab5cd (R25-4 round 3); no open findings

# R25-4 test and verify report, round 3 (TESTER, 2026-12-10)
Head **ceab5cd** on row25/ess-exact (round 1 369d7af, round 2 49355aa). Tester branch **tester/R25-4 (e1ba648)**: that head merged with main, plus my tests; nothing pushed. Replaces the round 1 report.

## Round 1's LOW was a FALSE POSITIVE (mine)
main's kish_ess (d69ff5e) is guarded: `... if len(w) and (w**2).sum() > 0 else 0.0`, so NaN gives 0.0 on main too. My reference in the test file was the unguarded formula. Withdrawn. LEAD caught it; round 2's unguarded NaN was a real change and round 3 reverts it.

## Delta, confirmed
1. **Non-finite weights: bit for bit as main.** My reference is now main's function, copied verbatim. Eleven non-finite cases (NaN, +-inf, mixtures, 200 NaN, 1e308 with inf) give the same value, NaN-ness and sign as main; the NaN pin expects 0.0, inf gives NaN.
2. **Finite path** unchanged in behaviour: n equal weights give exactly n (n = 1..1000, magnitudes 5e-324 to 1.7e308), permutations bit-identical, scale invariance, all-zero 0, empty 0; mixed-sign and negative weights agree with main to 1e-9; `np.abs(w).max()` scaling.
3. **check_ess_change:** an unequal-weight row at n = floor is no longer a difference (my INFO closed; my pin flipped to 0). **FP_DETERMINISM row 15** is present (my INFO closed).

## Suites (3 passes)
test_R25-4_ess.py (DEV-A) + test_R25-4_tester.py (mine, 87): 1111 passed every pass. All eight ci files passed (30, 87, 11, 13, 21, 26, 22, 22). Pre-commit invariants: 886 passed, 1 skipped.
**ci_equivalent on the merged head (e1ba648, --base main, Python 3.12): PASS, 879 passed, 8 skipped, 887 collected.**

## Mutants (scratch copy of ceab5cd + my file)
No scaling (fails), plain sum instead of fsum (fails the permutation test), NaN guard removed (fails my bit-for-bit test and DEV-A's), non-finite sent through the finite path (fails both): killed. `w.max()` instead of `abs(w).max()` survives (only changes scaling for negative maxima, same result to rounding): equivalent for the gate's non-negative weights.

## Verdict
APPROVED at ceab5cd. No open findings.
