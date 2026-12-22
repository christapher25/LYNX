# SEC-NAMES: point-in-time company names from NSE's daily sec_list (owner item AK, APPROVED 2026-12-16 12:40)

Status: QUEUED for DEV-A, next after R26c (before P-ENROL).
Branch: `data/sec-names` from main.

## Why

- K1 entity names and L1's name masking need the name a company had ON each date.
- Announcements' COMPANY_NAME is today's name stamped on history. ZOMATO rows from 2021-2025 read "ETERNAL LIMITED"; owner item AK records this.
- `data/ingest_sec_list.py` reads `Security Name` and discards it (line 88, `_name`). The stored sec_list Parquet has no names, so the files must be fetched again.

## Owner's conditions (verbatim)

"daily sec_list files since 2019 on nsearchives.nseindia.com only, at least 3 s between requests, as a detached resumable job (entry for my commit), never 20:30-23:00. Use it for point-in-time company names (masking and K1), not today's names stamped on history."

## Scope

1. **`data/ingest_sec_names.py`** (new; do NOT change `ingest_sec_list.py`'s outputs, which feed the verified circuits block).
   - Reuse `ingest_sec_list.build_url` and the same parsing rules.
   - Output `data/raw/sec_names/<date>.parquet` with columns: SYMBOL, SERIES, SECURITY_NAME (stripped, otherwise exactly as served, no case folding), TRADE_DATE, LAST_MODIFIED_UTC.
   - Dates: the sessions that `data/raw/sec_list/` already holds (2019-12-30 onward, weekends included). Never probe other dates.
   - Host: exactly `nsearchives.nseindia.com`. A redirect to any other host is refused.
   - Pacing: at least **3.0 s** between requests (a module constant tested by a fake clock), plus tenacity retries with backoff.
   - Resumable: skip a date whose Parquet exists, with a manifest the same as the other ingesters. `--days N`, `--start` and `--end` for small checks.
   - **The window refusal:** the script itself refuses to start, and stops cleanly at the next date boundary, between 20:30 and 23:00 IST. Write a test for it.
   - **The stale re-serve check:** the file has no date inside it, so compare the row set and LAST_MODIFIED_UTC with the existing sec_list Parquet for the same date. The symbol/series set must match exactly, or that date fails loudly. This is how a stale or wrong-day file is caught.
2. **`data/sec_names.py`**, pure compute. It builds `names_pit`, one row per (SYMBOL, SECURITY_NAME, valid_from, valid_to), from consecutive days. A rename closes one span and opens the next. Gaps are kept as gaps, never bridged by guessing.
   - Lookup `name_at(symbol, date)` returns the name valid on that date, or None. Never fall back to today's name.
   - **Before 2019-12-30 there is no source: return None.** State the survivorship caveat in the docstring.
3. **Report** (reports\SEC-NAMES-dev.md):
   - coverage of universe symbols by year from 2020;
   - number of renames found, with 10 examples. ZOMATO -> ETERNAL must appear, with its date.

## Tests first

- Parse the real header (fixture).
- The pacing constant is >= 3.0 and enforced.
- A wrong host or redirect is refused.
- The 20:30-23:00 refusal.
- Resume skips existing dates.
- Spans: rename, gap, and a symbol reappearing.
- `name_at` on a span boundary.
- Before 2019-12-30 returns None.
- Mutation proofs: today's-name fallback, gap bridging, and the pacing removed.

## Limits

- In the worktree, check on **5 dates at most**, writing to a scratch `--out-dir`, never to `data/`.
- The full crawl is LEAD's: LEAD adds the job entry for the owner's commit and runs it detached.
- No new packages. TESTER writes the -test report.
- Wiring into K1 and L1 masking is a follow-up row, briefed by LEAD after this merges.
