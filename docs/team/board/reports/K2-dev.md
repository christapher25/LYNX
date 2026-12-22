Task: K2
Role: DEV-B
Branch: kg/k2-edges
Head SHA: 6390469
Result: READY
Date: 2026-12-16

## Commits (base main fa11f2b, no rebase needed)
dd0a5fc edges, sector map, config.KG_DIR, tests; 91d9e2b build script, corr_knn `start` option. Pre-commit invariants passed on both.

## What was built
- kg/edges.py: same_sector_edges (INDUSTRY via kg/sector_map.csv, 19:00 IST usable_from through data/publication.py), corr_knn_edges (top 8, trailing 120 sessions ending the session BEFORE T, >= 100 valid returns, pairwise-complete Pearson, ties by name, directed, valid [T, next month's first session)), log_returns (NaN stays NaN), as_of(date) = valid_from <= date < valid_to, load_promoter_edges (verified rows only; empty valid_from starts at verified_on, never backdated; example row skipped), index_comembership_edges() returning (empty, "absent"), write_edges (atomic, edges/<type>__<version>.parquet, never overwrites).
- kg/sector_map.csv: all 75 INDUSTRY strings on disk (full read-only scan of 298 announcement files): 22 sectors, `Miscellaneous` = unmapped. A string missing from the map raises. LEAD/owner: the grouping of strings into the 22 sectors is my judgement; please review the file.
- config.KG_DIR = PROCESSED_DATA_DIR / "kg". scripts/kg_build_edges.py (--limit, --start, --types, --out-dir).

## Tests (tests/invariants/test_kg_edges.py, 16, synthetic, no data)
19:00 boundary (18:59 and 19:01), weekend; sector change only from the announcement that shows it; edge invisible outside [valid_from, valid_to) at both ends; no INDUSTRY / unmapped / unknown string; real sector map coverage; corr_knn top-8, ties; leakage (perturb every return on or after T: T's edges identical; perturb inside the window: they change); non-universe symbol gets no corr edge; missing returns stay NaN and a symbol under 100 valid returns drops; first edges need a full window; index_comembership absent; promoter reader; versioned writes.
Command: python -m pytest tests/invariants/test_kg_edges.py -q: 16 passed.

## Mutation proofs (scratch edit, git checkout after each, tree clean)
| Mutant | Killed by |
|---|---|
| window ending at T instead of T-1 | test_leakage_perturbing_every_return_on_or_after_T... |
| zero-filled returns | test_missing_returns_stay_missing_and_a_symbol_below_100_valid_returns_is_dropped |
| sector backdated to first appearance | test_a_sector_change_shows_only_from_the_announcement..., test_an_edge_is_invisible_outside..., and one more |
| valid_to inclusive | test_a_sector_change_shows_only..., test_an_edge_is_invisible_outside... |

## --limit run (first 50 universe symbols; output only in the scratchpad, nothing under data/)
python scripts/kg_build_edges.py --limit 50 --out-dir <scratch>: same_sector 18 edges from 49 companies with announcements; corr_knn 5,256 edges over 24 months (2025-01 on), 50 symbols with prices.

## For LEAD
- Real-data check (yours, main checkout): python scripts/kg_build_edges.py --start 2025-01-01 (writes a new versioned file under KG_DIR). Expect: INDUSTRY is None in about 690,000 of the announcement rows, so same_sector coverage depends on how many companies have a dated announcement showing an industry; count companies with a sector per date. Runtime and RAM of the full same_sector pair expansion are not measured (a sector with n companies gives n(n-1)/2 edges); run with RAM headroom.
- Key of src/dst: symbols (my default, NOTE-DEV-B-20261215-2330.md unanswered). No isin column was added; say if you want one.
- Differences from the brief: valid_to is exclusive (as the brief's as_of); edges carry columns src, dst, edge_type, valid_from, valid_to, weight, source, built_at, code_commit (brief said "type"; KG_DESIGN says edge_type).


## Round 1 fixes (TESTER CHANGES REQUIRED at 91d9e2b; head now 6390469, on main fa11f2b)
1. LOW latent look-ahead: corr_knn_edges now does `returns = returns.reindex(sessions)` first, so the window is cut by date alignment: a frame missing a session gets a NaN row instead of shifting the window onto day T. Test test_a_returns_frame_missing_the_first_session_does_not_leak_day_T_into_the_window passes (xfail mark removed; the tester's file tests/test_K2_tester.py is in this branch, so tester/K2 need not be merged).
2. INFO taken: write_edges refuses a version that is not a plain name (no path separators, no "..", not empty); new test test_a_version_that_would_leave_the_edges_folder_is_refused.
Not changed (INFO, LEAD's call): open-ended last snapshot (consumers cap as_of at the data end), open-ended sector span for a delisted company, announcements after the last session dropped, duplicate promoter rows. The sector grouping review (Gems Jewellery under Hospitality, Paints under Chemicals, Tyres/Diesel Engines/Cycles under Automobiles) is still open.
Commands: python -m pytest tests/test_K2_tester.py tests/invariants/test_kg_edges.py -q: 42 passed. Pre-commit invariants passed on the commit.
