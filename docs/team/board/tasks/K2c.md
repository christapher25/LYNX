# K2c: one edge schema for all types, K2's promoter reader replaced by K1's, sector map frozen (after K1 merges)

Status: QUEUED for DEV-B after K1 round 2 merges. Branch: `kg/k2-edge-type` (current head 7827afc, carrying K2b), with main merged in.
Authority: VERIFIER K2-verify.md findings 1-4; KG_DESIGN §2 edges, O-3; LEAD's decision that edges are symbol-keyed with an ISIN column (2026-12-16).

## Scope
1. **One schema.** same_sector and corr_knn edge files get `src_isin` and `dst_isin`, as K1's promoter edges already have. The ISIN is resolved through K1's `entity_at(symbol, valid_from)`.
   - If it does not resolve, the cell is blank (NaN) and the row is counted in the CLI report. It is never guessed.
   - `EDGE_COLUMNS` is shared by all three types.
   - A new edge version; no overwrite.
2. **One promoter reader.** `kg/edges.py:load_promoter_edges` calls K1's `kg/promoter.load_promoter_groups` (ISO dates, verifier != filler), or is removed in its favour, so that two readers can no longer disagree.
3. **Sector map frozen.** Apply LEAD's review to `kg/sector_map.csv`, then add a test that pins its SHA-256 (any later change needs LEAD's sign-off and a new edge version). The moves:
   - Tyres to Auto Components;
   - Diesel Engines to Capital Goods;
   - Gems Jewellery And Watches to FMCG and Consumer;
   - Paints to FMCG and Consumer;
   - Detergents to FMCG and Consumer;
   - Airconditioners to FMCG and Consumer;
   - Solvent Extraction to FMCG and Consumer.
   All other rows stay as they are, and Miscellaneous stays unmapped.
4. **Delisted companies** (VERIFIER finding 3): `as_of` readers cap a company's spans at its last trading session, with a test.

## Tests
- Schema equality across the three types.
- An unresolvable ISIN gives a blank cell plus a count.
- One reader: a non-ISO date in the CSV gives the same refusal through both import paths.
- The pinned sector-map hash.
- The delisted cap.

## Allowed paths
`kg/edges.py`, `kg/sector_map.csv`, `scripts/kg_build_edges.py`, `tests/test_kg_*.py`, `tests/invariants/test_kg_edges.py`.
