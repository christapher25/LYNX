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

3. **Trades that cannot be sold when the horizon ends, and the two-line verdict (owner, 2026-12-23, 04:25 Central; final text approved by the owner on 2026-12-23; built in FWD-MATURE).** Fixed before any forward decision or result exists.
   - **The problem.** As the code stood, one candidate without an exit date kept its whole week from ever maturing. That is a stock locked at its upper limit at the open, one that did not trade on the entry day, or one suspended at the horizon end. The verdict would have lost exactly those weeks.
   - **Open trades follow M4's label code exactly** (`vanta/labels.py`, through `vanta.m2.hold_to_horizon_label`): a known delisting exits at its last traded adjusted close, and a halted stock at its first close after the halt, however late. No trade is cut after a fixed time.
   - **A lower circuit lock does not delay the sale.** M4's hold label sells at the close of the horizon session, locked or not. This is M4's rule unchanged. It is optimistic, because such a sale may not be possible in practice. The verdict report also counts exits made at a lower circuit lock. The rule does not change.
   - **Never bought** (upper lock at the open, or no trade that day): final at once, as in M4. No return; in neither the FDR nor the gate's calibration pool.
   - **Per row.** A pending trade never holds back another row or week. Every other row is recorded once it has matured and enters the gate's pool, as in M4. A pending trade enters the pool when it has an outcome.
   - **Only the final verdict closes open trades.** A horizon's verdict is due when its 52nd counted week falls due (the session after the horizon end). If judged trades are still open then, the verdict waits up to **20 sessions** more. Trades still open after that are valued at the last traded adjusted close, with normal costs, and marked **UNRESOLVED EXIT**. This value is used in the verdict only. It is never written into the log and never reaches the gate.
   - **Two lines.** Line 1 uses those values. Line 2 counts every UNRESOLVED EXIT as a total loss of the position (-100%), plus the entry charges and the entry half of the price impact. Nothing is charged for a sale that never happened. All five criteria are computed on both lines.
   - **GO needs a GO on both lines.** Otherwise NO-GO. With no UNRESOLVED EXIT the two lines are equal. Line 2 also lowers the ungated comparator, so it is not stricter on criterion 5 by itself; needing both lines covers that.
   - **When a delisting is known.** M4 learns of delistings from the yearly universe files. The verdict therefore waits until the 2028 universe file exists. A stock that stopped for good in 2027 then exits at its last traded adjusted close on both lines, as in M4. Without this sentence the same stock could be a total loss on line 2, depending only on when a file was built. A stock that stops in early 2028, after that file's cutoff, can still be an UNRESOLVED EXIT. Not built yet: this check comes with the verdict report.
   - **Current data.** The verdict refuses if the adjusted prices do not reach the newest session.
   - **The verdict report will show these counts,** also when they are zero (the report is a later task): never bought (by reason), delisted, first close after a halt (with sessions late), still open, UNRESOLVED EXIT.
   - **What differs from M4:** M4 leaves a bought trade without any exit out of its figures (NO_DATA). Here the final verdict counts it, twice. Everything before the verdict is M4's rule.
   - **How often it happened in M4** (decisions 2016 to 2025, floor impact; `reports/FWD-AMENDMENT-counts.md`, VERIFIER, read-only):
     - h = 20, 98,646 candidates: 16 never bought (12 upper lock, 4 no trade), 0 without an exit, 65 delisted at terminal value, 60 sold late (51 of them more than 20 sessions late, at most 180).
     - h = 60, 98,646 candidates: 16 never bought (12 and 4), 0 without an exit, 198 delisted, 129 sold late (90 more than 20 sessions late, at most 160).
     - Published rows of arm (a), summed over the five runs: h = 20, 1,562 rows, 9 sold late (5 over 20 sessions), 0 delisted; h = 60, 6,606 rows, 39 sold late (34 over 20), 5 delisted. Arms (b) and (c) are in the same file.
     - "Sold late" means sold after the horizon session. M4 had no trade without an exit; its data ran to 30 September 2026. The forward verdict comes soon after the last decisions, so here it can happen.
   - **What it replaces.** Section 5, "An outcome is written only once it has matured": now per row. Section 6, "when its first 52 counted weeks have all matured": now as above. Section 6, interim summary: it also counts the weeks with open trades, still without any value.
   - **Unchanged:** the model, the gate, q, the five criteria, costs, horizons, and every M4 figure.

4. **The weekly decision needs that day's refresh (owner, 2026-12-23; final text approved by the owner on 2026-12-23; built in DECIDE-GATE).**
   - `decide`, `calibrate` and `mature` refuse, and write nothing, unless one finished refresh is on record for the session they need (the decision session; for `calibrate` its end date; for `mature`, `mature-calibration` and the verdict the newest session), with no later failed or unfinished refresh: every step done except as below, the history guard passed, adjusted prices up to that session, and every feature block rebuilt, or confirmed unchanged, by that run (or by an earlier attempt of the same day's run with no other refresh in between). The record holds the files' hashes. A daily or weekly refresh that starts writing removes it. The hashes cover the adjusted prices, the universe files and the feature blocks: if one of these files is changed in any other way, it no longer matches and the decision is refused. Raw source files changed by hand are not covered. A weekly run may write the record only if every source of that day passes the daily run's own check and no step was skipped.
   - `fit-models` also needs a finished record, of any day, because the 2027 models are fitted once and then frozen. `recheck` needs one too, so that a half-finished rebuild is not listed as a correction.
   - `decide` holds the refresh lock while it reads, so no refresh can change files under it. A refresh that finds the lock held by such a command waits up to an hour, then raises an alert. If another refresh holds it, the second one stops quietly; a day skipped that way is caught by the check for missing days.
   - **When it runs:** right after the good refresh of the week's last session, normally on Friday evening. The weekend is the backup. A failed Sunday run cannot spoil a decision already on file, but it blocks a weekend backup until a good rerun.
   - A refusal can be retried until the deadline of section 4 (09:00 IST on the next session). After it the week is MISSED, as before.
   - **One exception:** the day's FII/DII figure. The source shows only the latest day, so a missed capture is lost for good, and M4 already accepts a missing value there. It counts as lost only after the day's final attempt has failed, or once the next session's day has begun. The decision goes ahead, the loss is written into the week's decision block, and the interim summary counts such weeks. The verdict report will show them too. Every other source stays strict; NSDL's usual publication lag stays allowed, as today.
   - A trading day missing from the data raises an alert at the top of the owner's page, and the daily refresh rebuilds nothing until it is filled. The weekly refresh writes no record while a day is missing, so no decision can be made.

5. **The showcase app may read a signed export of the weekly picks (final text approved by the owner on 2026-12-23).**
   - This replaces two sentences at the end of section 8: "The app does not read this log. It keeps showing test data only, with the disclaimer."
   - After a decision is on file, one separate program writes a signed file: for each horizon the ungated top 10 of **run 0**, with symbol, rank (order of the score within that run), decision date, entry rule, holding period, and whether **arm (a) of run 0** published it. Run 0 and arm (a) are fixed here so that nobody can choose later.
   - The file holds no price, return, outcome, hit rate or FDR. The interim rules of section 6 stay as they are.
   - The export only reads the log. The app and its server never write to the log, are not needed by `decide`, `mature` or the verdict, and cannot change what is judged.
   - This amendment only permits the export. Nothing is exported or shown without the owner's separate go.
   - The picks are shown only to the named testers of the showcase, only during its dates.
   - **Known side effect:** testers see picks before the verdict. LYNX places no trade, so this does not change what is measured.

6. **Circuit marks on stocks without a fixed price band (approved by the owner as drafted, 2026-12-23).**
   - **Fact.** Since Monday 3 August 2026, the first day of NSE's closing auction for F&O stocks, NSE's daily price-band-hit file marks many stocks that have no fixed price band. LEAD's count from the raw files, EQ series: 9 such marks from January to July 2026, 3,270 from 3 August to 23 December. In about 1.3% of them had the day's high or low moved about 10% from the previous close. The auction has its own limit of 3% around a reference price. That the marks come from it is likely, not proven: no NSE document that says so was found.
   - **Why it matters.** The rules read a mark as "locked at the circuit". The two circuit gates remove the stock from that week's candidates, and an upper mark with open = high is recorded as "could not buy". Such a stock could be traded normally. The second effect removes trades that fell from the open, so it can flatter the results.
   - **Rule.** From 3 August 2026, a mark on a stock that NSE lists with no fixed band (the list of the session before) counts only if that day's raw high (upper) or raw low (lower) was at least 9.85% from the previous close (PREV_CLOSE in NSE's daily price file). 10% is the first limit NSE sets for these stocks; 9.85% allows for rounding. Marks on stocks with a fixed band, and every date before 3 August 2026, stay exactly as they are. A stock whose band status is unknown keeps its mark, as does one with a missing price. The same rule applies to the gates, the calibration and the outcomes.
   - **Fixed.** The rule was chosen without looking at any outcome. It does not change after results.
   - **Not affected:** M4's results (2016 to 2025), the training data of the 2027 models (2022 to 2025), P3 folds (labels up to 2024). **Affected:** the circuit feature files from 3 August 2026.
   - **Check (VERIFIER, label-free; `reports/FWD-AMENDMENT-6-verify.md`).** In the files of the universe stocks the rule keeps 19 of 3,018 marks from 3 August to 23 December 2026. Tried on 2010 to 2025, where it does not apply, it would keep 220 of 230.
   - **Rebuild.** The circuit files are rebuilt once and the history guard gets a new baseline (cutoff still 29 September 2026); the old baseline is kept. First a comparison must show that only marks this rule removes have changed. With any other change there is no new baseline and the old files are restored.
   - **Safety check.** The forward log refuses to write a decision, calibration or outcome while any circuit mark of a session from 3 August 2026 has an unknown band status in the built files, because false marks could then come back unseen. If NSE never publishes a day's band list, the owner acknowledges that day by name in a committed line (`scripts/band_list_acknowledged.txt`), and its unknown stocks keep their marks. The check never stops go-live or the recording of a missed week.
   - **The verdict report shows how many marks the rule removed,** upper and lower separately: from 3 August 2026 to the session before the first judged decision date, and from that date to the session the last judged week falls due; sessions with no published hit list are counted apart. It is a count only and changes no result.

7. **The stock universe, and renamed stocks (ordered by the owner on 24 December 2026; final text approved by the owner on 2026-12-25; part B not built yet).** Fixed before any forward decision or result exists.
   - **A. The universe limit.** The universe is the top 700 by traded value of the symbols that had at least one corporate action on record when the list was first fetched in September 2026, not of the whole market. A stock without one has no price file and can never be picked. For 2026, 102 of the 700 most traded symbols were missing (19 of the top 100; 18.3% of the top 700's traded value). Counting only symbols traded on at least 240 sessions, 58 were missing (5 of the top 100; 5.3% of value). For 2027, counted on data to 24 December 2026: 157 of the 700 most traded symbols are missing (23 of the top 100; 24.3% of the top 700's traded value). Counting only symbols traded on at least 240 sessions, 76 are missing (9 of the top 100; 8.4% of value). The 2027 universe file is built later, with data to the year's end, so these counts may still move. The limit stays for 2027. In the forward log it is not look-ahead: everything is known on the decision date. The verdict holds for this universe only, not for the whole market. The limit also applies to every year of the backtest, where it does use later information; the direction of the effect is unknown. A fix belongs to the next version, with its own pre-registration.
   - **B. Renamed stocks.** If a bought stock stops trading under its symbol and NSE's daily price file shows the same ISIN under a new symbol, the trade continues under the new symbol: the same position, entry price and costs, with M4's exit rules applied to the new symbol's prices. The ISIN of the old symbol's last session is compared with that of the new symbol's first session. Splits and bonuses between entry and exit are applied as for any stock, also if they change the ISIN later. Such a trade is not a delisting and not an UNRESOLVED EXIT because of the rename. If the ISIN changes with the rename, or nothing trades under it, the rules of amendment 3 apply unchanged. The verdict still waits for the 2028 universe file, as amendment 3 says. The verdict report counts these trades.

8. **Days without an NSDL figure (approved by the owner as drafted, 2026-12-25; built in fix/nsdl-gap; the list is `scripts/nsdl_no_figure_sessions.txt`).**
   - On some sessions NSDL publishes no foreign-investor figure. The three FII flow inputs of the next session are then missing. If that session is a decision date or a calibration week, the job goes ahead and the model receives the three inputs as missing, exactly as in M4's history. This holds only if the day without a figure is proven from NSDL's own page and listed, with the reason, in a committed file. A coming day is listed beforehand only if the custodians have announced the holiday; it is never listed on a guess. All three inputs are missing together, or the job refuses. Nothing is filled, estimated or carried forward. Every other empty input is refused as before. The verdict report names the weeks concerned. This amendment was written after the code of the rehearsal was found to be stricter than M4. No forward outcome had been seen, and no calibration existed.

9. **NSDL not available (approved by the owner as drafted, 2026-12-25; built in fix/nsdl-gap).**
   - The refresh asks NSDL first, with the certificate checked, and uses no other site. If NSDL cannot be fetched by the day's final attempt, or once the next session's day has begun, the refresh goes on with the NSDL files already on disk and records NSDL as a lost source. A weekly decision whose FII figure is missing for this reason, or because NSDL had not yet published it by then, goes ahead. The model receives the three FII inputs as missing, as in M4's history. The week's block says "NSDL not available" or "not yet published", never "no figure", and the interim summary and the verdict report count such weeks. Nothing is filled, estimated or carried forward. The calibration never runs with an empty figure unless its day is listed under amendment 8. The fit may use a refresh with NSDL recorded as lost only if the NSDL files on disk reach its end date; holes in its history stay missing, as in M4. Every other source stays strict. This changes two sentences: section 4, "The job refuses if any input is stale or empty", and amendment 4, "Every other source stays strict".
