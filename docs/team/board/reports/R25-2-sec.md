# R25-2 security review and real-data measurements (LEAD)

Head SHA: 73b2ede (row25/fp-audit)
Result: CLEAR. No product code changed. One branch-hygiene note: the merge order is fixed.

## Review
- Changed: only `docs/vanta/FP_DETERMINISM.md`, `tests/fp_perturb.py` and `tests/test_R25-2_fp_audit.py`. The harness monkeypatches numpy inside tests only, and the product imports nothing from it.
- **Branch hygiene:** row25/fp-audit was branched from row23/data-crypto, not from main. Merging it would bring in R23-1a's commits. Decision: R25-2 merges only AFTER R23-1a is approved and merged, so its own diff is just the three files above. No rebase.
- The table's "real-data flips" column is to be filled with the numbers below (DEV-A, one small commit).

## LEAD real-data measurements (2026-12-09, read-only; scratch drivers in the scratchpad)
1. **R25-1 root cause, confirmed directly.** The old `np.polyfit` on the v4 test design, with forced OpenBLAS kernels:
   - Haswell (default here) and Zen: slope 0.9999999999999999, intercept 1.11e-16;
   - Katmai (Prescott), Nehalem and Sandybridge: slope 0.9999999999999997, intercept 5.55e-17.
   
   The result depends on the kernel. The SkylakeX (AVX-512) kernel cannot run on this CPU; GitHub runners commonly have AVX-512.
2. **The regime HMM refit (row 4, the largest open risk).** Real `build_regime_features()` (3101 x 4), `fit_hmm` with train_end 2023-12-29, 2024-12-31 and 2025-12-31, then the filtered posterior over all 3101 sessions. Compared with the default:
   - OPENBLAS_CORETYPE Nehalem, Sandybridge and Prescott: max |param diff| 3.3e-16, max |posterior diff| 2.5e-15, the same NaN pattern, 0 argmax-state flips, and 0 flips of any `p >= 0.5` (including the arm c stress abstention p2);
   - OPENBLAS_NUM_THREADS=1: bit-identical.
   
   The same restart is chosen and EM stops at the same point. No need to persist HMM parameters on this evidence.
3. **NumPy's SIMD exp and log were NOT varied.** `NPY_DISABLE_CPU_FEATURES` had no effect: AVX, FMA3 and AVX2 are compiled into this NumPy as its baseline. So a CPU-specific SIMD `exp` was not tested directly. It is covered only by the ±4-ulp output perturbation in item 4.
4. **Gate perturbation on real inputs** (DEV-A's `count_flips` and `count_input_flips`, ±4 ulps, random sign per element, 3 seeds each):
   - The cell is M4 h = 20, floor, run 0 (judged), over the last 52 decision weeks (2025-01-03 to 2025-12-26). That is 21,216 candidate rows with 60 weeks of calibration lookback, and 9,920 decisions per arm.
   - Baseline: 10 published (arm a), 8 (arm b), 10 (arm c).
   - Flips for exp, ess, pvalue, b1 and pi: **0 in every arm (a, b, c, ungated)**. Each operation took about 24 s.

## Conclusion
No decision on the live path flips under ±4-ulp perturbation or under a BLAS kernel change on real data. No tolerance rule to propose. **Superseded in part by the margin run below:** one exact-boundary case is reachable, not measure-zero. Equal weights give an integer ESS on the strict floor. It is fixed in R25-4, pending the owner's OK. Residual, stated plainly: exact-boundary events remain possible in principle (the harness shows that a value exactly on the BH line or the ESS floor would flip), and SIMD exp across CPU families is covered only by perturbation, not by a run on a second CPU.

## Margins on real data (TESTER's min_margins, same cell: M4 h20 floor r0, 52 weeks of 2025)
- Relative distance to the threshold: ESS to the floor 0.050; sorted p-values to the BH line 1.16e-3; stress p2 to 0.5 0.137. 4 ulps is 8.9e-16 relative, so the closest margin is more than 10^12 times larger.
- **New finding (R25-4).** The ESS margin was exactly 10/200, because ESS was exactly 190: equal weights from a single matured week. Equal weights give an integer ESS. With exactly 200 rows the float ESS is below 200 in 44% of weight values, above in 44% and exact in 12%. So the strict `ess < 200` (gate.py:111; arm b abstention at m2.py:121) is decided by rounding.
- History scan over every week of M4 at h = 5, 20 and 60 (108,780 decisions per arm each): equal-weight calls 53 to 220 per horizon, never n = 200 (max 197), and no |ESS - 200| < 1e-9. No recorded decision is affected; the bug is latent.
- The fix (R25-4) computes ESS exactly. It changes frozen gate code, so it is NEEDS OWNER (item T).

## Doc fill-in (3f7822c): CLEAR
main (95ca8a7) and tester/R25-2 (3a4ec34) are merged in. FP_DETERMINISM.md carries LEAD's real-data numbers, the margins, the SIMD exp, CatBoost float32 and row-order notes, and the R25-4 pointer. No product code changed. Still merges after R23-1a (the branch carries its commits).
