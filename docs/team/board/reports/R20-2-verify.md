APPROVED
Task: R20-2
Role: VERIFIER
Branch: row20/guard-and-schema
Head SHA: 8cbe2db
Result: APPROVED
Date: 2026-11-11

Re-issue for 8cbe2db = 7b0b56c + merge of main (a10686b). git diff 7b0b56c 8cbe2db on scripts/history_guard.py, data/ingest_corporate_actions.py, tests/test_history_guard.py and tests/test_ingest_corporate_actions.py is empty; the merge brought only R20-3 and R20-5 files (already APPROVED at their own SHAs). Tests re-run on 8cbe2db (history guard, ingester, R20-3 correction script): 143 passed in 20 s. The review below, written for 7b0b56c, applies unchanged. The dev's note that the R20-3 script goes through the rate limiter holds by reading (it calls ing.ingest_symbol and ing.get_session, both of which call _rate_limit()).

Task: R20-2
Role: VERIFIER
Branch: row20/guard-and-schema
Head SHA: 7b0b56c
Result: APPROVED
Date: 2026-11-11

No BLOCKING findings. Full diff read (git diff main...7b0b56c: scripts/history_guard.py, data/ingest_corporate_actions.py, tests/test_history_guard.py, tests/test_ingest_corporate_actions.py = the four allowed paths). Tests re-run in LYNX_V1-verify: 120 passed in 20 s (no network). I did not re-run the guard on the real snapshot (the dev's dry check: 0 failures, 8 ALLOWED, at dbe06a2; guard code unchanged since per the dev) nor the invariants.

## Findings
1. MINOR (brief (c)2/4): `verify` calls `_compare_units(..., snap["units"].get(sym), remainder, ...)` for an expected symbol. If the snapshot has no unit for that symbol AND removing the expected rows leaves no history rows, both are None and `_compare_units_inner` evaluates `new['rows']` on None (scripts/history_guard.py, first lines of `_compare_units_inner`, branch `old is None`): a TypeError traceback instead of a clean FAIL line. It fails loudly (non-zero exit), never silently passes, and cannot occur for the 113 real symbols (each has older history). Fix: in verify, if both are None record a FAIL "expected symbol has no history rows" (or let the old-None message use `0 if new is None`).
2. MINOR (security LOW 1, brief (c)1): the guard trusts the expected-changes file it is given. The only binding is history_cutoff == snapshot cutoff and exact one-row matches. Fix (optional, LEAD side): always pass docs/agent-team/corrections/2026-11-10_precutoff_corporate_actions.json and log its sha256 in the job line.
3. MINOR (brief (b)): the stored-schema write goes through `pa.Table.from_pandas(merged, schema=...)`, so the pandas metadata block is regenerated from the merged frame rather than copied from the stored file (R20-3 copies the stored block). Types are pinned by the explicit schema and read back correctly (T9/T10/T11 assert Arrow types); only the metadata text can differ. No action unless the guard's digests show a difference.
4. MINOR (brief (d), sec LOW 2): optional tenacity backoff on 429/5xx not done; disclosed.

## Checks that passed
- (a) Tolerance only for name == "corporate_actions"; `all_null` is stored in units computed now (not in any digest, `_digest_series` untouched, old snapshots without it still verify: T8/old-format test). A changed column is excused only if (i) the snapshot digest equals an all-null column of the snapshot's row count in one of the five listed representations and (ii) the column is in the new unit's all_null; row count, keys, column set and any column with a non-null value stay strict (T3 both cases, T4). `adjusted`/features get no tolerance (T2). Report text "empty column changed stored type" and column names present.
- (c) `load_expected` rejects non-object, non-string cutoff, non-list actions, missing keys, bool/non-number factors, bad dates; CLI turns it into FAIL + exit 1 with nothing verified; cutoff mismatch -> FAIL; `--only` excluding corporate_actions -> FAIL. Each expected entry must match exactly one history row (0 = "not present", >1 = "ambiguous"); remaining rows compared with normal rules plus (a), so an unapproved extra row or altered row fails (T6, T7). Adjusted: approved_adj gets only symbols with a NON-null factor, only ADJ_* columns (`all(c in adj_cols)`), reported "owner-approved correction"; dividend-only symbols get none (T5, M4). Expected symbol with no unit now -> FAIL. Three ALLOWED counts printed.
- (b) Stored field types are kept field by field; a stored null field takes the added values' type only when an added row has a value; column set/order mismatch or an uncastable value (safe=True) fails the symbol with the file untouched; write still via write_parquet_atomic (tmp + replace); merge-only behaviour and existing tests unchanged (T9-T12).
- (d) RateLimiter: one process-wide lock plus last-start time, injectable clock/sleep, wait of exactly the remainder (T13, T14), applied in `fetch_symbol_year` and `get_session`; the per-worker sleeps are removed, not kept in addition; time estimates are requests x REQUEST_DELAY (no division by workers); MAX_WORKERS stays 4.
- Pre-registered values: none touched. Conventions: Loguru, paths via config, no deletion, no new dependency, no network in tests.
- Mutation proofs M1-M6 as listed by the author each map to a named test I read; each test asserts the guarded outcome.
