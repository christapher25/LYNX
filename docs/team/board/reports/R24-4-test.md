APPROVED at cd8dfbe (R24-4), with one LOW

# R24-4 test and verify report (TESTER, 2026-12-10)
Head **cd8dfbe** on row24/rehearsal-year (already up to date with main). Tester branch **tester/R24-4 (3992681)**, nothing pushed. Fakes only; no real run.

## Suites (single files, 3 passes)
tests/test_R24-4_tester.py (mine, 22), test_R24-4_rehearsal_year (DEV-A, 8), test_R24-2_rehearsal, test_R24-2_round2, test_R24-2_tester: 76 passed, 1 skipped every pass. tests/invariants run by the pre-commit hook on my commit.

## Items
1. **(a) A week outside --model-year: met.** The decision date's year decides (a week decided 2026-12-25 with label end 2027 is a 2026 week); every off-year week is named in one message; 2026 weeks with 2027 models exit 2 before fit-models (no command recorded).
2. **(b) Calendar ends before the model year: met, and the same test as m4_training.** The preflight refuses when the last session is before Jan 1 of the year; m4_training accepts `sessions[-1] >= first`. Boundary checked on 2025-12-30, 12-31 (refused) and 2026-01-01, 01-05 (accepted); an empty calendar is refused ("none"), not a crash. My test also asserts that m4_training's source still contains the `>=` test. The preflight uses `provider.sessions()`, which for the real provider is `run_m3.capped_sessions(None)`, the very calendar m4_training reads.
3. **Both causes together** are reported in one refusal; the report records step 0 ("preflight", exit 2) and is the only file in the folder; nothing is written outside it.
4. **Default model year = year of the first chosen week;** a week list spanning a year end is refused (the later weeks). Weeks in 2026 with 2026 models proceed, `--year 2026` reaches fit-models and nothing mentions 2027.
5. **The three older R24-2 test files: only 2027 -> 2026**, plus `write_models(root, year=2026)`'s default. I read the diff line by line: no other assertion changed.

## Finding
**LOW, a model year outside 1..9999 crashes instead of refusing.** `--model-year 0`, `-5`, `99999`, `10000000` raise ValueError inside the preflight (`pd.Timestamp(year=...)`), a traceback and exit 1 instead of the documented exit 2 refusal. Nothing has run at that point, so it is only an ugly operator typo; far but valid years (1, 1677, 2262, 2263, 3000) are refused correctly with exit 2. Pinned. Fix: range-check the year first or catch the ValueError.

## Mutants (scratch copy of cd8dfbe + my file; each fails a named test)
Check (a) removed, check (b) removed, boundary `<` to `<=`, default fixed 2027, week label-end year used instead of the decision year, refusal not returning: all killed. Default = last week's year survives: equivalent (a year-end spanning list is refused either way, only the message differs).

## Verdict
APPROVED at cd8dfbe.
