APPROVED

Task: R20-11
Role: TESTER
Branch: row20/refresh-nsdl-step (tested detached at fdc817f); tester tests on tester/R20-11
Head SHA: fdc817f
Tester branch SHA: 315ad39 (one commit on fdc817f: tests/test_R20-11_tester.py only)
Result: APPROVED
Date: 2026-12-07

## Findings (none blocking)
1. Info. scripts/run_data_refresh.py effective_start (follow-up A): a future-dated chunk is dropped entirely, including from the follow-up B hole search. Suppose a stray chunk starts in the past and ends after today (e.g. 2026-11-20..2026-12-31). Then (i) its past days are named as "not covered" in the B warning, although a file holds them, and (ii) the step's range starts after the previous chunk and partially overlaps the stray file, so the ingester refuses the overlap and the chain stops. That failure is loud and correct: the stray file needs a person. The B warning text is just misleading in that case. No change needed. If wanted, follow-up A's warning could say "remove or rename this file; the next run will be refused while it overlaps".
2. Info. data/ingest_nsdl_fpi.py exits 0 even when a month fails; the failure reaches the chain only through the manifest check in the wrapper. That check is covered: the dev's failed-month tests, plus mine for a middle month and for a --days window that reaches back a month. Same pattern as the other ingesters.
3. Info (confirms dev note 3). A failed record for a past month in the window that is neither the start nor the current month keeps failing the step until that month is re-fetched. Pinned by test_failed_middle_month_in_the_window_fails_the_step. It is loud, so it is acceptable.

## Commands and results
- `git switch --detach fdc817f`: no tracked changes. Free RAM 3.34 GB.
- `python -m pytest tests/invariants -q` → `825 passed, 1914 warnings in 82.54s (0:01:22)`
- `python -m pytest tests/test_run_data_refresh.py tests/test_ingest_nsdl_fpi_refetch.py tests/test_ingest_nsdl_fpi.py -q` → `246 passed in 3.88s`
- No real run: it writes under data\raw (brief). Read-only look at the real data: data\raw\nsdl_fpi newest month file 2026-09.parquet with columns DATE, ASSET, ROUTE, GROSS_PURCHASES_CR, GROSS_SALES_CR, NET_CR, NET_USD_MN, FX_INR_PER_USD; DATE max 2026-09-24. `nsdl_newest_day` reads `DATE`, which matches. The ingester writes no file for an empty month, so the newest file always holds rows.
- LEAD's command from the dev report (`python -m scripts.run_data_refresh --only nsdl_fpi --start 2026-09-01`) is correct for the code.

## Tests added (tests/test_R20-11_tester.py, 17) and the mutant each killed
Mutants were applied to a scratch copy (git archive of HEAD) with a 120 s per-run timeout, run, and restored. The restored copy gives 17 passed. My first version of n4 (chunk start exclusive) made `_uncovered` loop forever. That shows the loop depends on the inclusive start; the code under test is correct. I stopped it and replaced it with the terminating n4 below.
- n1 bhavcopy files dated after today counted as sessions → test_future_dated_session_file_does_not_inflate_the_lag
- n2 any parquet treated as a month file → test_stray_month_like_files_do_not_become_the_newest_month
- n3 manifest window from --start instead of its first day of month → test_long_days_window_reaches_back_to_its_start_month
- n4 hole search skips the day after a chunk → test_followup_b_nested_and_overlapping_chunks_cover_their_union, test_followup_b_single_day_hole_and_start_inside_the_newest_chunk
- n5 refetch flag applied to the last month instead of the first → test_flag_with_a_start_before_the_first_daily_month, test_flag_never_deletes_a_month_file
- n6 lag in calendar days instead of sessions → test_lag_counts_sessions_not_calendar_days (+2)
- Also passing, no dedicated mutant: non-date bhavcopy files ignored; NSDL day newer than every session = lag 0; a month file with only missing DATE values → None and the "no NSDL day" warning; an `empty` month record is not a failure; a chunk wholly in the future is ignored; only future chunks → none counted; adjacent chunks leave no hole; an empty archive month keeps the old file.

## Flakiness
`pytest tests/test_R20-11_tester.py tests/test_run_data_refresh.py tests/test_ingest_nsdl_fpi_refetch.py tests/test_ingest_nsdl_fpi.py -q` 3 times: `263 passed` each (9.00s, 5.01s, 5.19s). The pre-commit hook on 315ad39 ran the invariant suite: 825 passed.

## For LEAD
Merge tester/R20-11 (315ad39) with the task.
