APPROVED
Task: K1 (KG entities and same_promoter_group loader), round 1 re-verify
Role: VERIFIER
Branch: kg/k1-tables
Head SHA: 72330e3 (supersedes my CHANGES REQUIRED at f70ec33)
Result: APPROVED
Date: 2026-12-16

No findings left from round 0 (1-5 fixed; 6 answered by LEAD: an explicit valid_from from a dated document counts from that date, only an empty one waits for verified_on; the code does exactly that, kg/promoter.py start = f if f is not None else v_on).

## Round-0 findings, status
1. BLOCKING date parsing: FIXED (kg/promoter.py:_date). I ran it: "03/04/2026", "3-4-2026", "03.04.2026", "2026-4-3", "2026-04-03T10:00", "20260403", "2026-02-30" -> bad (row skipped with reason); "2026-04-03" and " 2026-04-03 " -> 2026-04-03; "" -> None. Timezone cells no longer crash the load.
2. Same-ISIN pair: FIXED (promoter.py pair loop skips equal ISIN).
3. Duplicate windows: FIXED (entities.py:52 dict.fromkeys).
4. Half-written version: FIXED (scripts/kg_build_tables.py checks both targets before writing either).
5. Empty filled_by: FIXED (row skipped, "filled_by is empty").
Also: bad --as-of or --names exits 2 with no traceback and writes nothing.

## Remaining notes (MINOR, not blocking)
- kg/edges.py:load_promoter_edges (K2's reader) still parses dates leniently and does not check the verifier; it duplicates K1's loader. Retire it or make it call kg.promoter.load_promoter_groups before the R-GAT reads promoter edges (also K2-verify.md finding 4).
- Promoter edges carry src_isin/dst_isin, same_sector and corr_knn do not (K2-verify.md finding 1).

## Checks that passed
- a-c: scope unchanged from f70ec33 review (K1.md items 1-4, KG_DESIGN 2, 3, 6); only fixes in round 1; no pre-registered value touched.
- d: truncation and PIT behaviour unchanged (as_of_day replay; unverified rows change nothing; O-2 unknown start = verified_on, never backdated; a stated start is used as stated per LEAD).
- e: loguru only, --out-dir required, versioned atomic writes that never overwrite.
- f: 6 new tests read; lenient-date mutant, same-ISIN, duplicates, half-written, empty filled_by mutants reported killed.
- Ran: pytest tests/test_kg_tables.py tests/invariants/test_kg_tables_invariants.py at 72330e3 -> 46 passed.
