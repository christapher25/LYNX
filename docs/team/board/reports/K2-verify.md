APPROVED
Task: K2 (same_sector and corr_knn edges), post-merge check; covers K2-edge-type (65c7b30) too
Role: VERIFIER
Branch: kg/k2-edges (merged in main 2f2124b); follow-up kg/k2-edge-type
Head SHA: 6390469 (K2); 65c7b30 (K2-edge-type, contains K2)
Result: APPROVED
Date: 2026-12-16

No BLOCKING findings for either head.

## Findings
1. MINOR (kg/edges.py:23 EDGE_COLUMNS; LEAD's K2 answer "symbol-keyed + isin column"): the merged K2 edge files carry NO isin column (DEV said so: "No isin column was added"), while K1's promoter edges add src_isin and dst_isin. The three edge types therefore have different schemas. Decide one: add src_isin/dst_isin to same_sector and corr_knn (symbol to ISIN through K1's entity_at at the edge's valid_from), or drop the column for promoter edges. Do it before K3/R-GAT reads the files.
2. MINOR (kg/sector_map.csv): the grouping of the 75 industries into 22 sectors is DEV's judgement and still unreviewed (Gems Jewellery under Hospitality, Paints under Chemicals, Tyres/Diesel Engines/Cycles under Automobiles). KG_DESIGN O-3 asks for a fixed list of about 20 sectors committed with the build; LEAD or the owner should review and freeze it before the real build, since it decides same_sector edges. (Only one string is `unmapped`.)
3. MINOR (kg/edges.py:sector_spans, DEV INFO): a delisted company's last sector span is open-ended, and announcements after the last session are dropped. Consumers must cap as_of at the company's last trading date.
4. MINOR (kg/edges.py:load_promoter_edges): duplicates K1's stricter loader (kg/promoter.py: ISO dates, verifier != filler, valid_to/start checks) with weaker rules (no verifier check, pd.Timestamp date parsing). Two readers of the same CSV can disagree. Make K2's reader call K1's, or delete it, once K1 is merged (see K1-verify.md finding 1).
5. INFO: same_sector expansion builds n(n-1)/2 edges per sector in a Python loop; RAM and time on the real full-universe run are unmeasured (DEV flagged). LEAD runs it with headroom.

## Checks that passed
- a. Maps to K2.md and KG_DESIGN sections 2, 3, 6; the extra write_edges name validation is the TESTER's INFO, disclosed.
- b. same_sector from announcement INDUSTRY via the committed map, usable_from through data/publication.py (19:00 IST), no announcement = no edge, unmapped = no edge, a string missing from the map raises; corr_knn top 8, window = 120 sessions ending T-1 (win = returns.iloc[i-window:i]), >= 100 valid returns, pairwise-complete Pearson, ties by name, directed, valid [T, next month's first session); index_comembership returns (empty, "absent"); as_of = valid_from <= day < valid_to; versioned atomic writer never overwrites; config.KG_DIR only.
- c. No pre-registered value changed (k 8, window 120, min 100 as in the brief/owner's order).
- d. Leakage: window excludes day T; returns.reindex(sessions) makes the window date-aligned (TESTER round-1 fix); missing returns stay NaN, no zero-fill (log_returns); universe by year; sector changes only from the usable_from of the announcement that shows the new industry (no backdating). Min pairwise overlap is at least 80 returns by pigeonhole (two symbols with >= 100 of 120), so no two-point correlations.
- e. Paths via config; no secrets; no print; nothing deleted.
- f. Tests read; mutants (window ending at T, zero-fill, backdated sector, valid_to inclusive) killed; TESTER APPROVED 9c68524 at 6390469.
- K2-edge-type (65c7b30): write_edges validates edge_type exactly like version (str, regex plain name, no ".."), before any folder is created (kg/edges.py:155-159); "." and ".." fail the regex because the first character must be alphanumeric or _; the strict xfail was removed with a 13-case parametrised test that also asserts nothing is created.
- Ran: pytest tests/invariants/test_kg_edges.py tests/test_K2_tester.py at 65c7b30 -> 76 passed.
