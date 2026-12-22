APPROVED
Task: L2 (extractor evaluation)
Role: VERIFIER
Branch: llm/l2-eval (stacked on old L1 1cf40c3; L2 adds only llm/evaluate.py, scripts/llm_evaluate.py, tests/test_llm_eval.py)
Head SHA: 6e5bfbe
Result: APPROVED
Date: 2026-12-16

No BLOCKING findings. Merge note for LEAD: L2 sits on the OLD L1 (1cf40c3); merge L1 first, then main into this branch (no rebase).

## Findings
1. MINOR (brief item 8, scripts/llm_evaluate.py:16-40): the CLI never calls human_ceiling or the adjudication loader, so "within noise" is only produced by the library function (llm/evaluate.py:284-287), not printed. Library and tests cover it; wire the CLI (--first/--second/--adjudicated) before the real run, or LEAD's wrapper does it.
2. MINOR (llm/evaluate.py:19-20, 124-125): the pooled `rare` class enters the macro only if it reaches 5 gold items. PREREG O-5 (section 4) is silent; DEV flagged it as interpretation 1. It is a pre-registered-ambiguity choice made before any result exists; LEAD should confirm it and record it as an amendment (section 9) before the real test run.
3. MINOR (brief item 11, scripts/llm_evaluate.py:20): the test guard keys on the self-declared `--role test`; a test file passed as `--role dev` is not logged. Wire to the split file with the split (DEV noted). Until then the "opened once" control is procedural.
4. MINOR (scripts/llm_evaluate.py:23): `--bootstrap` <= 0 is not rejected before the opening is logged (TESTER F6, still open as strict xfail). Fix: argparse type requiring >= 1.
5. MINOR (llm/evaluate.py:302, TESTER F5): invariance swaps only the full name, ticker and ISIN; "Alpha Industries"/"Ltd" variants stay, which can hide a leak. Limits the evaluator, not the extractor; L1's masker is the real defence.
6. MINOR (CLAUDE.md convention "Loguru not print()"): scripts/llm_evaluate.py:28-39 and evaluate.py:341 use print for CLI output. Acceptable for a CLI report; use logger for the refusal and SECOND OPENING lines if the convention is strict.

## Checks that passed
- a. Every behaviour maps to L2.md items 1-11 / PREREG 2a, 3, 4, O-5; nothing invented beyond the tolerance (item below) and the DEV interpretations 1-6, all disclosed.
- b. Everything asked is present: P/R/F1, macro with >=5 rule and excluded counts, 10,000-resample seed-0 bootstrap (evaluate.py:178-206, rng default_rng(0), class set fixed), material precision (:159), span check (:169, missing text = failure), pass_bar with uncomputable = FAIL (:220), kappa via tools/labeling/agreement.py not forked (:268-272), adjudication refusals (:245-262, incl. no reason / agreeing originals / incomplete), invariance with real name + 3 substitutes, append-only test log with SECOND OPENING and exit 4.
- c. Pre-registered values unchanged: BAR 0.70/0.80/1.0, MIN_GOLD 5, 10_000, seed 0. The 9-decimal rounding before comparison (:222) only removes float noise (0.6999999999999998 for exactly 7/10); 0.69999 still FAILs (tested).
- d. Leakage: no future data; no full-history statistics; gold is read from files only; kappa on the two ORIGINAL files, model compared with adjudicated gold on the same items (PREREG 2a.2, 3). Opening is logged only after load/validation (scripts:26-28).
- e. Paths via config.LLM_OUTPUT_DIR (config.py:258); no secrets; no deletes; writes only the log and an explicit --out.
- f. Tests read: hand cases, 0.70 boundary, seed determinism, material-precision edge cases, span 99/100, kappa equality with agreement.py, adjudication refusals, planted name-sensitive extractor, second opening flagged; TESTER tester/L2-r1 (2e2c9aa) APPROVED with mutants killed.
- g. Hand calculation: gold A5/B5/not_event5, predictions A tp4 (1 missed to not_event), B tp5, not_event tp5 fp1 -> F1 = 8/9, 1, 10/11 -> macro 0.93266; code returned 0.93266 (other 16 classes have 0 gold, excluded, pooled rare 0 < 5 so not in macro).
- Ran: pytest tests/test_llm_eval.py tests/invariants/test_llm_boundaries.py -> 24 passed (RAM free 6.2 GB).

## Re-check at the merged head 0c83502 (main d10551f merged into llm/l2-eval), 2026-12-16
APPROVED at 0c83502 as well: llm/evaluate.py, scripts/llm_evaluate.py and tests/test_llm_eval.py are byte-identical to 6e5bfbe (empty diff); the merge only brings in L1 (d10551f). L2, L3, L1 tests together: 134 passed at d2816f9. Findings 1-6 above stand.
