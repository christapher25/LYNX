# R25-2 DEV-A report: floating-point audit of the decision path
Branch row25/fp-audit from main (before R25-1 merged), head 73b2ede. Nothing pushed. The hook suite passed.

## Deliverables
- docs/vanta/FP_DETERMINISM.md: 14 operations with file:line, kind, what each reaches, synthetic flip count, and a "real-data flips" column for LEAD.
- tests/fp_perturb.py: harness (`count_flips` for operations exp / ess / pvalue, `count_input_flips` for b1 and the regime posterior; ±4 ulps, random sign per element, several seeds). LEAD runs these on stored real-data inputs.
- tests/test_R25-2_fp_audit.py: 13 tests (1 skipped until R25-1 is on the branch).

## Results (synthetic world: 62 weeks x 250 symbols, 3 decision dates, 4 arms)
- 0 decision flips for each of: np.exp in gate.py and m2.py; the Kish ESS; the conformal p-value sums; the model mean (b1) input; the regime posterior input. The HMM's EM: moving every log-likelihood by 4 ulps keeps the chosen restart and the posterior (max diff < 1e-9).
- The harness is sensitive: with the ESS floor set to the ESS exactly, a 4-ulp move flips the fallback; a p-value exactly on the BH line is selected and one ulp above is not. A flip needs an exact boundary hit.
- No product code changed (nothing flips; the brief says do not fix what does not flip). No tolerance rule proposed.
- Hashes (item 4): all 14 hash call sites in forward_log.py hash serialised bytes written once or file bytes read back; pinned by a test. recheck compares with a 1e-12 tolerance and never hashes a recomputation.

## For LEAD (real-data part and the one real risk)
1. Run `count_flips` / `count_input_flips` on stored inputs and fill the table.
2. Biggest open item is not an ulp issue: `fit_hmm`'s EM (stop rule and best-restart argmax on log-likelihoods) could differ by more than ulps across CPUs. Measure it by refitting once under a different BLAS configuration and comparing pi. If it differs, the fix is to persist the fitted HMM parameters at fit time (a stored value, no rule change). Any tolerance or rounding rule would change the pre-registered rule and is NEEDS OWNER.

## Mutants (the brief's "remove each fix" has no fixes to remove, so these test the measurement itself)
- nudge made a no-op: 2 tests fail.
- the ess operation left unpatched: the sensitivity test fails.
Restored: 13 passed, 1 skipped.

## Disclosed
- Tests and doc are in one commit (no code commit follows because nothing needed fixing).
- The skipped test needs ols_fsum (R25-1), now merged on main; it will run after this branch merges main.
- A throwaway scratch script I used for the HMM probe was written in the worktree root and removed with Python's os.remove (my own file, never committed).
