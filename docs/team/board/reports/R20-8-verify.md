APPROVED
Task: R20-8
Role: VERIFIER
Branch: row20/breadth-compare
Head SHA: d80327c
Result: APPROVED
Date: 2026-11-12

Re-issue for d80327c = 1f4e645 + merge of main (R20-7 files only). git diff 1f4e645 d80327c on scripts/compare_breadth.py and tests/test_compare_breadth.py is empty; tests re-run: 19 passed. The review below (written for 1f4e645) applies unchanged.

Task: R20-8
Role: VERIFIER
Branch: row20/breadth-compare
Head SHA: 1f4e645
Result: APPROVED
Date: 2026-11-12

Re-issue for 1f4e645 = 7df04ab + Round 1 commit (scripts/compare_breadth.py +6, tests +26). Tests re-run: 19 passed in 1.0 s (synthetic files). No new findings.

## Round 1 check
- My review of 7df04ab missed that a NaT date can never satisfy `date < old last date`, so a row with a missing date could hide from the STOP rule (the gate failing open). TESTER caught it. I should have tried missing keys against the strict comparison; I now note the pattern for gates: test empty and missing-key inputs.
- Fixed: `read_breadth` raises CompareError (exit 2, no report) when any row in either file has a NaT date; an empty OLD file is exit 2 (no old last date, so the gate would pass on nothing). An empty NEW file still stops: every old date is "removed" and before the old last date (exit 1), pinned by a test. Both fixes are in the right place, run before any comparison and before anything is written.
- Tests: NaT in new, NaT in old, empty old, empty new = STOP. Dropping either check fails the matching test, as the author's mutation proof says.
- Earlier MINOR findings 1-3 stand as written below; nothing else in the diff.

## Previous review (7df04ab), full text
Task: R20-8
Role: VERIFIER
Branch: row20/breadth-compare
Head SHA: 7df04ab
Result: APPROVED
Date: 2026-11-12

No BLOCKING findings. git diff main...7df04ab = exactly the 2 allowed files (scripts/compare_breadth.py, tests/test_compare_breadth.py). Tests re-run in LYNX_V1-verify: 15 passed in 1.3 s (synthetic tmp_path files). I did not run the script on the real breadth files; the dev's self-comparison result (0 differences, exit 0) is unverified by me.

## Findings
1. MINOR (brief "--new defaults to the breadth output path taken from the breadth module / config.py"): DEFAULT_NEW is `config.BREADTH_FEATURES_DIR / "universe_breadth.parquet"`; the file name is a second literal copy of features/blocks/breadth.py:113 (there is no constant to import). If the breadth block's file name ever changes, the default silently points at a missing file (the script then exits 2 with an unreadable-input message, so it fails loudly). Fix: none now; LEAD passes --new explicitly if in doubt.
2. MINOR (brief item 5): the by-year counts cover history differences only, and on-or-after dates are listed in full in their own section instead of being counted by year. Disclosed by the dev; it matches the owner's condition (only history matters) so no action.
3. MINOR (brief item 3): `changed` compares with `a == b` on the merged frame; after the outer merge the boolean column becomes object dtype for added/removed rows. For rows present in both files the comparison is exact and tested (flag flip, NaN cases), and added/removed rows are classified from `_merge`, so no wrong class results; noted only for future edits.

## Checks that passed
- Item 1: both files read, key = date normalised to datetime64[ns] (ms vs us cannot cause false differences, tested); duplicate dates in either file, unreadable file or missing columns raise CompareError -> exit 2 with no report written.
- Item 2: OLD LAST DATE = max of all old dates (missing-flagged rows included); the report prints it and the last non-missing date (non-missing flag and non-NaN value).
- Item 3: classes added / removed / changed / same from the outer-merge indicator; changed = any of the 3 value columns differs, floats exact with NaN equal to NaN (`_same`), no tolerance; the > 1e-9 count and max abs difference are information only (T7: a 1e-12 change is changed and counted 0).
- Item 4: history difference = non-same AND date < old last date (strict); verdict first line "HISTORY DIFFERENCES: N (STOP)" or ": 0"; exit 1 only on a history difference; the old last date itself and later dates never stop (T2, removed-old-last-date test).
- Item 5: counts split before / on-or-after the old last date, every history-difference date listed in full with old -> new values (not a sample), the CSV carries one row per differing date, by-year counts present.
- Item 6: reads only; writes only --out (parent dir created) and the CSV (T9 asserts bytes and mtimes of everything else unchanged); Loguru, no print(); missing stays NaN (shown as "NaN").
- Mutation proofs M1-M4 each map to a test I read (T7, T2, T4, T6); the dev strengthened T6 after M4 first survived, which is the right fix.
- No pre-registered value, data or model touched; nothing under data\ written. Not re-run: tests/invariants (825 at the author's pre-commit; TESTER).
