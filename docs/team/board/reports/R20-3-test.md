APPROVED
Task: R20-3
Role: TESTER
Branch: row20/precutoff-correction (tester tests on tester/R20-3)
Head SHA: 41cb950
Tester branch SHA: 41961be (adds tests/test_R20-3_tester.py only)
Result: APPROVED
Date: 2026-11-11

## Findings
No defect found. Two weak spots in MY tests, not in the code (see mutants). Notes:
1. LOW (by design, stays): two different dividends for one symbol on one ex_date fail the symbol (2 fetched rows match one entry). LEAD already knows.
2. LOW: the mock-based "no .tmp file left" test cannot prove cleanup, because the mocked write_table raises before a temp file exists. The cleanup branch (`tmp.unlink`) is covered only by reading.

## Commands and results (head 41cb950, tracked tree clean; untracked data junction and .env only)
- pytest tests/test_apply_corp_action_correction.py tests/test_ingest_corporate_actions.py -q: 70 passed.
- pytest tests/invariants -q: 825 passed in 173s.
- tests/test_R20-3_tester.py (14 cases) run 3x: 14 passed each time.
- No network (fetch faked), nothing written under data\; the real JSON was not applied.

## Tests added (tests/test_R20-3_tester.py) and mutants
- partial run then rerun (done symbol's bytes unchanged, other completes): killed by exit-code-always-0.
- entries across two calendar years fetch both years: killed by fetching only the max year.
- ex_date exactly on cutoff accepted: killed by `>` -> `>=`.
- NaN / Infinity / true factor exit 2 (killed by allowing non-finite; `true` already rejected by the bool check).
- write failure keeps original bytes: killed by exit-code-always-0; tmp cleanup NOT proven (finding 2).
- missing/malformed top level, missing file, dry-run on present, same-day different-factor bonus: pin behaviour. Mutant "match ignores factor" SURVIVED because the first same-day bonus in my fixture happened to be the right one; the existing T1/T4 tests cover the exact-one-match rule, but my test is order-dependent.
Mutants applied to the script in this worktree and restored from a backup; git diff of the file is clean.
LEAD merges tester/R20-3 with the task.
