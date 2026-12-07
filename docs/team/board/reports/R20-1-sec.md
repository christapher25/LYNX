CLEAR
Task: R20-1
Role: SECURITY
Branch: row20/corp-actions-refresh
Head SHA: e781c8f
Result: CLEAR
Date: 2026-11-10

Supersedes the earlier review of 241d9c7. Reviewed 241d9c7 in full, then 241d9c7..66026f8 (reworded-duplicate guard inside one fetch; FETCH FAILED now goes through the logger) and 66026f8..e781c8f (a merge of main that only brings in the R20-4 files, already CLEAR at f6deaac). git diff main...e781c8f still touches only the 4 R20-1 files. No secrets, no new dependencies, no injection, no personal data in logs, no API surface. Files are written atomically and left untouched on any failure.

Findings
1. MEDIUM (pre-existing, carried over from the earlier report) data/ingest_corporate_actions.py:50,80 - the 0.6 s delay is per worker with MAX_WORKERS = 4, so the aggregate NSE rate is about 1 request per 0.15 s, below the 0.4 s rule. Fix: a shared rate limiter, or one worker, before the next refresh run.
2. LOW data/ingest_corporate_actions.py:143-146 - a 429 or other non-200 gets no backoff. Fix: exponential backoff before failing.
