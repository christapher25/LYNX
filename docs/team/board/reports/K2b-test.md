Task: K2b
Role: TESTER
Branch: tester/K2b (from kg/k2-edge-type 7827afc)
Head SHA: 7827afc. Tester branch SHA: c782465 (7827afc + 9 K2b tests appended to tests/test_K2_tester.py), nothing pushed.
Date: 2026-12-16
Result: APPROVED

APPROVED at 7827afc: corr_knn drops same-known-sector pairs BEFORE the top 8 (PRISM_PREREG A1.2), a sector is known only from its span's usable_from, unknown matches nothing, and the surviving edges and weights are unchanged. The branch also carries the edge_type fix (65c7b30, already approved as tester/K2-edge-type b9b7437); merge tester/K2b instead, it contains my K2-edge-type tests too if branched after them (it was cut from 7827afc, so merge both).

## Findings
None.
INFO: the CLI computes sector spans from announcements after --limit filtering, so a limited trial run has fewer known sectors (DEV's 4 pairs per month on 50 symbols); the full run is LEAD's. The CLI prints per-month exclusion counts with print(), as the rest of that script does.

## Verified
- With large k every cross-sector edge survives with identical weight, and no edge joins two companies of one known sector, in both directions.
- Span edges: start == T excludes, end == T does not (exclusive); a company that changes sector excludes only while the spans overlap; spans for unknown companies or empty spans change nothing; same input twice gives identical edges and counts; everyone in one sector gives no edges, counts 14x13 per month; count is 0 without spans; excluded=None is fine; a tz-aware span start does not give silent wrong output.

## Commands and results
- python -m pytest tests/test_K2_tester.py tests/invariants/test_kg_edges.py -q: 91 passed in 5.71s.
- test_K2_tester.py three runs: 55 passed each. Pre-commit invariants passed. Nothing under data\; no real-data run (LEAD's).

## Mutants killed (scratch, restored, tree clean)
Exclusion removed (3 tests); span start strict (1); span end inclusive (1); unknown neighbour excluded too (3); exclusion applied after the top k (3); excluded count wrong (2).

## For LEAD
Merge tester/K2b. Real-data check: full run counts of excluded pairs per month. Next: R23-2b (-test and -sec).
