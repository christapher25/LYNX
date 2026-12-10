APPROVED at 6d63435 (R27-P0, docs/vanta/PRISM_PREREG.md); every fact I checked is right. Four recommended wording fixes, none a factual error.

# R27-P0 fact check (TESTER, 2026-12-10)
Head **6d63435** on r27/prism-prereg. Read-only: parquet column reads in the worktree's linked data/ and csv reads in SFP, no write anywhere, no GPU. My scripts are in the scratchpad (prism_counts.py, prism_counts2.py, prism_counts3.py, main venv python, `-I`).

## v6 citations (read line by line)
All say what the document claims: L804-808 (5-day patches, random 40%, MSE on masked only), L810-812 (volatility clustering, volume-price coupling), L815-818 (about 1,500 tickers, 800 US, about 40 indices), L820 (250 days, stride 5), L825-826 (6 layers, d256, 8 heads, about 5 M), L833-839 (split by time, one encoder per fold), L841-861 (WFP, 20% replay, step budget set at Stage 21), L863-865 (leakage rule, MLflow lineage), L875-878 (A18 fallback), L1234-1236 (embargo at least the horizon; longest governs), L1386 (A14), L1395-1400 (A17, A18), L1555-1560 and L1664-1668 (N14), L576 (unlabelled use), L328 and L777 (cloud T4). L1329-1333 only supports "B1 is the main baseline"; the detail the document attaches to it (q 0.30, tau 26, ESS 200, cap 10, 52 weeks, five runs, the five criteria) is in M4_PREREG section 4, FORWARD_PREREG section 6 and INTERFACES.md line 118, and I checked it there: all agree.
The owner's frozen list in 1.1 matches the brief item by item (6 layers, d256, 8 heads, 5-day patches, 40% mask, MSE masked only, 250/5, per-fold time split with embargo, WFP with 20% replay, N14). Where v6 differs (cloud T4 vs local 3050 Ti; step budget from the loss curve vs 5 epochs) both are written and the owner's is marked frozen.

## Corpus counts re-run (all identical to the document)
- NSE adjusted: 3,132 series (2,989 with >= 250 rows), 7,941,176 rows, 1994-11-03 to 2026-12-07, 1,436,643 windows.
- Raw bhavcopy: 7,982 files; 5,522 EQ symbols, 10,171,333 rows; 2,390 symbols without an adjusted file, 2,226,299 rows, 348,805 windows.
- US: 803 files (802 with >= 250), 3,909,283 rows, 2004-01-02 to 2026-05-29, 742,200 windows; one column set in all files; no duplicate date, max gap 5 days, no missing or non-positive OHLC; 4,563 zero-volume rows; 105 close moves over 50%; 560 start in 2004 and 590 by 2006; adj_close empty in 3,904,464 rows (4,819 filled, earliest 2026-05-20, last empty 2026-05-20); AAPL 0.3185 on 2004-01-02.
- Indices: the stated rule gives exactly the 37 names listed, 103,315 rows, 2012-02-21 to 2026-12-09. (The document says the folder holds 231 names; I count 236 now: the daily index job may have added a few since. It changes nothing selected.)
- Cutoffs: all 12 dates (2014-09-29 ... 2025-10-06) reproduced as 60 bhavcopy-file sessions before each year's first session; the whole section 3 table (NSE, US, index, total, new-since-previous) matches in every cell. Counting file dates as sessions can only put a cutoff earlier, which is the safe side.

## Section 3, 4, 5 logic
- Folds = M4's (test years 2015-2025, then the 2026 cutoff for 2027); 2026 is the 2027 fold's validation year and FORWARD_PREREG section 3 says B1 has no early stopping: matches. Replay comes from windows eligible at the previous cutoff: consistent. N14 statement and the hash-chain manifest are complete and checkable.
- Kill criteria and the A18 folds (2017, 2021, 2025) are stated before any result; nothing in the file reports a PRISM result.
- Section 5 arithmetic: parameters per block 0.79 M x 6 = 4.74 M (+0.03 M); activations about 2.5 MB per window (I summed the saved tensors: 4,100 values per token x 50 x 2 B x 6 layers), so 1.2 GB at 512 plus 0.1 + 0.8 = 2.1 GB; 0.49 GFLOP forward and 1.5 with backward; 1.5 TFLOP/s gives about 1,000 windows/s. Window totals: 9.4 M for the first fold; 0.28 to 0.51 M per later fold (new + 20% of the previous eligible set), 21.4 M for the 11 later folds; A18 3 x 10 epochs over 1.126 M + 1.520 M + 1.950 M = 46 M; total 77 M, 21 h at 1,000/s, 53 h at 400/s. All correct. The 20:30 to 23:00 window matches the daily refresh and its 22:30 retry.

## Recommended fixes (wording, before the owner approves)
1. **Kill criterion 1 is not fully defined.** "Repeating the last unmasked patch" has no rule for a masked patch with no earlier unmasked patch (the first patches) and does not say "the nearest earlier unmasked patch". The evaluation mask (seed, 20 of 50 positions) for the held-out loss is not fixed. "On any A18 fold" does not say whether it is the warm-started encoder, the scratch one, or both. Fix each in one line.
2. **A18's rank-IC test depends on a head that section 4 says is not pre-registered.** Either say which head (for example the ridge on frozen encoder outputs, fixed in the amendment that registers the head) or say the rank-IC part is evaluated only after that amendment.
3. **D4's "2%" and "0.005"** are proposed thresholds with no stated reason; one line saying where they come from (for example the seed spread of the first run) would help the owner decide. Not required.
4. Cite M4_PREREG section 4 / INTERFACES for the gate constants instead of L1329-1333, and note the index folder now has 236 names.

## Verdict
APPROVED at 6d63435 as to facts. Items 1 and 2 are worth a one-line fix before the owner signs, since they are what a result would be judged by.

---
# Round 2 (347ae1a): APPROVED at 347ae1a
Checked `git diff 6d63435 347ae1a` (docs/vanta/PRISM_PREREG.md only, 13 lines). Kill criterion 1 now names the warm-started encoder, the fixed mask (20 of 50, seed 0 + series name + window end, same for every compared encoder) and the nearest-earlier-else-later baseline, with the from-scratch encoders reported not judged; A18 rank IC waits for the head's amendment and until then A18 is judged on held-out loss alone; D4 says it is a judgement call with no measurement behind it; the M4/FORWARD citations are added; the name count: re-run gives 236 names as written and 231 once case and spacing are ignored, exactly as the text now says. No frozen value changed. Nothing else in the file moved.
