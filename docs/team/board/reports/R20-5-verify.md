APPROVED
Task: R20-5
Role: VERIFIER
Branch: row20/refresh-wrapper-followups
Head SHA: 162bccd
Result: APPROVED
Date: 2026-11-10

Supersedes my review of c91b956 (CHANGES REQUIRED, 1 BLOCKING). Full review of the Round 1 fix at 162bccd = 1a48f10 (fix) + merge of main (cafdf68). git diff main...162bccd touches only scripts/run_data_refresh.py and tests/test_run_data_refresh.py. git diff c91b956 162bccd on those two files is exactly the Round 1 change (the other files in that range come from the main merge). Tests re-run in LYNX_V1-verify: 93 passed in 0.9 s (no network).

## Findings
None BLOCKING, none new.

## Previous findings
1. BLOCKING (range key hid an earlier failure): FIXED. `_last_date` replaced by `_first_date`; `pending` is now `_first_date(k) >= today` (scripts/run_data_refresh.py, `_run`). A range key that starts before today stays a failure. Tests: test_round1_failed_range_key_starting_before_today_still_fails (3 parametrized cases, assert exit != 0), test_round1_failed_range_key_starting_today_is_pending (2 cases, assert exit 0 and exactly one "not yet published" log naming the key), test_round1_failed_range_key_starting_after_today_is_not_checked. The pending tests fail if the logic is reversed; the before-today tests fail if the last date is used again (author's mutation proof, 3 failed / 90 passed, consistent with the test bodies).
2. MINOR (range keys never excused): kept by LEAD decision.
3. MINOR (equity manifest read per key): FIXED. Read once per step (`equity_last` passed in, only read when something failed); test_round1_equity_manifest_is_read_once_per_step counts reads of bhavcopy.jsonl == 1 with two excused keys.
4. MINOR (no mutation proofs): now provided and consistent with the tests.

## Round 1 items checked
- Invalid calendar date in a failed key ("2026-13-45", range with 2026-02-30): `failed_records` catches ValueError, logs a WARNING and counts the key as FAILED; `_first_date` returns None for such keys so they are never pending; tests assert exit != 0 and the key in the warning. No traceback path remains (`is_expected_stale_reserve` only reaches fromisoformat after the strict \d{4}-\d{2}-\d{2} regex match and B == key, with its own ValueError guard).
- Security LOW (key vs path): the .parquet path is built only after the regex-matched key equals the date in the error text and parses as a date, so a key cannot carry path characters into the path.
- Brief items 1-5 still hold: last record per key decides; excuse requires stale text with B == key and A < B, no equity file, equity last record `holiday`, never for the bhavcopy step; today or later (single-date or range starting today+) is pending and logged; no data/ingest_*.py file in the diff; undecodable manifest lines skipped with a WARNING.

## Checks that passed
Conventions: Loguru only, paths via config, no deletion, no network in tests, no new dependency. No pre-registered values touched. No hand calculation requested. Full invariants not re-run (LEAD pre-commit; TESTER). The tester's own tests (tester/R20-5 847e3a3) were not run by me; the dev reports 8 passed.
