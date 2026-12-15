# Forward paper log of the frozen M4 model: pre-registration

Status: **APPROVED by the owner on 2026-12-09**, with two answers written into sections 3 and 6: the 2026 calibration file is scored with the 2027 models, and a counts-only interim summary is allowed. From this commit on, nothing below may change. Nothing has been built or run. The log goes live only on the owner's separate go. If something proves impossible as written, the log stops and the owner decides.

Authority: the owner's order of 2026-12-09. M4 is recorded NO-GO as pre-registered (`logs/m4_report.md`), and no further B1 variants are run on 2016-2025. Every rule not restated here is the `M4_PREREG.md` rule, and through it the `M3_PREREG.md` rule.

## 1. What this can and cannot show

This is the first test of the M4 model on weeks nobody has seen. It starts from a model that failed its ten-year test, so a pass would not cancel that result.

**A few months of data says almost nothing, and one year says little.** To measure this, the saved M4 logs (2016-2025, arm a, five runs) were cut into every possible stretch of consecutive weeks, and each stretch was judged with the five criteria:

| Stretch | h | At least one run has no trade at all (automatic fail) | 5%-95% range of the measured FDR | Stretches that pass all five |
|---|---|---|---|---|
| 13 weeks | 20 | 72% | 0.21-0.90 | 5% |
| 13 weeks | 60 | 63% | 0.19-0.70 | 16% |
| 26 weeks | 20 | 60% | 0.23-0.90 | 4% |
| 26 weeks | 60 | 54% | 0.19-0.70 | 14% |
| **52 weeks** | 20 | 42% | 0.25-0.90 | 0% |
| **52 weeks** | 60 | 35% | 0.22-0.70 | 4% |
| 104 weeks | 20 | 23% | 0.40-0.58 | 0% |
| 104 weeks | 60 | 11% | 0.25-0.55 | 6% |

- The FDR range covers only stretches in which every run traded. The stretches overlap heavily, so these are rough figures.
- Using that spread as a normal error at h = 60 over 52 weeks, a gate with a true FDR of 0.30 would meet the 0.35 limit about 62% of the time, and one with 0.39 (M4's ten-year figure) about 40% of the time. Over 104 weeks: about 70% and 34%. Criterion 2 can barely tell the two apart.
- At h = 60 the holding periods overlap: 52 weekly decisions hold only about four separate 12-week periods.
- So a GO is weak evidence that the gate works, and a NO-GO is weak evidence that it does not. A NO-GO can also simply mean too few signals; the report says which.

## 2. The model (frozen)

- B1 with the tuned values committed at 50ad7fe: h = 20 depth 4, l2 10; h = 60 depth 6, l2 3; learning rate 0.08. Never retuned.
- The 37 inputs of `M4_PREREG.md` section 3, with the same published-by rule: only rows released by the 19:00 IST run of the decision date, although more is public by the weekend.
- Five runs per horizon, each the mean of 5 models with seeds 5r to 5r + 4.
- Arms (a), (b), (c) and each run's ungated top 10; h = 20 and h = 60. No h = 5. Impact floor costs.
- **Yearly models, as in M4.** M4 saved no model files and scored only up to 2025, so the models must be fitted. A decision in year Y uses the M4 fold for test year Y: trained on the decision dates of years Y-5 to Y-2, purged and embargoed (for 2027: 2022-2025), with the regime model fitted as in M4. Each year's models are fitted once, before that year's first decision, saved with their hashes, and never refitted.

## 3. Calibration (approved by the owner, 2026-12-09)

The gate compares each week's scores with the matured outcomes of the previous 52 weeks. An empty log cannot supply them: with log rows only, the gate could publish nothing for the first year, and the verdict would come about a year later than in section 6.

**Approved:** one separate calibration file, kept outside the log. The weeks from 2026-01-02 up to the last week before the log starts are scored with **the 2027 models** of section 2 (trained on 2022-2025), under the same published-by rule.

- 2026 is the validation year of the 2027 fold. B1 uses no early stopping, so no 2026 label or score goes into those models, and the 2026 scores are out of sample. The embargo of at least the label horizon separates the last training labels from 2026.
- This differs from M4, where each week was calibrated on the previous fold's model. Here the calibration scores and the live scores come from the same models. Reported, not judged.

- It is stored in its own folder. It is not part of the log, is never judged, and no past week is written into the log.
- It is built and its hash recorded before the first decision. Outcomes of its last weeks are appended as they mature.
- No FDR, return or publication figure is computed from it. It would otherwise be a look at 2026.
- At each decision the gate uses this file plus the log's own matured rows, inside the usual 52-week window. The file drops out after about a year.

## 4. Weekly decisions

- The log goes live when the owner says go, after the code is merged and the models and calibration file are in place. Its first entry day is the first Monday after that.
- The decision date T is the last session of the week, as in M4. The job runs once the week is over, and the decision must be on file by 09:00 IST on the next session (normally Monday). Simulated entry is that session's open.
- The job refuses if any input is stale or empty, or if prices after T are already on disk.
- A week not on file by the deadline is recorded as MISSED, with the reason. It is never filled in later, and there is no option to allow a late row.
- A week counts only if all five runs at both horizons were recorded in time.

## 5. The log

- A new folder, `data/processed/forward_log/`, and a new, separate job. It shares no files with the old log.
- Decisions, outcomes and unfilled trades go into append-only files. Each weekly block carries the time, code commit, model and calibration hashes, and the hash of the block before it. A committed file holds the latest hash. The machine's clock alone proves little; a pushed commit is the only outside evidence of when a row existed.
- Every candidate is logged with its score, percentile, p-values and publication flags. No outcome field exists in the decision file.
- An outcome is written only once it has matured (the next session after the holding period ends), from the data on disk then. It is never revised. A later data correction is listed separately and reported, not judged.
- A code fix needs the owner's approval. If it would change any score or publication, this log is closed without a verdict and a new plan is needed.

## 6. The judgement

- Each horizon is judged **once**, when its first **52 counted weeks** have all matured.
- If the first entry day is Monday 2027-01-04 and no week is missed, the 52nd decision is 2027-12-24. Expected dates: **h = 20 about 24 January 2028, h = 60 about 22 March 2028.** Each missed week adds one week.
- The same five criteria as `M4_PREREG.md` section 4, on the mean of the five runs: invariants pass; FDR <= 0.35; every calendar year's FDR <= 0.5; a signal in at least 20% of weeks; net return per signal at least the ungated top 10's, with its 95% interval. A cell in which any run has no filled trade fails, as in M4.
- With 52 weeks inside one calendar year, the yearly criterion adds nothing beyond the FDR limit.
- Before then no FDR, return or interim verdict is computed or reported. Stopping early gives no verdict.
- **Interim summary (approved by the owner, 2026-12-09).** For the owner's capstone review, a descriptive summary may be produced at any time, headed "interim, not a verdict". It holds counts only: weeks on file, missed weeks (with reasons), publications per arm and horizon, matured outcomes, and rows written. It holds no FDR, return, hit rate, outcome value or verdict, and nothing computed from outcome values.
- No multiplicity correction: six cells, so a single GO could be luck.
- Report: `logs/forward_report.md`, opening with section 1, with the five runs' spread, the missed weeks and the Nifty 50 comparison. The GO/NO-GO is the owner's.

## 7. The old paper log

Retired on 2026-12-09 by the owner's order. It never recorded a decision: its only log line is a refusal. All 1,363 files in `data/processed/paper_log/` stay untouched. Its job is removed from the job list, and its backfill is not run.

## 8. Before it can start

1. The owner approves this plan, including section 3. Done on 2026-12-09.
2. The code is built tests first, reviewed by TESTER, and cleared by LEAD's security review.
3. The history guard fix (R20-15) is merged.
4. The data refresh runs every weekend, which needs the owner's word because its scheduled task is disabled. The 2027 universe file exists before the first 2027 decision.
5. The models and calibration file are built and their hashes committed.
6. The owner gives the go.

Signals only: nothing here places a trade. The app does not read this log. It keeps showing test data only, with the disclaimer. Realised FDR is an empirical number, not a guarantee, and q = 0.30 is an engineering target.

## 9. Amendments before go-live

Each amendment is committed before the trial run and before the first logged decision. Nothing in sections 1 to 8 is otherwise changed.

1. **Kish ESS precision fix (R25-4, merged 97b90b3; approved by the owner on 2026-12-10, OWNER.md item T).**
   - **The flaw:** `vanta/gate.py` `kish_ess` computed (sum w)^2 / sum w^2 in plain floating point. When all calibration weights are equal (a subset from one matured week), the true ESS is the row count n, an integer. With exactly 200 rows the float result fell just below or just above the strict floor `ess < 200`, depending on the weight's last bits, which can differ by processor. The floor is used twice: the age-only fallback (gate.py) and arm (b)'s abstention (m2.py).
   - **The fix:** weights are scaled by their maximum, then summed with correctly rounded `math.fsum`. n equal weights give exactly n.
   - **What did not change:** the floor (200), the strict `<`, the callers, and non-finite inputs (main's guarded expression, byte for byte).
   - **Effect on history: none.**
     - A recompute of every M4 decision at h = 5, 20 and 60 (108,780 decisions per arm per horizon) changed 0 decisions, and every published count is identical.
     - `scripts/check_ess_change.py` over all 114 stored M2 and M4 arm logs (12,400,920 gate calls) found 0 calls with exactly 200 equal-weight rows, 0 within 1e-6 of the floor, and 0 flags that differ from the exact rule.
   - **The M4 verdict and the frozen model of section 2 stand unchanged.**

2. **The year boundary for fit-models from the verified holiday list (approved by the owner on 2026-12-15, OWNER.md item AF.6; build task R24-6).**
   - **The problem:** `fit-models --year Y` needs the first session of Y as the fold boundary, and it took that only from the bhavcopy files. So the 2027 models could not exist before Friday 1 January's file arrived (about 21:00 IST). Meanwhile go-live must be recorded on or before 1 January for a first entry on 4 January, and it is never backdated.
   - **The change:** when the files do not yet reach Y, the boundary is taken from the committed, verified year-Y holiday list, with the same `extend_calendar` that `decide` already uses.
   - **What did not change:** the training years (Y-5 to Y-2), purge, embargo, validation year, B1 values, seeds, manifest and hashes. A test proves that fitting from the list and fitting after the first file arrives give identical predictions. The manifest records which source set the boundary.
   - **Condition:** the 2027 list must be verified by the owner by Monday 2026-12-28. Otherwise the change is not used, and the first entry moves to the next feasible Monday.
   - **Effect on history:** none. No model has been fitted for 2027, and the 2026 rehearsal models are not part of the log.
