APPROVED

Task: R20-12
Role: TESTER
Branch: row20/refresh-retry-failed (tested detached at 92526cb); tester tests on tester/R20-12
Head SHA: 92526cb
Tester branch SHA: 16ef1d5 (one commit on 92526cb: tests/test_R20-12_tester.py only)
Result: APPROVED
Date: 2026-11-16

## Findings (none blocking)
1. Low. data/ingest_corporate_actions.py:541: `recovered = first_pass_failed - failed`. A symbol that fails the first pass and whose file is gone before its retry gets `refresh_symbol` → `status: "skipped"`. `handle()` (:500) ignores that status, so the symbol is reported as `recovered`, has no manifest record at all, and the run exits 0. This is rare (a file deleted mid-run), but the summary would then say something that did not happen. Minimal fix: count a symbol as recovered only when a retry round returned `ok` for it (collect the ok symbols in `handle`), or treat `skipped` in a retry round as failed. Pinned by `test_file_removed_before_retry_is_not_counted_recovered`, which is xfail(strict=True); remove the marker with the fix.
2. Info. data/ingest_corporate_actions.py:85-94: the new constants and `_retry_wait` were inserted between `REQUEST_DELAY = 0.6   # gentler than the archive fetches — this is NSE's` and its continuation comment, so `# more fragile dynamic API, not the static archive` now dangles under `_retry_wait`. Cosmetic: move that line back up to line 86.
3. Info, confirmed as the dev described (difference 1). If the process dies during a retry wait, the first-pass `ok` records are already flushed, the failed symbol has no record, and its file is untouched. A rerun refreshes it normally and does not double the others (tested).

## Commands and results
- `git switch --detach 92526cb`: no tracked changes. Free RAM 7.5 GB.
- `python -m pytest tests/invariants -q` → `825 passed, 1914 warnings in 208.94s (0:03:28)`
- `python -m pytest tests/test_ingest_corporate_actions.py tests/test_run_data_refresh.py -q` (the brief's passing check) → `205 passed in 12.36s`
- No network run (the brief forbids it outside the main checkout). Nothing under data\ was touched: all tests use tmp_path and monkeypatched OUTPUT_DIR and MANIFEST_PATH.
- Reviewed the diff (2 files, allowed paths only). The full-history mode is unchanged. The same pool and global limiter are used per round. A failed attempt never writes (fetch failure → return before the write; write failure → `write_parquet_atomic`), so retries cannot duplicate rows. `--symbols` is deduplicated (`dict.fromkeys`, :366) before the first pass, so a retry never refreshes one file twice in parallel.

## Tests added (tests/test_R20-12_tester.py, 5 + 1 xfail) and the mutant each killed
Mutants were applied to a scratch copy (git archive of HEAD), run, and restored. The restored copy gives 5 passed, 1 xfailed.
- test_write_failure_then_retry_success_gains_the_row_once: the first write raises OSError (a lock), the retry writes. Exit 0, the row is added once, one wait, manifest ["ok"], no temp file left. Killed m1 (write failures excluded from the retry).
- test_failed_record_carries_the_last_attempts_error: a symbol failing 3 times gets one `failed` record whose error is attempt 3's. Killed m2 (manifest keeps the first-pass error).
- test_retry_rounds_zero_fails_at_once_without_waiting: RETRY_ROUNDS=0 → one fetch, no wait, `failed` record written, exit 1, file byte-identical. Killed m3 (first pass never treated as the last round → no failed record).
- test_wait_uses_the_module_constant_at_call_time: RETRY_WAIT_SECONDS=7 → waits [7, 7]. Killed m4 (wait hard-coded to 60).
- test_interrupt_during_the_wait_then_resume: KeyboardInterrupt in the wait → manifest {BBB: ok} already on disk, AAA untouched; the rerun gains AAA's row and BBB stays at 2 rows. Killed m5 (no manifest flush at the end of a pass).
- test_file_removed_before_retry_is_not_counted_recovered: xfail(strict) for finding 1 (fails on 92526cb as expected).

## Flakiness
`pytest tests/test_R20-12_tester.py tests/test_ingest_corporate_actions.py -q` run 3 times: `70 passed, 1 xfailed` each time (12.48s, 10.50s, 10.62s).
The pre-commit hook on 16ef1d5 ran the invariant suite: 825 passed.

## For LEAD
Merge tester/R20-12 (16ef1d5) with the task. If finding 1 is fixed, remove the xfail marker in the same commit.
