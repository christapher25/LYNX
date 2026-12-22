Task: L2 (extractor evaluation)
Role: DEV-A
Branch: llm/l2-eval, STACKED on llm/l1-harness (L1 not merged yet; merge L1 first, then this rebases cleanly: it adds only new files)
Head SHA: 6e5bfbe (round 1; was b5d8db6)
Result: READY
Date: 2026-12-16

## Commands and results
- `python -m pytest tests/test_llm_eval.py -q` -> 16 passed. Pre-commit invariants: 921 passed, 1 skipped.
- No `git rebase` run: the base is the L1 branch, not main.

## Built
- `llm/evaluate.py`, `scripts/llm_evaluate.py` (exit 0 bar met, 1 not met, 3 refused input, 4 second test opening = verdict void).
- Per-type P/R/F1 over 18 types + not_event; macro-F1 over classes with >= 5 gold items, rest pooled to `rare` and listed with counts; bootstrap 10,000 resamples seed 0 (macro-F1, material precision, each per-type F1); material precision; span check; pass_bar (a figure that cannot be computed, or invariance not run, is FAIL); human ceiling reusing `tools/labeling/agreement.py`; adjudication loader; `check_invariance` (real name + 3 substitutes, L1 Extractor interface); append-only test-opening log.

## Mutation proofs (restored with git checkout)
macro over all classes: 3 tests; bootstrap unseeded: 1; material precision counting minor: 1; span check skipped: 1; kappa from the wrong file pair: 2 (a contrived mutant, since the code never reads adjudicated labels for the human kappa).

## Interpretations / differences for LEAD
1. The pooled `rare` class enters the macro only if it has >= 5 gold items itself (same rule). The prereg does not say; change if you read it otherwise.
2. The bootstrap fixes the class set from the full sample, it does not re-qualify classes inside each resample.
3. A prediction file holds events only (L1 writes no row for a non-event): a missing id is predicted not_event. A prediction id not in gold is refused.
4. Gold columns: item_id, is_event, event_type, polarity (-1/0/1), magnitude, horizon, source_span, text (the label.py format plus text). Adjudicated file: item_id, is_event, 4 fields, source_span, reason, unresolved.
5. Test-file opening is keyed by the role given on the command line (`--role test`), logged by path and SHA-256. Wiring it to the real split file comes with the split.
6. Invariance is run by a function; the CLI takes its result as an argument for now, so a real run needs a small wrapper (LEAD, with the real extractor).
7. Long job for LEAD: none.


## Round 1 fixes (TESTER CHANGES REQUIRED at b5d8db6, L2-test.md) - head 7d99110
1. MEDIUM bar tolerance: figures are rounded to 9 decimals before the comparison with 0.70 / 0.80 / 1.0 (three classes at exactly 7/10 now PASS; 0.6999 still FAILs).
2. MEDIUM test opening: `scripts/llm_evaluate.py` loads and validates gold and predictions first and logs the opening only after that, so a typo or refused file cannot use up the one test opening.
3. LOW adjudication: a double item where the originals differ and that has no adjudicated row refuses `human_ceiling` ("incomplete").
4. LOW invariance: names are swapped in any case and across any whitespace, and the ticker and ISIN are swapped too; an item where nothing could be substituted is reported as a change (the check would be blind there). The span is read with the substitute name normalised in any case.
Tests: 21 passed (5 new). With the TESTER file at b5d8db6 all 5 strict-xfail cases XPASS (fixed); remove their DEFECT marks. Pre-commit invariants: 921 passed, 1 skipped.
Mutants (new, all killed): no tolerance 1 test; opening logged first 2; missing adjudication allowed 1; ISIN/ticker not swapped 1; case-sensitive swap survived at first, so I added a test (leak on the name's second word) and it is killed by 1.
NOTE: L2 still sits on the OLD L1 (rebase denied by the permission prompt); evaluate.py does not import L1's new masking helper, it carries its own whitespace pattern, so it works on either L1.

## Merge of main (owner: merge, no rebase) - head 0c83502
`git merge main` into llm/l2-eval (main d10551f has L1 merged): clean, no conflicts. Tests on the merged tree: test_llm_eval + test_llm_harness + test_L1_tester + test_llm_boundaries = 168 passed. The TESTER's tester/L2 file is not on this branch; re-check only the merge.
