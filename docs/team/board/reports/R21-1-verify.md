APPROVED
Task: R21-1
Role: VERIFIER
Branch: row21/parser-fix
Head SHA: 2c9edf7
Result: APPROVED
Date: 2026-11-12

Re-issue for 2c9edf7 = 7430cd6 + merge of main (R20-7 files only). git diff 7430cd6 2c9edf7 on data/corporate_action_parser.py and tests/test_corporate_action_parser.py is empty; parser tests re-run: pass. The review below (written for 7430cd6, including my independent 337 gain / 4 lose check on all stored rows) applies unchanged. The dev left both MINOR findings unchanged; I agree they are fail-safe and need no change.

Task: R21-1
Role: VERIFIER
Branch: row21/parser-fix
Head SHA: 7430cd6
Result: APPROVED
Date: 2026-11-12

No BLOCKING findings. git diff main...7430cd6 = exactly the 2 allowed files (data/corporate_action_parser.py, tests/test_corporate_action_parser.py); nothing else (not the ingester, adjust_prices, or any stored file). Tests re-run in LYNX_V1-verify: tests/test_corporate_action_parser.py + tests/test_ingest_corporate_actions.py = 188 passed in 4.8 s.

## Independent read-only check on the real stored files (my own script, old parser from main vs new parser, all 36,836 stored rows of every action type; nothing written)
- split: 337 rows gain a factor (none -> value). bonus: 4 rows lose their factor, exactly COROMANDEL 2012-07-13 (0.5), DRREDDY 2011-03-17 (0.142857), NTPC 2015-03-20 (0.5), ZEEL 2014-03-03 (0.045455).
- Nothing else changes: 0 rows with a changed factor, 0 rows with a changed action_type, 0 other factor losses, in any action type. This matches the dev's numbers (337 / 4) and LEAD's expectation (about 338 / the four).
- Sampled gains look right: "Face Value Split (Sub-Division) - From Rs 2/- Per Share To Re 1/- Per Share" -> 0.5, "Fv Split Rs.10/- To Rs.2/" -> 0.2, "Face Value Split Rs 10 To Rs 5" -> 0.5, "From Rs 10/- ... To Re 1/-" -> 0.1.

## Findings
1. MINOR (brief item 3): the non-equity test is a plain subject search (`debenture|preference|warrant|\bpref\b|\bncds?\b|\bbonds?\b`). An equity bonus whose subject merely mentions one of these words (for example a company-style name or "post conversion of warrants") would lose its factor and then not adjust prices. On the real data only the four intended rows are hit, so nothing is wrongly dropped today; future NSE wordings could. Fix (optional): leave as is and let the guard / unexplained-moves report surface it; a future change would be an owner decision.
2. MINOR (brief item 1): the wide pattern is searched after the first split / sub-division keyword and pairs the FIRST Rs/Re amount with the first "to Rs/Re" amount after it. A subject with another rupee amount between the keyword and the real pair would mis-pair; the dev found and fixed the dividend-before-keyword variant (original pattern first, wide only after the keyword, 7 tests). The real-data diff above shows no mis-pairing among the 337 gains, only plain factors (0.1, 0.2, 0.5 ...), so no action.
3. INFO for LEAD/owner: this task changes no stored data, so the 4 bonus rows still hold their old equity factors in the files until the R21-2 changes list and a later apply task. One split ("Split Us 64 Into 2 Parts", UTIUS64-CI 2002-10-25, a fund split) stays low/None by design.

## Checks that passed
- Item 1: face values parsed with Rs / Rs. / Re / Re. (any case), "from" optional, "/-", "Per Share" and trailing text tolerated; high only when both amounts are > 0 and different, so equal, zero or one number -> low and factor None (never guessed); consolidation gives a factor > 1. The original strict pattern is tried first over the whole subject, so every subject that parsed before parses identically.
- Item 2: branch order unchanged (bonus first, then split, then the rest); no other branch touched, confirmed by the full old-vs-new diff above (no type changes in 36,836 rows).
- Item 3: non-equity bonus keeps action_type bonus and records the ratio but confidence is low, so adjustment_factor() is None; "Bondada" / "Prefecture" are not matched (whole-word tests); equity bonuses keep their factors.
- Item 4/5: 28 pre-existing parses frozen as regression tests with values from the unmodified parser; no network or file access in the parser (source test).
- Mutation proofs M1-M5 as reported map to tests I read (wordings, real subjects, non-equity bonus, equal values, original-pattern-first); the dev disclosed that M5 first survived and added the test that catches it.
- No pre-registered value touched; missing stays missing; nothing written under data\. Not re-run: tests/invariants (825 at the author's pre-commit; TESTER).
