Task: L2
Role: TESTER
Branch: tester/L2-r1 (from llm/l2-eval 6e5bfbe, stacked on the OLD L1 1cf40c3)
Head SHA: 6e5bfbe (round 1). Tester branch SHA: 2e2c9aa (6e5bfbe + tests/test_L2_tester.py, 34 tests), nothing pushed. Supersedes tester/L2 (39d7102, for b5d8db6).
Date: 2026-12-16
Result: APPROVED

APPROVED at 6e5bfbe: all five round-0 defects are fixed and verified, I found nothing above LOW, and every mutant on the changed code is killed. Two LOW items are pinned as strict xfail for DEV-A to take when convenient; neither stops the synthetic work this task covers.

## Round-0 findings, status at 6e5bfbe
1. MEDIUM bar at exactly 0.70: FIXED. Figures are rounded to 9 places before the comparison: three classes each at F1 7/10 (true 0.70, float 0.6999999999999998) now PASS; 0.69999 and a span share of 0.99999 still FAIL.
2. MEDIUM test opening burned by a refused run: FIXED. Gold and predictions are loaded and validated first and the opening is logged only afterwards: a mistyped --pred leaves no log, a scored run logs exactly once.
3. LOW unadjudicated disagreement: FIXED. human_ceiling refuses ("the adjudication is incomplete") when originals differ and no adjudicated row exists; a complete adjudication is accepted and an agreeing item needs none.
4. LOW invariance blind spots: FIXED for case, whitespace, ISIN and ticker: the swap is case-insensitive, whole-word, spans any whitespace, inserts the replacement literally (backslashes and group syntax safe), and an item with nothing to substitute is reported as a change instead of passing.
5. The old pinned xfails all turned into passes at this head; I removed the marks (they are plain tests now).

## New findings (both LOW)
F5. LOW, llm/evaluate.py `_swap`: the full legal name, the ticker and the ISIN are swapped, but an announcement that writes the company as "Alpha Industries Ltd" or "Alpha Industries" (very common) has only the ticker-like first word swapped; "Industries" (and "Ltd") stay, so an extractor keyed on the rest of the name is reported invariant. Fix: also swap the name without its suffix, the suffix spellings (Ltd, Ltd., Limited), and every leading run of the name's words. Test: test_invariance_catches_a_leak_through_an_abbreviated_company_name (xfail strict). L1's masker (the real defence) works from the symbol master's names, so this limits the evaluator's power to detect a leak, not the leak itself.
F6. LOW, scripts/llm_evaluate.py: a negative `--bootstrap` passes argparse, the files load, the test opening is LOGGED, and the resampling then raises a traceback: one opening used up. Fix: validate `--bootstrap >= 1` (argparse type) before anything is read. Test: test_a_bad_bootstrap_count_cannot_use_up_the_test_opening (xfail strict).

## INFO (carried, unchanged)
- The CLI alone cannot exit 0 (invariance not run); a role of `dev` on the real test file is not logged; unresolved adjudications are scored; the model kappa and human kappa use slightly different item sets.
- L2 still sits on the OLD L1 (1cf40c3); it adds only new files, DEV says it carries its own whitespace pattern, so it works on either L1.

## Commands and results (detached at 6e5bfbe, then my branch)
- python -m pytest tests/test_llm_eval.py tests/test_L2_tester.py -q: 56 passed, 2 xfailed in 1.48s.
- My file three runs: 56 passed (with DEV's), 2 xfailed each time (about 1 s).
- Pre-commit hook on my commit passed the invariant suite.
- Nothing written under data\; data/labeling never opened; no model; log paths in tmp_path.

## Mutants killed (scratch edits, restored by git checkout, tree clean)
Rounding removed (2 of my tests); test opening logged before loading (2); missing-adjudication check off (mine and DEV's); case-sensitive swap (mine); ISIN and ticker not swapped (2); blind item not reported (mine and DEV's). Round-0 mutants (MIN_GOLD, rare, SHA match, corrupt log, empty span, bootstrap seed, percentile, refusal key) remain killed.

## For LEAD
- Merge L2 (6e5bfbe) and tester/L2-r1 (2e2c9aa); the latter replaces tester/L2. F5 and F6 can go to DEV-A in a later task; when fixed their two xfail marks turn into failures and are removed.
- Merge order is still L1 (after its F5), then L2, then L3 (which has its own open findings).
