# Forward log go-live checklist: first entry Monday 4 January 2027

Status: **APPROVED by the owner on 2026-12-15**, with risk flag 1's fix approved (AF.6: FORWARD_PREREG §9 amendment 2; build task R24-6, target merged by 24 Dec). The fix stays blocked if the 2027 holiday list is not verified by Mon 28 Dec. Every command goes through `scripts/run_job.py` with an entry in `scripts/jobs.json`, which the owner commits. Signals only.
through `scripts/run_job.py` with an entry in `scripts/jobs.json`, which the owner commits. Signals only: nothing here places a trade.

## 0. What the code requires (read from `scripts/run_forward_log.py` and `vanta/forward_log.py` at 8663f5e)

- **First decision.** Entry Monday 2027-01-04 means the decision date is T = **Friday 2027-01-01**, the last session of its week.
  - This holds only if 1 Jan 2027 is a trading day; the 2027 holiday list decides.
  - The decision must be on file by **09:00 IST on Monday 2027-01-04** (FORWARD_PREREG section 4). Otherwise the week is MISSED for good.
- **Models.** `decide` loads the models of T's year, so the first decision needs the **2027 models** (fold for test year 2027: trained on 2022-2025).
  - `fit-models --year 2027` refuses until the session calendar reaches the first session of 2027 (`m4_training`, "the session calendar ends before 2027"). That calendar is built from the bhavcopy files only.
  - So, as the code stands, the earliest fit is after Friday 1 January's bhavcopy is ingested (daily job at 20:30 IST).
- **Calibration.** It is built once, never rebuilt, scored with the 2027 models, and covers 2026-01-02 to the last week before go-live: T = **2026-12-24**, because Friday 25 Dec is a holiday.
  - The 5-week rehearsal calibrate took 742 s, so the full year is about **2.2 h**.
  - Rehearsal 20261210_100422 timings: fit-models 82 s, decide about 3.5 min, peak working set 1.6 GB.
- **Go-live date.** `go-live --date D` is set once.
  - It is never earlier than today (IST) and at most 60 days ahead, and D must be a session.
  - `decide` refuses any T < D. For T = 2027-01-01, D must be 2027-01-01 or earlier, **so go-live must be recorded on or before Friday 1 January (IST)**.
  - FORWARD_PREREG section 4 orders the go **after** the models and the calibration file are in place.

### >>> RISK FLAG 1: RESOLVED BY THE OWNER'S AF.6 APPROVAL (2026-12-15), subject to R24-6 merging and the list being verified by 28 Dec
### (original text) as built, 4 January leaves about three hours on New Year's Day evening
The 2027 models can exist only after about 21:00 IST on Friday 1 Jan. The calibration takes about 2.2 h after that. The owner's go and `go-live --date 2027-01-01` must then land before 23:59 IST the same day.
- Any slip (late bhavcopy, a refresh retry at 22:30, a failed step, the owner unavailable that evening) pushes the first entry to **Monday 11 January** (T = 2027-01-08).
- **Proposed fix (needs the owner, as a pre-go-live amendment under FORWARD_PREREG section 9):**
  - A small reviewed change lets `fit-models` take the first session of 2027 from the committed, verified 2027 holiday list (`fl.extend_calendar`, the same function `decide` already uses) when the bhavcopy files do not yet reach 2027.
  - Training data is unchanged: years 2022-2025 with the same purge and embargo. Only the year boundary comes from the list.
  - Then the models can be fitted around 26-28 Dec and the calibration built once the 24 Dec week is on disk.
  - The owner's go and `go-live --date 2027-01-01` can then come calmly on 30-31 Dec.
  - The change ships with a test showing the fitted model hash equals a fit made after 1 Jan's file arrives. That proof waits until 1 Jan.
- **Fallback:** first entry Monday 11 January, everything else unchanged and no amendment.

### >>> RISK FLAG 2 (HIGH): the 2027 NSE holiday list
Everything above needs `docs/vanta/nse_holidays_2027.json` filled and verified: the daily refresh refuses a year without its list, `go-live`, `decide`, and the proposed fit fix.
- NSE published the 2026 list on **12 December 2025** (NSE/CMTR/71775). As of 2026-12-10 the 2027 circular was not out (decision log).
- **If it is not published by Monday 28 December, 4 January is not achievable**, and LEAD tells the owner that day.

### >>> RISK FLAG 2b: host approved (OWNER AE, 2026-12-15: exactly www.nseindia.in, certificate organisation check, warm-up on that host; in R26d). Holiday API checked on it 2026-12-15: 2026 dates only (20), so the 2027 list is NOT yet published.
### (original text) NSE's website and API moved to www.nseindia.in
`www.nseindia.com` (homepage and API) now answers 301 to `www.nseindia.in`.
- The holiday API, announcements, FII/DII and the corporate-actions scan all call www.nseindia.com.
- Under the owner's rule (only nseindia.com unless approved), they stop until the owner answers OWNER item AE.
- The daily holiday-list check can use only the archive hosts until then; circular PDFs are on nsearchives.nseindia.com, which still answers directly.
- **Until AE is answered, items 2, 4, 5 and 6 below are at risk.**

### >>> RISK FLAG 3 (MEDIUM): 1 January a holiday
If the 2027 list makes Friday 1 Jan a holiday, there is no 2027 session before Monday 4 Jan. T for that week would be 2026-12-31, a 2026 decision needing 2026 models, which the plan does not provide. The first entry is then Monday 11 January.

## 1. Checklist with dates

| # | Item | Owner of the step | Due | State on 2026-12-15 |
|---|---|---|---|---|
| 1 | **Trial run result** recorded: rehearsal 20261210_100422 passed 13/13 steps, determinism max diff 0.0, report in `data/processed/forward_log_rehearsal/20261210T100423/rehearsal_report.md` | LEAD | done | **DONE** |
| 2 | **2027 holiday list**: LEAD checks nsearchives.nseindia.com and NSE's holiday API **every day**. The day the circular appears: fill the JSON from the PDF (source line with circular number and date), run the mechanical checks, commit nothing, and **STOP for the owner's check**. After the owner's OK: commit | LEAD, then owner | appears by Mon 28 Dec at the latest (risk flag 2) | NOT PUBLISHED (last check 2026-12-10; daily checks from 2026-12-15) |
| 3 | **R26d merged** (corporate-actions circuit breaker) | DEV-A, TESTER, LEAD | Sun 20 Dec 18:00, else the owner disables that Sunday run | in progress |
| 4 | **Data current**: refresh rerun from 2026-12-10 with the history guard PASSING | LEAD | after R26d; target by Sun 20 Dec | waiting for R26d |
| 5 | **Daily refresh healthy**: the owner registers the two Windows tasks (OWNER item Z); then at least 5 consecutive daily runs pass with the guard | owner, then LEAD watches | tasks registered by Mon 21 Dec; 5 clean runs by Mon 28 Dec | not registered |
| 6 | **Weekly refresh healthy**: the Sunday 27 Dec 22:00 run completes with the guard passing (the dress rehearsal for 3 Jan) | scheduled task, LEAD checks Mon 28 Dec | Mon 28 Dec | the 13 Dec run failed (R26d) |
| 7 | **Forward-log job entries** in `scripts/jobs.json`: fit-models 2027, calibrate (--from 2026-01-02 --to 2026-12-24 --model-year 2027), mature-calibration, go-live, decide --auto, mature, verify-chain, write-head. LEAD adds them with the Edit tool; the owner commits. `decide` refuses while any file under `scripts/` is uncommitted | LEAD, owner | proposed Tue 22 Dec, committed by Thu 24 Dec | not started |
| 8 | **Risk flag 1 decision**: amendment (fit from the holiday list) or fallback 11 Jan | owner | Mon 21 Dec (leaves time to build, test and review the change) | **open: OWNER item to come** |
| 8a | If the amendment is approved: the change built tests first, TESTER review, LEAD security, merged | DEV-A | Mon 28 Dec | - |
| 9 | **2027 universe file** `data/processed/universe/2027.parquet` exists (built by the refresh chain once a 2027 row exists; with the amendment, LEAD confirms `decide` needs it only at T) | LEAD | Fri 1 Jan night | absent (by design) |
| 10 | **2027 models** fitted (`fit-models --year 2027`); hash recorded; hash file committed by the owner | LEAD, owner | with the amendment: Mon 28 Dec. Without it: Fri 1 Jan, about 21:15 IST | - |
| 11 | **Calibration file** built (2026-01-02 to 2026-12-24); hash recorded and committed; then `mature-calibration` | LEAD, owner | with the amendment: Tue 29 Dec, after the 24 Dec week is on disk. Without it: Fri 1 Jan, about 23:30 IST | - |
| 12 | **The owner's go** and `go-live --date 2027-01-01` (once, never backdated) | owner, then LEAD | with the amendment: Wed 30 or Thu 31 Dec. Without it: **Fri 1 Jan before 23:59 IST** | - |
| 13 | **First decision**: Friday 1 Jan data through the daily run (20:30, retry 22:30). `decide --date 2027-01-01` on Sat 2 Jan, after `verify-chain`. Refuses if prices after T are on disk, so it runs before Monday's data. `write-head`, and the owner commits and pushes the head file | LEAD, owner | Sat 2 Jan; hard deadline **Mon 4 Jan 09:00 IST** | - |
| 14 | Weekly thereafter: Friday data, decide on Saturday, the owner pushes the head on the weekend; `mature` and `recheck` weekly | LEAD, owner | every week | - |

**Straight after `go-live`:** run `write-head`, then commit `docs/vanta/forward_log_head.txt`. From the moment that file has content, a missing or emptied log raises an alert from the scheduled decision and its check, instead of reading as "before go-live".

## 2. What LEAD does every day until go-live
1. Checks for the 2027 holiday circular (nsearchives.nseindia.com circulars and NSE's holiday-master API). The result goes in the decision log, either way.
2. Reads the daily refresh state (`run_job.py status data_refresh_daily`, `data/processed/data_refresh_state.json`) and reports any failure to the owner the same evening.
3. Keeps this table current, and writes in OWNER.md any date that slips.

## 3. Hard rules (FORWARD_PREREG, unchanged)
- No week is filled late. A missed week stays MISSED.
- The calibration file is never rebuilt. A build error after the build means a new plan, not a rebuild.
- Models are never refitted. Their hashes are committed before the first decision.
- A code fix after go-live that would change any score or publication closes the log without a verdict.
