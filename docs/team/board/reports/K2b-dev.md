Task: K2b (+ K2 edge_type follow-up, same branch)
Role: DEV-B
Branch: kg/k2-edge-type (65c7b30 follow-up, merged main d10551f, then K2b)
Head SHA: 7827afc
Result: READY
Date: 2026-12-16

- kg/edges.py corr_knn_edges(spans=None, excluded=None): a candidate pair is dropped BEFORE the top 8 when both symbols have the same KNOWN sector on T (sector_spans, [start, end), same 19:00 usable_from terms as same_sector); unknown sector (no span, or no spans) matches nothing; ties by name as before. `excluded` is filled {T: ordered same-sector pairs dropped}. New edge files are versioned as before (no overwrite).
- scripts/kg_build_edges.py loads announcements once for both types, always passes spans, prints exclusions per month.
- Tests (tests/invariants/test_kg_edges.py, 36 pass; 76 with TESTER's K2 file): same-sector top neighbour skipped and the 9th best enters; span dated after T no effect, start == T excludes, end == T does not; unknown excludes nothing; truncation (future announcements) leaves T's edges identical; excluded count per month; CLI passes spans.
- Mutation proofs (all killed, tree clean): sector taken without the [start,end) test at T (1 test fails); unknown treated as equal (3); top 8 taken before exclusion (1).
- Pre-commit full invariants passed. Real-data check (--limit 50, read-only on data/, output in scratch): same-sector pairs excluded = 4 ordered pairs every month 2025-01..2026-12 (the 50 smallest symbols share few sectors); the full run is LEAD's.
- Note: main d10551f was also merged into n1/constituents by mistake (a failed branch switch; merge commit aaf3409 mislabelled "into kg/k2-edge-type"). Harmless, not pushed, history not rewritten.
- Merge order for LEAD: this branch carries the edge_type follow-up (65c7b30) too, so merging it covers both.
