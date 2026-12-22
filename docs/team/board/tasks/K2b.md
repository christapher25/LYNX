# K2b: corr_knn excludes same-sector pairs (PRISM_PREREG §8 A1.2, frozen), plus the edge_type follow-up

Status: QUEUED, next for DEV-B after the current K2 follow-up commit (branch `kg/k2-edge-type`, 65c7b30). Continue on that branch; merge main into it if main has moved.

Why: A1.2's table (APPROVED 2026-12-15) defines corr_knn as "top 8 by 120-session return correlation, **excluding same-sector pairs**". The K2 brief (LEAD's error) left this out, and the merged code (2f2124b) does not exclude them. No run has read corr_knn edges yet.

## Scope
- On each monthly date T, a candidate pair (i, j) is excluded from i's top 8 when i and j have the SAME KNOWN sector on T, using `sector_spans` valid at T: the same 19:00 rule and the same [start, end) spans as same_sector.
  - If either sector is unknown (no announcement yet, or unmapped), the pair is NOT excluded: unknown never matches anything.
- The top 8 is taken AFTER the exclusion, so a symbol still gets 8 neighbours when 8 eligible ones exist; ties are broken by symbol name as before.
- The edge-file version changes: a new versioned file, never an overwrite.
- The CLI reports how many pairs were excluded per month.

## Tests first
1. A same-sector neighbour with the highest correlation is skipped and the 9th-best non-same-sector neighbour enters.
2. A sector change dated after T does not affect T's exclusion; one dated at or before T does.
3. Unknown sector excludes nothing.
4. Truncation (future announcements appended) leaves T's edges identical.

Mutation proofs:
- the exclusion uses today's sector (look-ahead);
- unknown treated as equal;
- the top 8 taken before the exclusion.

## Allowed paths
`kg/edges.py`, `scripts/kg_build_edges.py`, `tests/test_kg_*.py`, `tests/invariants/test_kg_edges.py`.
