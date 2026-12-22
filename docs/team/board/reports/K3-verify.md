APPROVED
Task: K3 (KG event features, synthetic events only)
Role: VERIFIER
Branch: kg/k3-features (from main 2f2124b)
Head SHA: 67b17ac
Result: APPROVED
Date: 2026-12-16

No BLOCKING findings.

## Findings
1. MINOR (kg/features.py:_impulses, `uf not in pos` raises): an event whose usable_from is a session BEFORE the calendar's first session is not in `pos`, so it raises ValueError (events after the last session are silently skipped, before the first are an error). The caller must pass a calendar that starts at or before the earliest event; document it, or skip-with-count events before the calendar. No leakage; a crash risk at the real backfill.
2. MINOR (DEV interpretation 2, features.py compute_features): when kg_covered is false on a day, EVERY feature is NaN, including days_since_event. KG_DESIGN section 4 makes only the decayed counts depend on coverage. A symbol uncovered today but with a known past event loses days_since. Conservative (never leaks, never zero-fills); LEAD should confirm it is wanted before the model reads these columns.
3. MINOR (DEV interpretation 1): "covered for the whole window" = 5 x H sessions (WINDOW_MULT, weight 3%) is DEV's constant; the brief and KG_DESIGN do not set it. It is a feature definition constant (O-5 area): LEAD should record it in KG_DESIGN before the first real feature build, since changing it later changes features.
4. MINOR (features.py:_spill): K3 reads promoter/supply edge frames in K2's shape (src, dst, edge_type). K1's promoter loader returns the same columns plus src_isin/dst_isin, so it passes through; events are keyed by symbol (entity_id must be mapped by the caller through K1's entity_at, DEV interpretation 3) — a mapping step nobody has built yet.
5. INFO: memory is sessions x symbols x 18 per half-life (DEV: batches of about 100 symbols).

## Checks that passed
- a. Everything maps to K3.md and KG_DESIGN sections 2, 4, 6 (1, 3, 7, 9); nothing invented beyond DEV's disclosed interpretations 1-6.
- b. Present: ev_count per 18 types x H in {5, 20, 60}; ev_signed_mag (minor 1, material 2, transformative 3); days_since_event / days_since_material with NaN and has_event_history; group_spill excluding self, valid edges only ([valid_from, valid_to), same rule as kg.edges.as_of), NaN without a neighbour value; supply_spill NaN everywhere; kg_covered; confidence dropped at the door (O-1); per-symbol atomic writer that never overwrites (tests only on tmp dirs); a model_version with several versions in one frame is refused unless named.
- c. No pre-registered value touched (half-lives and weights as KG_DESIGN).
- d. Leakage: events enter at the position of usable_from (taken from data/publication.py as given, not recomputed) and only backward recursion D[t] = D[t-1]*0.5**(1/H) + x[t] is used, so a feature at t is identical with future rows appended (tested bit-identical); no zero-fill: NaN unless covered for the whole window; no future data.
- e. Pure functions; no config paths, no network, no real events table, nothing under data/; no print.
- f. Tests read (closed-form decay, boundary 18:59/19:01, weekend, holiday, truncation, versions byte-identical, coverage rules, spill excludes self); mutants (decay shifted, zero-fill without coverage, self in spillover, valid_to inclusive, whole-window ignored, confidence used) reported killed.
- g. Hand calculation, one material (+1, weight 2) event on session 100, covered all along: H=5 signed at age 0 = 2.0, age 5 = 2*0.5 = 1.0, age 20 = 2*0.5^4 = 0.125; count hl20 at age 5 = 0.5^(5/20) = 0.8409, at age 20 = 0.5; day before the event: days_since NaN, has_event_history False, count 0. Code returned 2.0, 0.9999999999999999, 0.12499999999999996, 0.8408964152537148, 0.5000000000000004 and the NaN/False/0 row.
- Ran: pytest tests/test_kg_features.py tests/invariants/test_kg_features_invariants.py -> 37 passed.
