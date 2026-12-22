Task: K1 (KG point-in-time tables: entities and the promoter-group loader)
Role: DEV-A
Branch: kg/k1-tables (from main 2f2124b; main is an ancestor, no rebase needed)
Head SHA: 72330e3 (round 1; was f70ec33)
Result: READY
Date: 2026-12-16

## Commands and results
- `python -m pytest tests/test_kg_tables.py tests/invariants/test_kg_tables_invariants.py tests/test_K2_tester.py -q` -> 79 passed, 1 xfailed (K2's pinned one).
- Pre-commit invariants: 941 passed, 1 skipped.

## Built
- `kg/entities.py`: one row per (ISIN, symbol) span from the symbol master's windows; entity_id `NSE:<ISIN>`; valid_to EXCLUSIVE (last session + 1 day), open while the symbol trades at the master's latest session; overlaps (one symbol on two ISINs, or one ISIN on two symbols) raise `EntityOverlapError` with the list; `entity_at` / `symbol_at` return None outside every span (never nearest); `as_of_day` replay for the truncation test; versioned atomic `write_entities` (entities/entities__<version>.parquet, never overwrites).
- `kg/promoter.py`: `load_promoter_groups(path)` -> (edges, report). Edge columns = K2's EDGE_COLUMNS + src_isin, dst_isin, symbol-keyed, src < dst, written by K2's `write_edges` (kg/edges.py untouched). Only rows with verified true, a valid verified_on, and a verified_by who is neither empty, the filler nor AGENT make edges; every skipped row is listed with its reason. Empty valid_from = verified_on (O-2). The committed template gives 0 edges and the job logs "0 edges: no verified rows yet".
- `scripts/kg_build_tables.py` (`--out-dir`, `--version` required; `--limit`, `--as-of`, `--names`); loguru only; exit 3 on overlaps with nothing written.

## Tests (KG_DESIGN 6.2-6.5 and the extras)
Validity at both ends; truncation (inputs cut at t = replay at t, for entities and for promoter rows verified by t); unverified rows change nothing; after-the-fact start never used before verification; rename keeps one entity_id; ISIN change gives two entities; overlaps fail loudly; versioned writes; job tests.
Mutants (all killed): unverified rows included 2 tests; valid_to inclusive 2; backdated O-2 row 3; nearest-span fallback 4; self-verification allowed 2.

## Differences / for LEAD
1. The invariants file is `tests/invariants/test_kg_tables_invariants.py`, not `test_kg_tables.py`: pytest here has no `__init__.py`, so two files named test_kg_tables.py in tests/ and tests/invariants/ cannot be collected together.
2. Names: the symbol master holds no company names, so `name` is None unless `--names` (CSV isin,name) is given. Real names need a source LEAD picks (e.g. the latest announcement COMPANY per ISIN).
3. The master's windows are split at long trading gaps (data/entity_resolution), so a symbol suspended for a long time has two spans and None between them; entity_at is honest there. LEAD's real-data check should count those.
4. The job reads the real bhavcopy master when run without a fake; I did NOT run it on real data (LEAD's check: row count, entities with more than one symbol, overlap failures).
5. Long job for LEAD: none; the real-data entity build reads the whole bhavcopy folder once (RAM >= 3 GB first).


## Round 1 fixes (TESTER CHANGES REQUIRED at f70ec33, K1-test.md) - head 72330e3
1. LOW dates: only strict YYYY-MM-DD is read; 03/04/2026, 04.03.2026, 01-02-2026, a time, a timezone, 20261220 skip the row with a reason.
2. LOW tz-aware cell no longer crashes the load (same fix).
3. LOW two rows with the same ISIN never make an edge.
4. LOW a window listed twice is one entity span.
5. LOW the job checks both target files first; if either exists it raises FileExistsError before writing either (no half-written version).
Also (INFO): an empty `filled_by` row is skipped with a reason; a bad `--as-of` or missing `--names` file exits 2, writes nothing, no traceback.
O-2 question (stated start vs verified_on): UNCHANGED, as built (a stated valid_from is used as stated; only an empty one waits for verified_on). LEAD/owner to confirm; if the literal reading is meant the change is `start = max(valid_from, verified_on)` in kg/promoter.py.
Tests: 46 passed in my two files (6 new); with the TESTER file at f70ec33 all 7 strict-xfail cases XPASS (remove their DEFECT marks). Pre-commit invariants: 941 passed, 1 skipped.
Mutants (new, all killed): lenient dates 6 tests; same-ISIN pair allowed 1; duplicates kept 1; half-written version allowed 1; empty filled_by allowed 1.
