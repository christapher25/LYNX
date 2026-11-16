CLEAR
Task: R20-2
Role: SECURITY
Branch: row20/guard-and-schema
Head SHA: 8cbe2db
Result: CLEAR
Date: 2026-11-11

Supersedes the review of 7b0b56c. 8cbe2db is a merge of main (a10686b) only. git diff main...8cbe2db still touches the same 4 files with the same line counts, and there is no change to data/, scripts/history_guard.py or their tests since 7b0b56c. The merged-in main content is byte-identical to what I already cleared: scripts/apply_corp_action_correction.py equals the R20-3 41cb950 version, and scripts/run_data_refresh.py equals the R20-5 162bccd version. The 7b0b56c review applies in full.

Findings (unchanged)
1. LOW scripts/history_guard.py (--expected-changes) - the guard trusts whatever expected-changes file it is given. Optional: always pass the owner-approved JSON, or log its sha256.
2. LOW data/ingest_corporate_actions.py (fetch_symbol_year) - no backoff on a 429; fails safely.
