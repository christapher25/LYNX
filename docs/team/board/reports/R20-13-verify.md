APPROVED

Task: R20-13
Role: TESTER (verifier checks, lean mode)
Branch: row20/future-actions-guard-rule (checked detached at 4fe1a08)
Head SHA: 4fe1a08
Result: APPROVED
Date: 2026-12-08

## Findings
1. MINOR (recorded by LEAD, not built). new_action_symbols still exempts the ADJ_ changes of a symbol whose only new action is future-dated. The guard therefore relies on adjust_prices not applying it, and part 1 now ensures that. The cost of closing it is reading the bhavcopy dates on every verify.
2. MINOR (stated). The always-on guard takes about 4 more minutes, but only when an F&O unit needs the rule, because it reads all 6,567 F&O files. DEV-A measured 363 s in total and 0.38 GB peak RSS, inside the 2 GB limit.

## Checks that passed
a. Every behaviour maps to the owner's order G, the brief and Addendum 1:
   - Part 1.1: last date = the newest DATE of the whole loaded EQ panel, worked out once in main() and passed down. process_symbol's fallback is the panel's date, not the symbol's (TESTER mutant t8).
   - Part 1.2: ex > last date is not applied, and ex == last date is applied (DEV mutant a). One log line per skipped action, plus a total.
   - Part 1.3: the next run applies it, and output for reached actions is identical to before (assert_frame_equal against the old call).
   - Part 1.4: the search for apply_backward_adjustment callers is pinned by a test. report_unexplained_moves stays read-only.
   - Part 2:
     - (a): reached and > cutoff; every such action must be a split or bonus, which is stricter than the brief.
     - (b): equal rows, keys and column set; only FACTOR_DERIVED_COLUMNS differ.
     - (c), (d): exact digests, with no tolerance (DEV mutant c).
     - Addendum (e) and (f): the current side is rebuilt exactly. Factors come from apply_backward_adjustment on the adjusted file's raw columns, and only after those columns are checked against the snapshot.
     - Any exception fails the unit with its reason (DEV mutant e).
   - ALLOWED kind "new-action derived (reproduced)" is counted separately, names the columns and actions, and is in the CLI counts line.
   - Composition:
     - --expected-changes unchanged.
     - --expected-fills: the rule runs on the plain compare only.
     - A re-parse symbol keeps R21-4 exactly. A re-parse symbol with another new action is judged by R21-4 alone; the dev report says so, as the brief asks.
   - Raw inputs are read only when a unit needs the rule, only for those symbols (spy test). run_data_refresh gets the rule with no flag. No snapshot is re-taken.
b. Nothing missing:
   - Every tests-first item has a test.
   - The dev showed mutation proofs (a) to (g). TESTER killed 9 more; the one survivor is covered twice over (R20-13-test.md, Info 1).
   - The passing check: 697 passed (the brief's list plus the F&O pipeline and ban tests), invariants 841. The dev ran the read-only real-data guard: INTERARCH and TECHM admitted; SPAL FAILs at (a) until LEAD re-adjusts, as the brief expects.
c. No pre-registered value is involved. M3 parameters and docs/vanta are untouched.
d. Data rules: the change only skips future actions and admits exactly reproduced columns. It loosens nothing for pledging, circuits, breadth, universe or indicators (DEV and TESTER tests). No look-ahead is added: an action is used only once the market has reached it.
e. Conventions:
   - Allowed paths only: data/adjust_prices.py, scripts/history_guard.py and tests/** (`git diff --name-only main...4fe1a08`).
   - Nothing under vanta/ or docs/vanta/, and no stored data changed. The only file writes in the diff are in tests, under tmp_path.
   - No new dependency. Security CLEAR (R20-13-sec.md).
f. Tests read: they assert the failure reason ((a), (c), (d), (e), (f), raw, "not reproduced (") and the ALLOWED count, not only that something failed.
g. Hand check against the dev's real-data run: TECHM fut_oi exactly x2 with a 2026-11-30 bonus of factor 0.5 (1/0.5 = 2). INTERARCH: a split of factor 0.2 with noise of 2e-16 relative. Both are consistent with a factor-only change.

- At 4fe1a08: 697 passed (TESTER file included); invariants 841 passed; Security CLEAR.
