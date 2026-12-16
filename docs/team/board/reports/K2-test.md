Task: K2
Role: TESTER
Branch: tester/K2-r1 (from kg/k2-edges 6390469)
Head SHA: 6390469 (round 1). Tester branch SHA: 9c68524 (6390469 + tests/test_K2_tester.py, 46 tests), nothing pushed. Supersedes tester/K2 (e7da453, for 91d9e2b); DEV's copy of my round-0 file is already in the branch.
Date: 2026-12-16
Result: APPROVED

APPROVED at 6390469: the round-0 look-ahead is fixed and verified, the version check is sound, and every mutant on the changed code is killed. One LOW hardening item (edge_type is not validated like version) is pinned as a strict xfail; nothing is exposed today.

## Round-0 findings, status
1. LOW latent look-ahead: FIXED. `returns.reindex(sessions)` aligns by date, so a frame missing a session gets a NaN row instead of shifting the window onto day T. Checked: dropping a session gives exactly the same edges as the full frame with that row set to NaN; extra non-session dates in the frame are ignored; a frame indexed by Timestamps (not dates) gives the same edges (I suspected silence here and was wrong: pandas matches them); duplicate dates fail loudly (ValueError), not silently.
2. INFO write_edges version: FIXED. A version must be a plain name; `""`, `.`, `..`, `a/b`, `a\\b`, `../x`, `..\\x`, `a..b`, spaces, `;`, `C:x` and `/abs` are refused before anything is created; `v1`, `20261216_024555`, `2026-12-16`, `v1.2` are accepted.
The other round-0 INFO items are unchanged and DEV marked them LEAD's call (open-ended last snapshot, delisted company's open sector span, announcements after the last session dropped, duplicate promoter rows, the sector grouping review).

## New finding (LOW, hardening)
F2. LOW, kg/edges.py `write_edges`: only `version` is validated; `edge_type` is joined into the same path unchecked, so `edge_type="../../x"` writes outside the edges folder. The script passes literals, so no exposure today. Fix: apply the same plain-name check to edge_type. Test: test_an_edge_type_that_would_leave_the_edges_folder_is_refused (xfail strict).

## Commands and results (detached at 6390469, then my branch)
- python -m pytest tests/invariants/test_kg_edges.py tests/test_K2_tester.py -q: 62 passed, 1 xfailed in 1.41s.
- My file three runs: 45 passed, 1 xfailed each time (about 1 s).
- Pre-commit hook on my commit passed the invariant suite.
- Nothing written under data\ (tmp_path only); no real-data run this round (the round-0 --limit 20 check stands; the full month is LEAD's).

## Mutants killed (scratch edits, restored by git checkout, tree clean)
Reindex removed (2 tests); version check removed (the whole bad-version set); ".." rule removed (a..b). Round-0 mutants (window ends at T, zero fill, valid_to inclusive, K 9, universe ignored, unmapped span kept, promoter backdated, unverified accepted, tie-break by column order, 99/100 boundary) remain killed.

## For LEAD
- Merge K2 (6390469) and tester/K2-r1 (9c68524); the latter replaces tester/K2. F2 can go to DEV-B in a later task; its xfail mark turns into a failure when fixed.
- Still yours: the real-data month (2025-01) counts, RAM for the full same_sector pair expansion, the sector-map grouping review, and the open-ended edge semantics for delisted companies and the last snapshot.
