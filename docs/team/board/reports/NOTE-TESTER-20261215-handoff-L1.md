Task: L1
Role: TESTER
Branch: none yet (detached at 1cf40c3 in LYNX_V1-test; tester/R24-6 is the branch checked out before)
Head SHA: 1cf40c3
Result: PLANNING
Date: 2026-12-15

L1 review STARTED, not finished (usage limit). No tester/L1 branch and no L1-test.md exist. Order of the queue: L1 (22:55), R27-P2 (22:56, 9064b18), L2 (23:09, b5d8db6). R24-6 is done (R24-6-test.md).

Done: read llm/*.py and scripts/llm_extract.py at 1cf40c3; dev tests 68 passed.

Candidate findings to test (none verified yet):
1. Masking is single-space literal: a company name split by a double space, newline, tab or NBSP in the announcement is not masked and reaches the prompt (llm/masking.py _pattern uses re.escape(name)).
2. `--resume` does not compare the backend/model with run.json["model"], and does not hash the symbol master: a resumed run can mix models or masks in one folder (scripts/llm_extract.py).
3. Duplicate ids in the input: the second item is silently skipped (no ledger line).
4. Weak span: a one-character span or a bare "[COMPANY]" passes the verbatim check.
5. Scrubber refusal drops any announcement with an email or phone (common in real announcements): expected refusal rate unknown (INFO).
6. checkpoint.json rewritten whole after every item (O(n^2) on large runs, INFO).
To do: write tests/test_L1_tester.py on tester/L1 from 1cf40c3, pin the defects as strict xfail, usable_from boundary checks at 19:00 IST (also given in UTC), mutants, three-run flakiness, then reports\L1-test.md.
