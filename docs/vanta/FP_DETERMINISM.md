# Floating-point determinism of the decision path (R25-2)

Question: which floating-point operations feed a publish / no-publish decision, a rank cut, a threshold or a stored value in the live path, and could a
different CPU (BLAS kernel, SIMD `exp`, summation order) flip one? R25-1 found one (`np.polyfit` in the v4 reconstruction) and replaced it with an exact fit.
Method: `tests/fp_perturb.py` moves one operation by +-4 ulps (random sign per element, 3 seeds) and counts decision flips across all arms;
`tests/test_R25-2_fp_audit.py` runs it on a synthetic world (62 weeks x 250 symbols, 3 decision dates). **LEAD repeats the count on stored real-data
inputs with `count_flips` and `count_input_flips`; the real-data numbers belong in the table below.** Zero flips on synthetic data is a measurement,
not a proof: a flip needs a quantity to sit within a few ulps of a strict threshold, which is a boundary event of probability about 1e-13 per comparison
for continuous values (the boundary tests show the comparison is strict, so a hit would flip).

## The operations
| # | file:line | operation | kind | reaches | synthetic flips (+-4 ulps) | real-data flips |
|---|---|---|---|---|---|---|
| 1 | vanta/forward_log.py:756 `_score` | `preds.mean(axis=0)` over the 5 seed models; CatBoost `predict` | CatBoost + numpy reduction | b1 -> weekly percentile rank (ties) -> gate scores | 0 (`b1` input perturbation) | 0 flips (M4 h20 floor r0, 2025, 9920 decisions per arm; reports/R25-2-sec.md) |
| 2 | vanta/m1b.py:43 `percentile_rank` | `rank(method="average") / n` | order only | percentile scores, conformal comparison `s_cal >= s_test` | n/a: depends on the order of b1 only; flips only if two b1 values within ulps swap | covered by the b1 and posterior perturbations: 0 flips (M4 h20 floor r0, 2025, 9920 decisions per arm; reports/R25-2-sec.md) |
| 3 | vanta/regime.py:70, 91-94 (`filter_posterior`) | `np.log`, `@` (matmul), `np.exp`, normalise | BLAS (tiny 3x3) + SIMD exp/log | pi_T -> gate weights, arm c stress test, arm b state | 0 (`pi` input perturbation) | 0 flips (M4 h20 floor r0, 2025, 9920 decisions per arm; reports/R25-2-sec.md) |
| 4 | vanta/regime.py:150-232 (`fit_hmm`, `_run_em`) | EM (E step with exp/matmul, M step sums), EM stop `abs(ll - prev) < tol * max(1, abs(ll))`, best restart `argmax(lls)`, `nanpercentile` winsorising | iterative, order-dependent sums; strict comparisons on log-likelihoods | the fitted HMM -> every pi (the fit is cached under a key that hashes inputs and regime.py, so it is written once per key) | 0, the restart and posterior unchanged (<1e-9) when every ll moves 4 ulps | LEAD: refit once with a different BLAS thread count / `OPENBLAS_CORETYPE` and compare pi |
| 5 | vanta/gate.py:24-25 `regime_age_weights`; gate.py:109; m2.py:121 | `np.exp(-age/tau) * np.exp(-L1)` | SIMD exp | weights -> p-values, ESS | 0 (`exp`) | 0 flips (M4 h20 floor r0, 2025, 9920 decisions per arm; reports/R25-2-sec.md) |
| 6 | vanta/gate.py:95 `kish_ess`, used at gate.py:112 and m2.py:125 | `w.sum()**2 / (w**2).sum()` compared with `ess < ess_floor` (strict, floor 200) | pairwise sum (order fixed by length) | age-only fallback flag; arm b abstention | 0 (`ess`) | 0 flips (M4 h20 floor r0, 2025, 9920 decisions per arm; reports/R25-2-sec.md) |
| 7 | vanta/gate.py:36-45 `conformal_pvalues` | `w.sum()`, `np.cumsum` of loser weights, `searchsorted` on scores | sequential cumsum, pairwise sum | p-values | 0 (`pvalue`) | 0 flips (M4 h20 floor r0, 2025, 9920 decisions per arm; reports/R25-2-sec.md) |
| 8 | vanta/gate.py:51-55 `bh_select` | `p <= q * arange / m` (strict-equality-sensitive), stable argsort | exact comparison | in_bh_set -> published | covered by 5-7 | 0 flips (M4 h20 floor r0, 2025, 9920 decisions per arm; reports/R25-2-sec.md) |
| 9 | vanta/gate.py:119-121 | sort key `(p, -score, i)` | exact comparison (ties) | the cap-10 order | covered | 0 flips (M4 h20 floor r0, 2025, 9920 decisions per arm; reports/R25-2-sec.md) |
| 10 | vanta/m2.py:108 | `p2 >= STRESS_ABSTAIN_P` (0.5) | exact comparison on pi | arm c abstention | covered by 3 | 0 flips (M4 h20 floor r0, 2025, 9920 decisions per arm; reports/R25-2-sec.md) |
| 11 | vanta/m2.py:118 | `argmax(pi)` against the argmax of each calibration row | exact comparison | arm b calibration set | covered by 3 | 0 flips (M4 h20 floor r0, 2025, 9920 decisions per arm; reports/R25-2-sec.md) |
| 12 | vanta/m1.py:79-81 `newey_west_se` | `d @ d` (BLAS dot) | BLAS | M1/M4 research reports and go criteria; **not** in the forward log (asserted by a test) | relative change < 1e-12 | n/a |
| 13 | vanta/m1.py:191 (v4 reconstruction fit) | `np.polyfit` -> `ols_fsum` | LAPACK -> exact | not the forward log; fixed in R25-1 (row25/ci-fix) | exact | done |
| 14 | vanta/forward_log.py `_same_outcome` (recheck) | `np.allclose(..., atol=1e-12)` on y_net recomputed from prices | tolerance, element-wise arithmetic only | the corrections list, never a decision | n/a | n/a |
| 15 | vanta/gate.py `kish_ess` (R25-4, branch row25/ess-exact) | max-scale, then `math.fsum` of u and u*u; `s*s/q` | correctly rounded sums, independent of order | age-only fallback flag; arm b abstention (strict `ess < 200`) | exact: n equal weights give exactly n; non-finite weights return the old unguarded formula (NaN stays NaN); all-zero gives 0 | `scripts/check_ess_change.py` reads stored logs, counts only equal-weight calls at n = floor; merges on the owner's OK (item T) |

## Hashes (item 4)
Every `sha256_bytes` / `sha256_file` call in `vanta/forward_log.py` (14 sites, pinned by `test_every_hash_in_the_forward_log_is_of_bytes_written_once...`)
hashes either the serialised bytes of something written once (parquet, JSON) or the bytes of a file read back. None hashes a recomputed float. The
model hash is the hash of the manifest of the saved files (integrity, not a fit fingerprint: CatBoost writes a timestamp and a random model_guid; see R24-2).
`recheck` does not hash recomputations; it compares y_net with a tolerance of 1e-12.

## Real-data results (LEAD, reports/R25-2-sec.md; M4 h20 floor r0, the last 52 weeks (2025), 9920 decisions per arm)
- Rows 3-11: **0 flips** for +-4 ulps x 3 seeds on `exp`, the Kish ESS, the p-value sums, b1 and pi.
- Row 4 (HMM): refits under OpenBLAS Nehalem, Sandybridge and Prescott give max parameter difference 3.3e-16 and posterior difference 2.5e-15, with
  0 state or abstention flips; 1 thread is bit-identical. **Persisting the fitted HMM parameters is therefore not needed.**
- Margins on the same cell (TESTER's `min_margins`), relative distance of each decided quantity to its strict threshold: ESS to the floor 0.050; sorted
  p-values to the BH line 1.16e-3; stress posterior to 0.5 0.137. All are about 12 orders of magnitude above a few ulps.
- NumPy's SIMD `exp` was NOT varied: AVX2 is the baseline in this build and `NPY_DISABLE_CPU_FEATURES` had no effect, so the `exp` result is for this
  build's kernel only. The HMM under a different SIMD `exp` was likewise not varied (only BLAS).
- CatBoost compares features as float32, so float64 differences of CPU size practically cannot cross a split border (residual: a float64 value within 4 ulps of both a float32 rounding midpoint and a border, about 1e-8 per feature value; TESTER); one float32 step moves b1 by a whole leaf
  (TESTER checked this on CatBoost 1.2.10). The model-mean row (1) is therefore decided by float32 feature values, not by the last bits of the mean.
- The p-value sums depend on the row order at about 1.7e-16 (not CPU-related; it matters only at an exact BH-line hit). INFO, not fixed.
- Latent finding, see R25-4 (`tasks/R25-4.md`): `kish_ess` with equal weights gives an integer ESS, and at exactly 200 rows the float result is decided by
  rounding against the strict floor. No recorded decision is affected (the largest equal-weight call had 197 rows); the fix (max-scale, then `fsum`)
  is built separately and merges only on the owner's OK (item T).

## Findings
- No operation flips a decision on the synthetic world at +-4 ulps, so nothing was changed (R25-2: "do not fix what does not flip").
- The harness is sensitive: with the ESS floor set exactly to the ESS, a 4-ulp move flips the fallback (test), and a p-value exactly on the BH line is
  selected while one ulp above it is not (test). So a flip needs an exact boundary hit, not mere closeness.
- The largest open risk is not an ulp but an amplification: the HMM's EM (row 4). If two CPUs stop EM one iteration apart or pick a different restart,
  pi differs by far more than ulps. The synthetic test shows stability when the log-likelihood moves 4 ulps, but only a real-data refit under a different
  BLAS configuration can measure it. That was LEAD's part; the result is under "Real-data results" (no difference, persisting is not needed). If pi differs, the fix is to persist the fitted HMM parameters at fit time and have decide read
  them (a stored value, like the models), which changes no decision rule. A tolerance or rounding rule for any comparison above would change the
  pre-registered rule and is **NEEDS OWNER**.
- Items 1-2: the CatBoost mean can differ in the last bits across CPUs; it matters only if two b1 values within ulps swap order (a tie-like event).
  The calibration scores that the gate compares against are stored once (calibration/scores.parquet), so a decision never mixes two CPUs' scores.
