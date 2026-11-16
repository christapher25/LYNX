CLEAR
Task: R20-3
Role: SECURITY
Branch: R20-3 branch
Head SHA: 41cb950
Result: CLEAR
Date: 2026-11-10

Reviewed git diff main...41cb950 in full: scripts/apply_corp_action_correction.py, the approved-list JSON (about 115 owner-approved rows: symbols, dates, types and factors only), the tests, and the delta 317fe61..41cb950 (it keeps the stored parquet schema metadata when writing). No secrets, no new dependencies, no shell/eval/pickle/yaml, no personal data in logs. The script validates the approved list strictly and exits 2 with no network call if it is malformed. It writes only to symbols that already have a file, only rows taken from the ingester's own fetch (never built from the list), only when exactly one fetched row matches, and all-or-nothing per symbol. Writes are atomic. It requests one symbol at a time with the ingester's 0.6 s delay, so it meets the >= 0.4 s rule. --dry-run writes nothing. Note for LEAD: a real run rewrites files under the shared data\raw\corporate_actions, so it is a LEAD-only job in the main checkout (COMMON.md).

Findings
1. LOW scripts/apply_corp_action_correction.py:57,114 - the symbol from the JSON goes into a file path without a character check. The path must already exist and the list is in-repo and owner-approved, so the risk is minimal. Fix (optional): require ^[A-Z0-9&-]+$ in load_approved.
2. LOW scripts/apply_corp_action_correction.py (_process_symbol) - a 429 or other non-200 from NSE just fails the symbol, with no backoff (same as R20-1 finding 2). Safe, because the file stays untouched and a rerun picks it up.
