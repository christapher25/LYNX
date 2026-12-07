APPROVED
Task: R20-10
Role: VERIFIER
Branch: row20/refresh-announcements-range
Head SHA: 398e3c5
Result: APPROVED
Date: 2026-11-13

No BLOCKING findings. git diff main...398e3c5 = exactly the 2 allowed files (scripts/run_data_refresh.py, tests/test_run_data_refresh.py); data/ingest_announcements.py and the manifest are untouched. Tests re-run in LYNX_V1-verify (the brief's passing check: test_run_data_refresh.py + test_R20-5_tester.py + test_R20-9_tester.py): 165 passed in 4.4 s (fake child, tmp_path chunks and manifests, no network, nothing under data\ written).

## Findings
1. MINOR (brief item 1, gate failing open on a bad file name): a chunk file whose END date is in the future (a mistyped or stray `announcements_2026-11-01_2030-01-01.parquet`) is accepted by `chunk_files` as a valid chunk. Then E is that future date, the effective start is after yesterday, and the step is logged "already current" and no child runs, every day, silently suppressing announcements; the currency line would also report the future date as newest on disk. Names with impossible or reversed dates are ignored with a WARNING and tested (T4), but a plausible future end date is not. The files are written only by the ingester, so this needs a manual mistake. Fix: in `chunk_files` (or `effective_start`) ignore with a WARNING any chunk whose end is on or after today, plus a test.
2. MINOR (brief item 1, design limit): the wrapper only moves the start FORWARD to E + 1. A hole earlier in the chunk history (for example chunks covering 10-01..10-15 and 10-20..11-09, nothing for 10-16..10-19) used to make a --start inside it fail loudly through the ingester's overlap refusal; now the step starts after E and the earlier hole is never looked at. The brief asks for exactly this rule and the real chunk directory is monthly and contiguous, so no action; noted so the hole check is not assumed to exist.
3. INFO (disclosed): `newest_on_disk` no longer crashes on a file name containing an impossible date (month 13); it skips such names. This is an unrequested change inside the allowed file, a strict robustness fix, found by T4.

## Checks that passed
- Item 1: `range_chunks` is a Step attribute, default False, True only for announcements. E = latest chunk END from parseable names; effective start = max(--start / --days start, E + 1); child gets `--start <effective>` only when it moved (otherwise the original arguments are kept); if that is after yesterday the step logs "already current through E", runs no child, still counts as a succeeded step and still goes through the manifest check and the currency line (the manifest check follows the empty command loop). Unparseable, impossible-date or reversed-date names are ignored with a WARNING; no parseable chunk means the step runs with --start unchanged (T1-T4). Other steps (bhavdata) are untouched.
- Item 2: the excuse needs ALL of: range-chunk step; error starts with "partially overlaps existing" (a phrase only mid-text fails); key matches `a_b` with valid, ordered dates; every calendar day from a to b inside at least one chunk file on disk, walking from file to file so adjacent chunks count together and a hole in the middle fails (T5 real case, T6 missing aligned file, T7 single-date key / non-range-chunk step / HTTP 503 on a covered range, T8 gap and adjacent chunks; M2-M4). One valid excuse is enough; the stale re-serve excuse and the "not yet published" rule are evaluated as before and independently.
- Item 3: each excused key is logged with its covering files, and repeated at the end as "excused record: ..." (summary).
- Item 4: nothing is written, moved or deleted; the manifest and chunk bytes and mtimes are checked unchanged by a test.
- Earlier tests (stale re-serve excuse, range keys starting before today, invalid calendar keys, the R20-9 downstream chain) stay green; M1 (E instead of E + 1) is caught by four tests.
- Conventions: Loguru only, paths via config, no new dependency, no pre-registered value touched. Not re-run: tests/invariants (825 at the author's pre-commit; TESTER).
