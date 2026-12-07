Task: R21-1
Role: DEV-B
Branch: row21/parser-fix (from main bdb9ee5)
Head SHA: 2c9edf7
Result: READY
Date: 2026-11-12 (committed after another full invariant run finished)

Pre-commit hook on 7430cd6: tests/invariants 825 passed. Commands in the sections below were run on this code.

## What changed (data/corporate_action_parser.py, tests/test_corporate_action_parser.py only)
1. Splits: the original "from rs N ... to rs N" pattern is tried FIRST over the whole subject (every subject that parsed before parses identically). If it does not match, a wider pattern is searched only AFTER the split keyword (split / sub-division): Rs|Re[.] N ... to Rs|Re[.] N, "from" optional, "/-", "Per Share" and trailing text allowed. High confidence only when both amounts are > 0 and different; equal, zero, or one number -> low, factor None; consolidation (to > from) gives a factor > 1.
2. Non-equity bonus: a bonus subject containing debenture, preference, warrant, pref (whole word), ncd(s) or bond(s) (whole word) keeps action_type bonus and its ratio, but confidence is low, so no factor. "Bondada", "Prefecture" are not matched.
3. Bonus branch still runs first; branch order unchanged. No network, no file access in the parser.

## Finding while testing on real data (reported, fixed, not tuned to the expected numbers)
My first version made "from" optional with one pattern over the whole subject. The read-only run on the real files showed it mis-paired a dividend amount in front of the split text ("Dividend - Rs 1.35/- ... Face Value Split From Rs 10/- To Rs 2/-" gave 1.35 -> 2): 3 stored rows with a correct factor (MANINFRA 2014-08-28, RSSOFTWARE 2015-01-21, UNICHEMLAB 2010-10-21) would have changed and GREAVESCOT 2010-11-24 would have lost its factor. Fixed by trying the original pattern first and searching the wide pattern only after the split keyword; 7 tests added for exactly these subjects. The numbers below are from the fixed parser.

## Read-only evidence on the real stored files (nothing written under data\; script in my scratchpad, 1,277 split/bonus rows)
Splits (622 stored): stored factor present 284 -> new factor present 621.
- gain a factor (none -> value): 337 (LEAD expected close to 338). New factors on the gained rows: 0.1 x164, 0.2 x105, 0.5 x62, 0.166667 x2, 0.25 x2, 0.333333 x1, 0.4 x1.
- lose a factor: 0. Factor present in both but different: 0. New type differs from stored type: 0.
- still without a factor: 1 -> 'Split Us 64 Into 2 Parts' (UTIUS64-CI, 2002-10-25), a fund split, not a face-value wording; stays low/None (never guessed).
Bonus (655 stored): gain 0; lose 4, exactly the four expected: COROMANDEL 2012-07-13 (was 0.5), DRREDDY 2011-03-17 (was 0.142857), NTPC 2015-03-20 (was 0.5), ZEEL 2014-03-03 (was 0.045455). Factor present in both but different: 0.

## Commands and results
- python -m pytest tests/test_corporate_action_parser.py tests/test_ingest_corporate_actions.py -q -> 188 passed (132 in the new file). Before the change: 79+ failures of the new tests (wordings, non-equity bonus, dividend-first), regression cases passed.
- Tests: T1 all 13 wordings x 5 pairs plus the real SBIN / TATASTEEL / EICHERMOT / KOTAKBANK subjects and case variants; T2 decimals, equal/zero/one-number/none -> low, consolidation; T3 ten non-equity bonus subjects (+ratio recorded, + equity bonuses keep factors, + Bondada / Prefecture not matched); T4 28 pre-existing parses frozen with the values the unmodified parser produced; T5 200 seeded random pairs across the wordings; dividend-before-split subjects; amounts-before-keyword; source has no network/file access.

## Mutation proofs (applied, run, restored from a backup, diff identical)
- M1 require "from" again -> 47 fail (T1 wordings, real subjects, case, decimals, consolidation, T5).
- M2 accept only "Rs" -> 45 fail (same tests).
- M3 drop the non-equity check -> the 10 test_t3_non_equity_bonus cases fail.
- M4 equal values give a factor -> test_t2_unusable_pairs_are_low_and_have_no_factor fails.
- M5 (extra) drop the original-pattern-first step -> test_amounts_before_the_split_keyword_still_parse_as_before fails (first survived until that test was added).

## Differences from the brief
- Two-step split parse (original pattern first, wide pattern after the keyword) instead of one widened pattern, because of the finding above; requirement 4 (every currently high parse identical) is satisfied by construction.
- Nothing changes stored data, the ingester, adjust_prices or the guard.

## Main merged (DEV-B, 2026-11-12, after VERIFIER APPROVED 7430cd6)
Merged main (3d02c5b, R20-7) into the branch as 2c9edf7: merge commit only, no conflicts, no file overlap with the two R21-1 files (the parser and its tests are unchanged; the fix commit is still 7430cd6). python -m pytest tests/test_corporate_action_parser.py tests/test_ingest_corporate_actions.py -q -> 188 passed. Result: READY at head 2c9edf7 ("merge of main only").
The VERIFIER's two MINOR findings (keyword search could drop a future equity bonus that mentions "warrants"; wide pattern pairs the first Rs/Re amounts after the split keyword) are optional and I made no change: both are fail-safe or inert on the real files (only the four intended bonus rows are hit, 0 mis-pairings among the 337 gains), and a code change would reopen all three reviews.
