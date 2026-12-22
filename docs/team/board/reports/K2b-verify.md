APPROVED
Task: K2b (corr_knn excludes same-known-sector pairs; includes the K2-edge-type follow-up)
Role: VERIFIER
Branch: kg/k2-edge-type (65c7b30 + merge of main d10551f + K2b)
Head SHA: 7827afc
Result: APPROVED
Date: 2026-12-16

No BLOCKING findings. This head also contains 65c7b30, already approved in K2-verify.md.

## Findings
1. MINOR (history, DEV note): the branch holds merge 8912126 of main d10551f; DEV says main d10551f was also merged into n1/constituents by mistake (merge aaf3409). Harmless and local; LEAD should not merge n1/constituents together with this branch by accident.
2. MINOR (kg/edges.py:_sector_on, spans derived from usable_from): a span that starts exactly on T is treated as known on T. That is correct (an announcement published before the 19:00 cutoff of the previous session is usable from T) and tested (start == T excludes, end == T does not); noted so nobody reads it as look-ahead.
3. MINOR (carried from K2-verify): same_sector and corr_knn edge files still carry no ISIN column, and the sector map grouping is still unreviewed. The exclusion now depends on that grouping, so the review matters more: a wrong grouping silently changes which corr_knn neighbours exist.
4. INFO: the CLI now reads the announcements for both edge types (needed for the spans); on the full run the memory cost is the same as the same_sector run (DEV: --limit 50 only).

## Checks that passed
- a. Behaviour maps to tasks\K2b.md and PRISM_PREREG A1.2 ("top 8 by 120-session return correlation, excluding same-sector pairs"): exclusion before the top 8 (kg/edges.py: keep list built from idx before sorted(...)[:k]), ties by name unchanged, unknown sector (no span, or unmapped) matches nothing (`sec.get(src)` None skips the filter, and a neighbour with no sector never equals a known one), `excluded` fills {T: ordered pairs dropped}, the CLI prints the per-month count, edge files stay versioned.
- b. Everything asked is present; nothing invented beyond the optional `spans` and `excluded` parameters (default None keeps K2 behaviour unchanged).
- c. Frozen values unchanged: k 8, window 120, min 100, T-1 window end.
- d. Leakage: the sector at T comes only from spans with start <= T < end built on the 19:00 usable_from, so a change dated after T cannot affect T's edges; truncation test (future announcements appended) leaves T's edges identical; the correlation window is unchanged (ends T-1).
- e. Allowed paths only (kg/edges.py, scripts/kg_build_edges.py, tests); no config or data writes; no print beyond the existing CLI output.
- f. Tests read: same-sector top neighbour skipped and the 9th best enters; span after T no effect; start == T excludes; unknown excludes nothing; excluded count; CLI passes spans. Mutants (no [start,end) test at T, unknown equals unknown, top 8 before exclusion) reported killed.
- Ran: pytest tests/invariants/test_kg_edges.py tests/test_K2_tester.py at 7827afc -> 82 passed.
