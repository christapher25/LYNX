APPROVED (the "no product change" conclusion follows, with three recommendations that make it evidence rather than expectation)

# R25-2 test report (TESTER, 2026-12-10)
Head **73b2ede** on row25/fp-audit. I reviewed only the branch's own three files (docs/vanta/FP_DETERMINISM.md, tests/fp_perturb.py, tests/test_R25-2_fp_audit.py); R23-1a's commits are carried on the branch (LEAD's merge-order note stands). I read DEV-A's report and LEAD's real-data measurements in R25-2-sec.md. DEV-A's doc commit with the real-data column had not landed when I wrote this; if it changes the doc or harness, I will recheck.
My tests: `tests/test_R25-2_tester.py` (9), **not yet committed** (free RAM 2.7 GB, below LEAD's 3.5 GB rule for commits, because the hook runs the full invariant suite). The file is on disk in the LYNX_V1-test worktree; I will commit it to `tester/R25-2` when RAM allows. Free RAM kept all runs to single small processes.

## Suites (single files, 3 passes for mine)
| Suite | Result |
|---|---|
| tests/test_R25-2_tester.py (mine) | 9 passed every pass |
| tests/test_R25-2_fp_audit.py (DEV-A) | 13 passed, 1 skipped (waits for R25-1 on the branch) |
| tests/invariants | not run (RAM rule) |

## The question: could the harness miss a real flip?
**What the harness does right (checked):**
- Both `exp` proxies are installed and used: one in gate.py and one in m2.py (test with a spy; a mutant that patches gate.py only, and one where m2.py reaches exp under another name, are both caught). The `ess` and `pvalue` perturbations replace the module-level names that the call sites in gate.py (lines 110, 116, 128) and m2.py (`G.kish_ess`) use, and they are called in a run (counted).
- The perturbation is applied to each operation's OUTPUT, ±4 ulps with a random sign per element: that covers a CPU-specific SIMD `exp` (a 1 to 2 ulp error) and a different summation order (a few ulps). It is applied after the value is computed, but every consumer reads the perturbed value, so rounding or caching inside the operation does not hide it. Cached values (the regime posterior is cached under a key, the calibration scores are stored once) are written once, so a decision never mixes two CPUs.
- Exact-tie behaviour is not CPU-dependent: equal percentile scores always get equal p-values (the p-value is a function of the score; test), and all comparisons use IEEE `+ - * /` and exact compares.

**What "0 flips" does and does not show.** With continuous data, zero flips at 4 ulps is the expected outcome almost whatever the code does: a flip needs a quantity within about 1e-15 (relative) of a strict threshold. The harness is shown to see a flip when one exists (DEV-A's boundary tests, and mine for the margin function), but the real-data count alone cannot distinguish "robust" from "nothing happened to be close". The evidence that does is the **margin**: how far each strict comparison sits from its threshold. I wrote `min_margins(cands, dates)` (in my test file) which returns the smallest relative distance of the ESS from the floor, of the sorted p-values from the BH line, and of the stress posterior from 0.5. On the synthetic world every margin is more than 1e6 times 4 ulps; **LEAD can call it on the real 52-week cell** and report the three numbers beside the 0 flips: a minimum margin of 1e-6, say, is a proof for those weeks, where 0 flips is not.

**What the harness cannot model (none of them flips anything I could construct, but they are not in the doc):**
1. **Upstream features into CatBoost.** A feature next to a quantisation border can change a split, and b1 then jumps by a whole leaf, not by ulps; the b1 perturbation does not model that. I checked it on CatBoost 1.2.10: the border is exactly 0.5; four float64 ulps on a feature sitting ON it change nothing (CatBoost compares float32 values), while one float32 step changes the prediction by a leaf of about 5. So the channel needs a feature difference of about 1e-7 relative, which a CPU difference in a float64 feature computation does not produce; the residual is a float64 value within 4 ulps of a float32 rounding midpoint and of a border (about 1e-8 per value, times the chance of a border there). Worth one sentence in the doc.
2. **HMM EM under a different SIMD `exp` / `log`.** LEAD varied only the OpenBLAS kernel (0 flips, bit-identical at 1 thread); NumPy's SIMD exp could not be varied on this CPU. The restart choice and the stop iteration compare log-likelihoods, and a refit on a CPU with different exp rounding could in principle stop one iteration apart (a difference of the size of the EM tolerance, not of an ulp). Probability tiny (the stop test must land within an ulp of the tolerance), not zero, and not measured.
3. **Row order.** The conformal p-values depend on the order of the calibration rows at the last bit (the cumulative sum of loser weights and `w.sum()`; 1068 of 1500 p-values differed bitwise over 30 permutations, by at most 1.7e-16). The order is fixed by the data, so this is not a CPU effect, and it only matters at an exact BH-line hit, but it is the same class as the R25-1 fit that was made order-independent with `math.fsum`. INFO; pinned.

## Does "no product change" follow?
Yes for what the task asked: ±4-ulp CPU differences in the gate and the regime posterior flip nothing on the synthetic world or on LEAD's 52 weeks (9,920 decisions per arm), the BLAS kernel change moves the HMM by 3e-16 with the same restart, and every hash in the forward log covers bytes written once (item 4). I agree nothing should be changed and no tolerance rule proposed. It follows as a measurement plus a probability argument, and the argument becomes concrete if the margin numbers above are added. The conclusion is conditional on three things being stated in the doc: the margin (not only the flip count), the HMM caveat (SIMD exp not varied), and the float32 cast.

## Recommendations
1. Run `min_margins` on the real cell and put the three numbers in the table.
2. Add to FP_DETERMINISM.md: the CatBoost float32 cast (item 1 above), the unvaried SIMD exp for the HMM, and the row-order note (item 3).
3. Optionally make the p-value sums order-independent (`math.fsum` or sorting the weights within tie groups): not needed for CPU determinism, but it removes the one remaining order-dependent sum.

## Mutants (scratch copy of 73b2ede plus my file; each fails a named test)
| Mutant | Killed by |
|---|---|
| h1 the exp perturbation patches gate.py only | the proxy-use test |
| h2 m2.py takes `exp` through another name (the perturbation would not reach it) | the reach test and the proxy-use test |
After the restore: 9 passed. DEV-A's two mutants (nudge a no-op; `ess` unpatched) are in R25-2-dev.md.
