# LYNX: project report, first full draft (2026-12-23)

Draft. Every number names its source file. `logs/` files are not in git; their hashes are in NUMBERS.md. **TO FILL** marks a gap.

## Summary
LYNX is a signal-only research system for Indian equities: it ranks stocks, publishes a signal only when a statistical gate allows it, and never
places a trade. What is established so far:
- **Every gate milestone, M1 to M4, was NO-GO** under its pre-registered criteria (NUMBERS.md §3). The system has not shown a controlled
  false-discovery rate.
- **107 price-adjustment records were later corrected, and one was added** (`logs/agent_team_decisions.md`, run 20261223_092745). All M1-M4
  figures were computed **before** this correction and have not been re-run.
- **The announcement extractor is prompt-only** (Qwen3-4B, no fine-tuning), judged against **120 labels from one annotator**
  (`docs/llm/LLM_PREREG.md`, Amendment 1). Its test result: **TO FILL**.
- **PRISM, the pretrained encoder with a graph head, has no result yet.** No supervised fold has been trained on real data.

## 1. Question and rules
Can a model's ranking, passed through a gate, publish weekly signals whose share of losers stays at or below a target (q = 0.30, limit 0.35)?
Realised false-discovery rate (FDR) is an empirical figure, not a guarantee (NUMBERS.md header). Rules fixed before results: pre-registration of
each milestone (`docs/vanta/M2_PREREG.md`, `M3_PREREG.md`, `M4_PREREG.md`, `PRISM_PREREG.md`); walk-forward folds with purge and embargo;
invariant tests N1-N14; costs on every return; missing data stays missing.

## 2. Data
| Item | Value | Source |
|---|---|---|
| Equity bhavcopy | 7,982 daily files, 1994-11-03 to 2026-12-09; 5,522 EQ symbols, 10,171,333 rows | PRISM_PREREG §2 |
| Adjusted prices | 3,132 symbols, 7,941,176 rows | PRISM_PREREG §2 |
| Universe | top 700 by trailing 252-day turnover, one file per year 1996-2026 | NUMBERS.md §1 |
| F&O bhavcopy | 6,517 daily files from 2000-06-12 | NUMBERS.md §1 |
| Announcements | 1,676,668 (2003-01 to 2026-12-12) | `docs/llm/LLM_PREREG.md` §7 |
| US pretraining corpus (local only) | 803 tickers, 3,909,283 rows | PRISM_PREREG §2 |

Limits: the US list is from 2026 constituents (survivor bias, PRISM_PREREG §2). 2,390 NSE symbols have no adjusted file and are left out (same).

### 2.1 The corrections
Stock splits, bonuses and similar actions were found wrong or missing in the adjustment records. The approved correction changed 107 records and
added one (`logs/agent_team_decisions.md`, 2026-12-23 IST). After it, 98 adjusted-price files differ; all were listed beforehand and every
adjusted file rebuilds exactly from raw prices times factors (LEAD team folder, `reports/CA-APPLIED-verify.md`). Effect on any M1-M4 figure:
**TO FILL** (not measured). Still open: further missing corrections (owner item D-3): **TO FILL** count and status.

## 3. Baseline: 12-1 momentum (Stage 7)
The first published spread (4.69%) counted about 21 overlapping copies of about 370 months with a later universe (`logs/stage7_longonly.md` §1).
Clean series, 252 monthly rebalances 2005-2025 (NUMBERS.md §2):

| Series | Net annual | Sharpe | Max drawdown | 95% CI |
|---|---|---|---|---|
| Long-short decile | 10.58% | 0.38 | -82.2% | -1.84% to 23.01% |
| Long-only top decile | 19.46% | 0.67 | -78.0% | 5.83% to 33.08% |
| Equal-weight universe | 11.63% | 0.39 | -73.8% | -2.04% to 25.31% |
| Long-only minus universe | 7.82% | 0.54 | -58.1% | 1.17% to 14.47% |

It trades at the signal close, so it is mildly optimistic.

## 4. The gate milestones
Criteria: FDR <= 0.35; no calendar year above 0.5; published in at least 20% of weeks; net return per signal at least that of the ungated top 10.

| Milestone | Score | Best judged figures | Result | Source |
|---|---|---|---|---|
| M1 | momentum top 10, from 2013 | FDR 0.479 to 0.526 | NO-GO | `logs/m1_report.md` |
| M1b | corrected candidates, percentile score | FDR 0.422 to 0.502; published 6% to 13% of weeks | NO-GO | `logs/m1b_report.md` |
| M2 | CatBoost (B1), 2016 on | FDR 0.442 to 0.478 | NO-GO | `logs/m2_report.md` |
| M3 | B1, hold-to-horizon labels | h=60 FDR 0.334, worst year 0.667 | NO-GO | `logs/m3_report.md` |
| M3 re-run (parser fix) | same | h=60 FDR 0.356 | NO-GO | `logs/m3_report_datafix.md` |
| M4 | B1, 37 scale-free inputs, 5-run mean | h=60 FDR 0.384 to 0.389, worst year 1.000 | NO-GO | `logs/m4_report.md` |

What did hold: at h = 60 the gate's signals beat the ungated top 10 on net return in M3, the re-run and M4, with intervals above zero (M4:
+4.30 to +4.73 points; NUMBERS.md §3). This is **not** a pass: FDR stayed above the limit, single years were far above 0.5, and the 2016-2025
window was inspected repeatedly (M2_PREREG §1, M3_PREREG §1, M4_PREREG §1), so it is weaker evidence than unseen data.

## 5. Forward paper log
The pre-registered forward test judges each horizon once, after 52 counted weeks (`docs/vanta/FORWARD_PREREG.md` §6). Its own text states that a
year says little: 52 weekly decisions at h = 60 hold about four separate periods (§1). Status and first entry date: **TO FILL**. No forward
result exists. A rehearsal ran end to end; the gated arms published nothing in 4 weeks (NUMBERS.md §4).

## 6. PRISM
### 6.1 Design (frozen)
A 6-layer patch transformer (d_model 256, 8 heads) pretrained per fold on masked 250-day windows, warm-started fold to fold, cut off 60 sessions
before the test year (PRISM_PREREG §1, §3). A two-layer relational graph network on top, compared with B1 on B1's labels (Amendment A1).
For the first run: two edge types, same_sector and corr_knn; no promoter groups (A1.9 C9).

### 6.2 Status
| Item | Status | Source |
|---|---|---|
| Pretraining on corrected prices | folds 2015 and 2016 done (2015: 16,600 steps, loss 0.825), later folds running or queued | `logs/agent_team_decisions.md`, 2026-12-23; run records **TO FILL** |
| Two encoders trained before the correction | kept, used for nothing | PRISM_PREREG, A1.9 |
| Supervised head | **not trained on real data; no result** | |
| Kill rules | validation rank IC <= 0 at both h=20 and h=60 stops the test years | A1.5 |

**Stated limit:** 2016-2024 labels are opened before the decision rule is applied, since each year is the next fold's validation year; only 2025
stays unopened until the evaluation (VERIFIER, `reports/R27-FOLD-inputs-judgement.md`).

## 7. Announcement extractor
Prompt-only Qwen3-4B, 4-bit; no training set exists. 120 labelled items: 20 for prompt development, 100 locked test, split committed before any
model saw an item. One annotator; agreement not measured. Pass bar: macro-F1 >= 0.70, precision >= 0.80 on material events, all spans verbatim,
name-masking invariance. Label counts: 51 not an event, 43 other, 13 management change, at most 3 of any other type, so a pass would say little
about the rare types (all from LLM_PREREG, Amendment 1). The extractor never decides, scores or ranks a stock (LLM_PREREG, introduction).
Result: **TO FILL**.

## 8. The product around it
A read-only API with tiers, passkey sign-in, a website and a mobile app that show a signed weekly snapshot (repository). None is deployed; no
server, domain or store account has been bought. Security review findings and open items: **TO FILL** from the security report.

## 9. Engineering
Pre-commit invariant suite: 1,161 passed, 1 skipped (hook run for commit 2523076, 2026-12-23). Team process: builder, tester, verifier, lead
review before a merge. Total test count and CI result at the final commit: **TO FILL**.

## 10. Threats to validity
Repeated use of 2016-2025; data errors found late (§2.1); survivor bias in the US corpus; one annotator; cost and impact model is an assumption
and only the 0.05% tier binds in practice (NUMBERS.md §3); entry at the next open is simulated, not traded.

## 11. Conclusion
At the time of writing, LYNX has a tested pipeline and an honest negative result: its gate did not meet the pre-registered bar in any milestone.
The open questions are whether corrected data changes that, and whether PRISM beats B1. Both are **TO FILL**.

## TO FILL list
Extractor test result; effect of the corrections on M1-M4; D-3 remainder; forward log status; pretraining run records; PRISM results; security
findings; final test counts; related work and method figures; authorship.
