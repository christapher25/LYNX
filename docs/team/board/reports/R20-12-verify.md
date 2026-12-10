APPROVED

Task: R20-12
Role: TESTER (verifier checks, lean mode)
Branch: row20/refresh-retry-failed (checked detached at 92526cb)
Head SHA: 92526cb
Result: APPROVED
Date: 2026-12-07

## Findings
1. MINOR. data/ingest_corporate_actions.py:541 (`recovered = sorted(set(first_pass_failed) - set(failed))`). Brief item 3 asks the summary to report "recovered". A symbol whose retry returns `skipped` (its file gone mid-run) is not in `failed`, so it is reported recovered, gets no manifest record, and the run exits 0. Same as TESTER finding 1 in R20-12-test.md, pinned by the strict xfail on tester/R20-12 (16ef1d5). Minimal fix: count as recovered only symbols that a retry round returned `ok` for; remove the xfail marker in the same commit. Rare (a file deleted during a run); not blocking.
2. MINOR. data/ingest_corporate_actions.py:85-94: the new constants and `_retry_wait` split the `REQUEST_DELAY` comment, leaving `# more fragile dynamic API, not the static archive` dangling under `_retry_wait`. Cosmetic: move it back to directly under line 85 (`REQUEST_DELAY`).
3. MINOR (info). `requests` in the return dict and the planned-requests log line still count one pass only; retried requests are not added. No brief requirement; mention only so the number is not read as the total.

## Checks that passed
a. Every behaviour maps to the brief: retry only failed symbols (item 1), 2 rounds / 60 s wait as module constants with an injectable `_retry_wait` (item 1), recovered symbol gets the normal `ok` record and its rows logged `NEW action` and counted in `gained`/`skipped_by_type` through the same `handle()` (item 2), exit 1 only if a symbol fails after the last round, summary with first-pass failed / recovered / still failing and names (item 3), `--symbols` uses the same path (item 5). Invented behaviour: none beyond the dev's stated difference 1 (a `failed` manifest record only after the last round), which the brief allows (it only requires the last record of a recovered symbol not be `failed`).
b. Nothing missing. All four tests-first cases exist and assert the behaviour (fails twice then succeeds: exit 0, one copy of the row, 3 calls, waits [60, 60], last record ok; fails three times: exit 1, file byte-identical, named in the summary; no failures: no wait; retry fetches only the failed symbol by call counts). Mutations (a)-(d) reported by the dev; TESTER killed 5 more.
c. No pre-registered value involved.
d. Leakage/data rules: not applicable (an ingester). Item 4 holds: the pre-refresh_from refusal is kept in retries (test_r20_12_retry_keeps_the_pre_refresh_from_refusal); schema handling and merge rules are unchanged (the same `refresh_symbol`); a failed attempt never writes, so a retry cannot duplicate rows.
e. Conventions: Loguru `log`, no print; no new dependency (tenacity per request unchanged; this is a symbol-level layer); same pool and global rate limiter per round; manifest flushed per pass, so an interrupt keeps finished records (tested by TESTER). Allowed paths only: the two files named in the brief. Full-history mode untouched.
f. Tests read: they assert exit codes, bytes, call counts, waits, manifest statuses and the summary regex, not just "no exception".
g. No hand calculation asked.
- Branch vs main: main has one later commit (e22a42e, docs/team only); no overlap with these files.
- `python -m pytest tests/test_ingest_corporate_actions.py tests/test_run_data_refresh.py -q` at 92526cb → `205 passed in 7.33s`. Invariant suite at this SHA: 825 passed (R20-12-test.md).
