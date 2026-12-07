APPROVED
Task: R21-2
Role: VERIFIER
Branch: row21/reparse-proposal
Head SHA: 23597ce
Result: APPROVED
Date: 2026-11-12

Re-issue for 23597ce = 1882509 + merge of main (91790e9, R20-9 files only). git diff 1882509 23597ce on scripts/propose_corp_action_reparse.py and tests/test_propose_corp_action_reparse.py is empty; tests re-run: 44 passed. The review below (written for 1882509, and the real output in out/R21-2 made at that commit) applies unchanged.

Task: R21-2
Role: VERIFIER
Branch: row21/reparse-proposal
Head SHA: 1882509
Result: APPROVED
Date: 2026-11-12

Re-issue for 1882509 = 63ff086 + Round 1 commit (scripts/propose_corp_action_reparse.py +69/-20, tests +118). Tests re-run in LYNX_V1-verify: 44 passed in 2.5 s. No new findings; the data files and the allowed-path scope are unchanged (still only the script and its test file).

## Round 1 check
- `combined_factor` (product of the NEW factors of all rows on the same ex-date, per symbol) and `check_combined` (same 0.25 band against that product; `None` compared with 1) were added next to the original `check`, which is unchanged, so the owner sees both. The report now sorts by check_combined. Nothing is approved or rejected by either check.
- Hardening: non-finite closes, bad_close on non-finite ratios, and a non-positive or non-finite new factor on gain/change rows become no_price (reason bad_factor / bad_close) instead of a wrong or NaN ratio; NaN parser factors are treated as None.
- I read the real output (out\R21-2\proposed_changes.json, commit 1882509): 341 changes; check: 284 consistent / 10 inconsistent / 43 no_price / 4 lose consistent; check_combined: 293 consistent / 1 inconsistent / 43 no_price / 4 lose consistent. Spot checks agree with the formula: 360ONE 2023-03-02 0.5 x 0.5 = 0.25 vs observed 0.2487 (consistent); BAJFINANCE 2025-06-16 combined 0.1 vs 0.1005 (consistent). The single remaining inconsistent line is JINDALSTEL 2008-01-21 (0.2, observed 0.1465), as in my earlier finding 1; it still needs the owner's hand look.
- Earlier MINOR findings 2-3 stand as written below.

## Previous review (63ff086), full text
Task: R21-2
Role: VERIFIER
Branch: row21/reparse-proposal
Head SHA: 63ff086
Result: APPROVED
Date: 2026-11-12

No BLOCKING findings. git diff main...63ff086 = exactly the 2 allowed files (scripts/propose_corp_action_reparse.py, tests/test_propose_corp_action_reparse.py). The branch contains the R21-1 parser (data/corporate_action_parser.py has _SPLIT_FROM_TO), so the default re-parse is the approved one. Tests re-run in LYNX_V1-verify: 26 passed in 1.1 s. I did not re-run the full proposal on the real files (about a two-minute read-only run); instead I checked the dev's real output out\R21-2\proposed_changes.json against the stored price files (below).

## Independent checks on the dev's real-run output (read-only)
- Totals as reported: 341 proposed changes = gain/consistent 284, gain/inconsistent 10, gain/no_price 43, lose/consistent 4, change 0; commit recorded 63ff0868... (the head under review). This agrees with my own old-vs-new parser comparison for R21-1 (337 gains, 4 losses on all 36,836 rows).
- Price evidence: I recomputed prev session (last strictly before the ex-date), ex session (first on or after) and the ratio from the adjusted files for 15 randomly chosen changes: 0 mismatches in ratio, prev date or ex-session date.
- The four losses are COROMANDEL 2012-07-13, DRREDDY 2011-03-17, NTPC 2015-03-20, ZEEL 2014-03-03, all `consistent` (price did not fall by the old factor): the debenture / preference "bonus" rows.
- The 10 `inconsistent` gains are as the dev lists (360ONE, BAJAJFINSV, BAJFINANCE, BESTAGRO, CGCL, DANGEE, EASEMYTRIP, FCL, SHRENIK, JINDALSTEL); 17 rows carry same_day.

## Findings
1. MINOR / for the owner (not a code defect): JINDALSTEL 2008-01-21 (split Rs 5 -> Re 1, new 0.2, observed 0.1465) is the one inconsistent gain that is NOT same_day, so there is no second factor-bearing row on that date to explain the larger drop. The owner should look at it by hand before approving that line (a corporate action on the date that NSE did not record is one possibility; I did not investigate further).
2. MINOR (brief item 3): evidence uses unadjusted CLOSE from the adjusted file's own CLOSE column; if a symbol's raw closes themselves carry a data error on the ex-date the ratio will mislead, which is why the band only sorts and approves nothing (as briefed).
3. INFO: the check also applies to rows whose ex-date is after the history cutoff (none appear in the changes by year list beyond 2026-09-29 questions; the by-year table shows 17 rows in 2026). The owner list should be read with the cutoff in mind; the brief does not exclude them.

## Checks that passed
- Item 1: every stored row is re-parsed through the same call the ingester makes (parse_subject(subject, face_value) then adjustment_factor; the face-value argument is the stored face_value column, which the ingester stores from raw faceVal); only parser-derived fields are compared (T8 asserts the arguments).
- Item 2: gain / lose / change classified after round(.., 12); unchanged-factor rows counted, not listed, with the separate "other parsed field differs" count (0 on real data).
- Item 3: prev = last session strictly before the ex-date, ex = first on or after (np.searchsorted side="left"), ratio, both dates, 10-day gap rule, no_price reasons (no_adjusted_file, no_ex_date, no_prev_session, no_ex_session, gap_gt_10_days, bad_close); consistent band 0.25 as a named constant, lose compared with 1 (T1-T6, M1, M3, M4).
- Item 4: same_day set when another row on the same ex-date has an old or new factor (T7).
- Item 6: only proposed_changes.json (with history_cutoff, generated_from_commit, sorted changes) and proposed_changes.md are written under --out-dir; the md has totals by kind x check, action type, year, and every line with inconsistent and no_price first, then same_day (T9 byte-identical data directories).
- Item 7: exit 0 on a completed run; exit 1 and nothing written on an unreadable file or a duplicate (symbol, ex_date, raw_subject) key, which is named (T10).
- Item 8: read-only on data\, Loguru, no network, one symbol file at a time; json written with allow_nan=False (a NaN cannot slip into the output silently).
- Mutation proofs M1-M4 map to tests I read (T5, T6, T4, T3). No pre-registered value, stored row or snapshot touched. Not re-run: tests/invariants (the merge commit did not trigger the hook; TESTER runs the suite).
