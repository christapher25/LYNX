APPROVED
Task: R21-1
Role: TESTER
Branch: row21/parser-fix (tester tests on tester/R21-1)
Head SHA: 2c9edf7
Tester branch SHA: d714963 (unchanged)
Result: APPROVED
Date: 2026-11-12

2c9edf7 is a merge of main (R20-7) into the reviewed 7430cd6. Diff of the task's script and test file between 7430cd6 and 2c9edf7: 0 lines. My report for 7430cd6 (APPROVED) stands.

## Findings
None new.

## Commands and results (head 2c9edf7, tracked tree clean)
- pytest tests/test_corporate_action_parser.py tests/test_ingest_corporate_actions.py -q: 188 passed.
- tests/test_R21-1_tester.py from tester/R21-1: 33 passed.
- pytest tests/invariants -q: 825 passed in 84s.
- No network; nothing written under data\. No new mutants (code identical to the reviewed head).
LEAD merges tester/R21-1 with the task.

## Carried over from my report for 7430cd6 (parser code is identical)
- Independent read-only check on the 36,836 stored corporate-action rows, old parser (main bdb9ee5) vs new: type changed 0; factor gained 337; factor lost 4 (COROMANDEL 2012-07-13, DRREDDY 2011-03-17, NTPC 2015-03-20, ZEEL 2014-03-03, exactly the four expected); different factor on a row that had one: 0. Every gained factor is in (0, 10]: 0.1 x164, 0.2 x105, 0.5 x62, 0.1667 x2, 0.25 x2, 0.3333 x1, 0.4 x1.
- Tests: 33 cases in tests/test_R21-1_tester.py; four mutants killed (bond and pref without word boundary, wide split pattern over the whole subject, usable-pair check dropped).
- LOW notes: the non-equity word list applies to the whole bonus subject (fails safe); an equal or zero face-value pair is now low with no factor.
