# R25-4 security review and history check (LEAD)

Head SHA: 369d7af (row25/ess-exact; main merged in)
Result: CLEAR. **Merge only on the owner's yes (OWNER.md item T).**

## Review
- `kish_ess`: scale by the max, then `math.fsum` for both sums, then `s*s/q`.
  - Empty input gives 0. Non-finite or non-positive-max inputs keep the old formula exactly (a NaN still gives 0, as before; gate.py:110 checks finiteness before calling).
  - The floor, the strict `<` and the callers are unchanged.
- `scripts/check_ess_change.py` is read-only and writes only logs/. Stored logs hold no weights, so it uses n_calibration as the ESS of an equal-weight call (weaker than LEAD's live check below).

## LEAD probe of the function at 369d7af
- 20,000 random equal-weight cases (n from 1 to 999, weights from about e^-30 to 1): 0 inexact. 200 equal weights of 0.676982 give exactly 200.0, where the old formula gave 199.99999999999991.
- Edge cases: empty gives 0.0; all-zero gives 0.0; a NaN gives 0.0 (unchanged); two subnormal 1e-320 weights give 2.0 (the old formula underflowed to 0; real weights are at least about e^-4, so this is not reachable).
- On 5000 random weights the relative difference from the old formula is 3.6e-16.

## Real-data history check (LEAD, live recompute with real weights)
The new `kish_ess` was patched into the gate, and every decision of M4 floor run 0 was recomputed, all weeks, with every decision column compared:

| h | decisions per arm | changed decisions (a, b, c, ungated) | published (a, b, c), old = new |
|---|---|---|---|
| 5 | 108,780 | 0, 0, 0, 0 | 50, 76, 38 |
| 20 | 108,780 | 0, 0, 0, 0 | 370, 498, 370 |
| 60 | 108,780 | 0, 0, 0, 0 | 1369, 1448, 1327 |

No recorded M4 decision changes. Combined with the earlier scan (n = 200 never occurs; the largest equal-weight call had 197 rows), the fix only closes the latent boundary case.

## Rounds 2 and 3 (49355aa, ceab5cd): CLEAR
- Round 3's non-finite path is main's (d69ff5e) guarded expression character for character: [1, nan] gives 0.0 and inf gives NaN, as today. Round 2's unguarded path (LEAD's wrong instruction) is reverted.
- The finite path divides by |w|.max(): identical to w.max() for positive weights; all-zero gives 0 by an explicit branch.
- Probed: underflowing equal weights ([1e-300]*2, [5e-324]*3) give n where main gave 0.0. This is an intended finite-path improvement, unreachable for exp age weights in the gate's range.
- check_ess_change counts only equal-weight boundary rows (|effective_n - n| < 1e-6). The FP_DETERMINISM row 15 is documentation only.
- The changed paths since d69ff5e are only gate.py, check_ess_change.py, FP_DETERMINISM.md and the test file.
