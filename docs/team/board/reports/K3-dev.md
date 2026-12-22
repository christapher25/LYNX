Task: K3 (KG event features)
Role: DEV-A
Branch: kg/k3-features (from main 2f2124b; main is an ancestor, no rebase needed; independent of K1: it reads edge frames through kg.edges only)
Head SHA: 67b17ac
Result: READY
Date: 2026-12-16

## Commands and results
- `python -m pytest tests/test_kg_features.py tests/invariants/test_kg_features_invariants.py -q` -> 37 passed. Pre-commit invariants: 940 passed, 1 skipped.

## Built (`kg/features.py`, pure functions; no real events table is created, nothing under data/)
- `compute_features(events, sessions, coverage, symbols, edges, model_version=, start=, end=)` -> one row per (symbol, session): `kg_covered`, `has_event_history` (nullable boolean), `days_since_event`, `days_since_material`, `ev_signed_mag_hl{5,20,60}`, `ev_count_<18 types>_hl{5,20,60}`, `group_spill_hl*`, `supply_spill_hl*`. Decay by the backward recursion D[t] = D[t-1] * 0.5**(1/H) + x[t], so a feature at t is bit-identical whether inputs stop at t or run on.
- `usable_from` is taken as given (from data/publication.py) and must be a session; one earlier than or after the calendar is refused or ignored (listed in tests).
- `write_features` -> features/<model_version>/<symbol>.parquet, atomic, never overwrites; used only on tmp dirs in tests.

## Tests and mutants
Closed-form decay at all three half-lives; half-life weight 0.5; signed magnitude; days since; 6.7 coverage (no coverage NaN, coverage and no events 0, whole-window rule, covered_to exclusive); 6.1 boundary at 18:59 / 19:00 / 19:01 IST, Friday evening, Saturday, holiday (through data.publication.usable_from); 6.3 bit-identical truncation and appended future rows; 6.9 versions byte-identical (to_parquet bytes); confidence ignored; spill excludes self, mean over neighbours, uncovered neighbours dropped, validity at both ends equal to kg.edges.as_of; unverified promoter row changes nothing and an unknown start is not used before verified_on (through K2's load_promoter_edges); supply NaN everywhere.
Mutants killed: decay shifted one session (18 tests); zero-fill without coverage 4; self in spillover 3; edge valid_to inclusive 1; whole-window coverage ignored 1; confidence used (door dropped and used) killed (see run). Each of the two confidence edits alone is equivalent (the other guards it).

## Interpretations / differences for LEAD
1. Coverage frame: columns symbol, covered_from, optional covered_to (exclusive). "Covered for the whole window" = 5 x H sessions (weight 3%), clamped at the calendar's first session. A symbol absent from the frame is never covered, so every feature of it is NaN. The brief does not define the window; change the constant WINDOW_MULT if you want another.
2. When kg_covered is false on a day, EVERY feature (days since, spill, counts) is NaN that day, not only the counts.
3. Events are keyed by `symbol`. The §2 events table has `entity_id`; the caller maps it to the symbol through K1's entities (entity_at / symbol_at) before calling.
4. Spill is the mean over neighbours that have a value that day; a neighbour with no coverage is dropped, no neighbour with a value gives NaN.
5. The invariants file is `tests/invariants/test_kg_features_invariants.py` (same basename clash as K1).
6. Memory: the function holds (sessions x symbols x 18) floats per half-life; run it in batches of about 100 symbols for the real backfill.
7. Long job for LEAD: none.
