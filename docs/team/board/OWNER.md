# OWNER (only what the owner must decide or do; LEAD keeps this current)

## PAUSED BY OWNER 2026-12-16 (12:40). Waiting on you, newest first

> Any data-refresh FAILURE notice is written directly under the title line above this section, so it appears first.

1. **Restart.** When you restart, the first hour is pretraining fold 2015 (resume). The checklist is in `docs/team/HANDOVER.md`, "STOP OF 2026-12-16".
2. **Your 12:40 decisions are recorded as APPROVED, NOT YET ACTED ON.** They take effect on restart:
   - pretraining;
   - the NSE count clarification;
   - P3 reading (a);
   - the allowlist;
   - sec_names;
   - the niftyindices certificate;
   - the LLM_PREREG amendment.
3. **Already done before your pause reached me:**
   - **(i) Pretraining fold 2015** was launched at 12:35 and has been stopped cleanly at a checkpoint. It resumes with `run_job start` using `resume_args`; the run id is in HANDOVER.
   - **(ii) PRISM_PREREG A1.7** is written on branch `lead/prism-prereg-a17`, not main.
   - **(iii) `LYNX-team\bin\tab-settings.proposed.json`** is written, for you to copy.
   - **(iv) `tasks\SEC-NAMES.md`** brief is written. Nothing is built or fetched.
4. **Your copy actions:** `bin\tab-settings.proposed.json` over `bin\tab-settings.json`, when you want the allowlist.
5. **Calendar:**
   - the 2027 NSE holiday list is not yet published; the deadline is **Mon 28 Dec** (AF.6), and the 2027 fit is blocked without it;
   - forward go-live **4 Jan**;
   - product track by **5 Jan**;
   - N1 cut-off **10 Jan**.
6. **Still open from before:** AK and AL are answered at 12:40. Labelling 500 items was due **Fri 18 Dec**, and the split is committed before any model sees a label.
7. **Windows tasks keep running while paused (checked, unchanged):**
   - daily refresh 20:30, retry 22:30 (first run tonight);
   - weekly Sunday 22:00.


## MORNING REPORT, 2026-12-16 (overnight run from 22:30, then continuous mode; written 11:15 IST)

### Merged to main (local, never pushed; main = 1a0be4c)

| Row | Merge commit | CI-equivalent (passed / skipped) |
|---|---|---|
| R26d: corporate-actions circuit breaker, the .in host, the certificate check | bcca079 | 881 / 8 |
| R27-P1: PRISM data pipeline | fa11f2b | 912 / 8 |
| R24-6: the 2027 fit takes its first session from the verified holiday list | e1072d7 | 929 / 8 (run together with K2) |
| K2: KG edges same_sector and corr_knn | 2f2124b | 929 / 8 |
| L1: LLM extraction harness, synthetic only | d10551f | 931 / 8 |
| L2: LLM evaluation; L3: QLoRA pipeline, synthetic only | 13f153b, 1a0be4c | 931 / 8; the L suites gave 265 passed and 3 pinned xfails |

- Every merge had TESTER APPROVED and LEAD security CLEAR. L1, L2, L3 and K2 were also VERIFIER APPROVED.
- The CI-equivalent run uses Python 3.12 with base.txt only. It now collects 939 tests and none fail.

### Data refresh from 2026-12-10

- Run 20261215_224000 SUCCEEDED in 62 min.
- **History guard PASSED** ("history unchanged, 4 allowed").
- Data are current to 2026-12-15 (announcements to 12-14).
- Your daily tasks are registered (item Z). The first scheduled run is tonight at 20:30, and I report it tomorrow.

### PRISM smoke run

P2 code at ec47e31; job prism_smoke, run 20261216_102012.
- 300 steps at batch 512, with no out-of-memory retry.
- **1,413 windows/s.**
- Peak memory **1,860 MiB allocated, 2,052 MiB reserved**, against the 3.2 GB cap.
- Loss fell from 1.37 to 1.03.
- Logged to the job log and to MLflow (PRISM_DIR/mlruns).

### Pretraining readiness against your 11:05 conditions: NOT YET (two items open)

**(a) Open.** P2 must merge first.
- Round 3 (3ad239d) is done: a real fold now fails loudly on out-of-memory and never changes its batch.
- Round 4 is still needed, and DEV-B is on it now:
  - the CI skip bookkeeping: every test passes, but the count check fails on a whole-file torch skip;
  - your condition (c): a checkpoint at least every 30 min by the clock, throughput logged every 15 min, and a watchdog that checkpoints and exits when the 60-minute mean falls under 848 windows/s.

**(b) Needs you: one line in .env.** Add `SIGNALFORGE_OHLCV_DIR=C:\Users\chris\PycharmProjects\SFP\data\raw\ohlcv` (803 files are there). I do not edit .env.

**(b) Corpus counts.** I counted with that path set for one command only:

| Corpus | Series | Rows | Windows |
|---|---|---|---|
| NSE | 3,132 | 7,940,092 | 1,218,852 |
| US | 803 | 3,908,480 | 742,149 |
| Indices | 37 | 103,426 | 16,353 |

- US and index windows match PRISM_PREREG exactly, and the rows reconcile.
- NSE windows are 15% below the §2 table. That gap is exactly the frozen 30-day gap rule (§1.2), which the table did not apply and described as "slightly lower":
  - the table's own formula gives 1,438,838 windows;
  - applying the gap rule gives 1,220,071;
  - P1 counts 1,218,852.
- First fold: 849,522 eligible windows, about 1.7 h for 10 epochs. The full pre-registered schedule is about 15 h at the smoke speed.

**(c)** Ready once round 4 merges. I add the job entry myself; the run is detached and resumable.

### Blocked on you

- **The .env line above** (pretraining condition b).
- **Commit the job allowlist file.** It holds two edits of mine, both uncommitted: data_refresh `--start 2026-12-10`, and the new `prism_smoke` entry.
- **AH:** the permission allowlist draft at LYNX-team\ALLOWLIST_DRAFT.md. Nothing is applied.
- **AK, company names:** may a developer build the new dataset data/raw/sec_names from the daily sec_list files since 2019 (about 1,730 requests to nsearchives)? The announcement names are today's names stamped onto the whole history. Coverage of the current name is 99.6% of the universe since 2015.
- **AL, the niftyindices certificate:** it names "National Stock Exchange of India Ltd.", not "NSE Indices Limited". Do you accept that exact string for that host only? Until you rule, N1 only lists niftyindices documents.
- **2027 holiday list:** still not published (checked on www.nseindia.in at 22:29 and at 08:53). The AF.6 deadline is Mon 28 Dec.
- **Later:** VERIFIER asks for an LLM_PREREG amendment with the prompt templates and the real token counts before the first real extraction run.

### Decisions I took (logged; you can overrule any of them)

- N1: reverse reconstruction from today's index lists (AI).
- K1: an explicit start date taken from a dated document counts from that date.
- The sector map is reviewed and frozen, with 7 industries moved.
- One edge schema across the edge types, with ISIN columns.
- corr_knn now excludes same-sector pairs, as A1.2 requires (AJ). My K2 brief had missed it; no run had used those edges.
- Packages installed under your approvals, each pip-audit clean:
  - pypdf 7.4.0;
  - webauthn 3.0.1, which also brings cbor2 and pyOpenSSL (cryptography unchanged);
  - mlflow-skinny 3.18.1, installed last night.

### Team now (continuous mode)

- **DEV-A:** R23-2c passkeys (brief written). R23-2b is READY and with TESTER. Then P-EXPORT.
- **DEV-B:** P2 round 4, then N1 (unblocked by your superseding rule), then K2b and K2c, then R27-P3.
- **TESTER:** K2b, R23-2b (with the security report), N1, K3.
- **VERIFIER:** restarted on K1 round 2, then K2b and K3.
- **LEAD next:**
  - merge K1, after VERIFIER's re-check and my real-data check;
  - then K2b with the K2 follow-up, then P2;
  - launch pretraining once (a) and (b) hold.

---

## AG. ANSWERED (2026-12-15: N1 approved, low priority; seven indices from 2015; NSE index-change announcements on the approved hosts, each row with its source; automatic check of the exact member count on every date, failing dates listed and never patched; cut-off 2027-01-10, then the R-GAT ships with three edge types; recorded in KG_DESIGN) - original text follows
- `data/constituents/` is empty. v6 L563 says these were to be assembled by hand from NSE's index-change announcements; that was never done, because Stage 5 used turnover instead.
- **N1 proposal:**
  - a dated table (index, symbol, ISIN, effective date, add or remove, source URL, verbatim quote), each row verified by a second person;
  - only for the Nifty-family indices the edge uses (proposed: Nifty 50, Next 50, 100, 200, 500, Midcap 150, Smallcap 250);
  - taken from www.nseindia.in (approved). niftyindices.com would need your separate approval.
- Until it exists, the R-GAT runs with three edge types (your A1.2a).
- **Question:** approve N1, and which indices? Recommendation: yes, the seven above, from 2015 on, to match the backfill.

## AF. ANSWERED (2026-12-15: all approved, with your changes, in 73f7aa4: LLM adjudication rule and backfill cap (188,022 items, about 17-52 GPU h est.); KG approved, GAP-2 checked (data/constituents empty, v6 L563 says hand-assembled from NSE index-change announcements; N1 proposed below); A1 is PRISM_PREREG section 8 with the three-edge declaration; AF.6 is FORWARD_PREREG amendment 2, build task R24-6, target 24 Dec) - original text follows
1. `docs/llm/LLM_PREREG.md` (d7094de, updated with your r = 8, seq 512, MLflow and labelling plan). It contains proposals O-1 to O-6. Key ones:
   - O-1: the fallback is decided by resources only;
   - O-4: the split puts all 50 double items in the locked test;
   - O-5: macro-F1 only over classes with at least 5 test items, plus a bootstrap CI, because 100 items is small;
   - O-6: a category pre-filter, allowed only if it keeps at least 98% of the labelled events.

   **The backfill is 829,436 universe announcements, about 77-230 GPU hours (estimate, not measured).**
2. `docs/kg/KG_DESIGN.md`:
   - GAP-1: sector history comes from the announcements' INDUSTRY field, the only dated source on disk.
   - **GAP-2: index-membership history is NOT on disk** (your K1 says "from data on disk"). The edge stays absent until a separate data row collects dated constituent changes. Approve row N1 for that?
   - GAP-3: supplier and customer edges will be sparse, because the announcements are subject lines.
3. `docs/kg/PROMOTER_GROUPS_TEMPLATE.csv` plus its guide.
4. `docs/vanta/PRISM_PREREG_A1_PROPOSED.md` (b3f5970): the head, the R-GAT, seeds, evaluation and kill rules.
   - The encoder is frozen; labels are exactly M4's; regime gating is left out of A1.
   - index_comembership runs as absent (GAP-2).
   - New kill rule 5 (validation futility).
5. `docs/contracts/SNAPSHOT_CONTRACT.md` (b3f5970): v2 with the disclaimer in the file and an Ed25519 signature plus key id. The API still serves v1 until a reviewed task moves it.
6. `docs/vanta/FORWARD_GOLIVE.md` (08e01dd): **risk flag 1 needs your decision by Mon 21 Dec.**
   - As built, 4 Jan only works if the 2027 models, the calibration (about 2.2 h) and your go all happen on the evening of Fri 1 Jan before 23:59 IST.
   - Recommended: a small pre-go-live amendment so fit-models takes the first 2027 session from the verified 2027 holiday list. Then everything is ready by 30-31 Dec.
   - The fallback is a first entry on Mon 11 Jan.
- Also numbers: `docs/report/NUMBERS.md` (b3f5970), compiled from the logs, for your report and paper (no new runs).

## AE. ANSWERED (2026-12-15: exactly www.nseindia.in approved, with a certificate check (organisation 'National Stock Exchange of India Ltd.', seen today, DigiCert, valid to 2027-04-17) and the warm-up on that host; written into R26d. Today's holiday check on it: 2026 dates only, so the 2027 list is NOT published) - original text follows
- Checked today, 2026-12-15. `https://www.nseindia.com/` and `https://www.nseindia.com/api/...` both answer **301 Moved Permanently** to the same path on `https://www.nseindia.in/`. The archive hosts (`nsearchives.nseindia.com`, `archives.nseindia.com`) do not redirect, so bhavcopy and the other file archives are unaffected.
- That matches Sunday's log: the first failures at 23:06 were already on www.nseindia.in, so the move probably started that night.
- **33 places in our code** call `https://www.nseindia.com/...`: the corporate-actions scan, announcements, FII/DII, the holiday API and others. Today they would silently follow the redirect. Under your AD.1 rule (R26d) they will all **refuse**. From then on the weekly corporate-actions scan, announcements, FII/DII and the daily holiday-list check stop working until you approve the new domain.
- I did not fetch anything from www.nseindia.in; it is not approved.

**Question:** do you approve `www.nseindia.in` as the one additional allowed host (exact host name; no wildcard, no other domain)?
- **Recommendation: yes.** The redirect comes from NSE's own nseindia.com. The archives stay on nseindia.com.
- R26d keeps one constant, `ALLOWED_HOSTS`. With your yes it holds both hosts, and every other redirect is still refused. Without it, the weekly scan stops cleanly with a clear "redirect to www.nseindia.in refused" error.
- Later, in a separate task after R26d: switch the 33 call sites to the new host directly (no redirect hop).

## AD. ANSWERED (2026-12-15: AD.1 yes, refuse cross-domain redirects; only www.nseindia.com is allowed unless you approve another domain. AD.2 no rotation; keep the full weekly scan with the breaker and halved requests. If R26d is not merged by Sun 2026-12-20 18:00, LEAD tells you and you disable that one Sunday run): two choices behind your order 1 (R26d, corporate-actions circuit breaker)
What the logs show for run 20261213_220001 (`logs/corporate_actions_refresh_20261213_220143.log`):
- The first 1,599 of 3,132 symbols were ok.
- At 23:06 the first failures were SSLEOFError, but on host **www.nseindia.in**. Our URL is www.nseindia.com, so requests had followed a redirect to another domain.
- Then "unreachable host", then **DNS failures for www.nseindia.com on every request (11,441 lines) until the 4 h kill**.
- So most of it looks like a local network or DNS outage rather than NSE refusing us. DNS resolves normally today.
- R26d stops the scan cleanly in under about 25 min in either case.

1. **Redirects to another host.** R26d refuses them; it does not follow www.nseindia.com to www.nseindia.in or anywhere else. Recommendation: keep it so. A silent move to a different domain is exactly what a data pipeline should stop on. If NSE really moves, you approve the new host explicitly.
2. **"A third of the symbols per week".** I did NOT put this in R26d. Today every symbol in the weekly scan uses one refresh-from date. With rotation, a symbol would go up to 3 weeks unchecked. An action that is announced and goes ex inside that gap, and that the daily announcement trigger misses, would then be skipped by the "dated before refresh-from" rule and lost silently.
   - Instead, R26d reuses one NSE session per worker. That removes the homepage request made before every symbol, which halves the scan's requests (about 6,264 to about 3,132). The breaker bounds a bad night.
   - Recommendation: no rotation for now. If you still want it, I will brief it with a per-symbol "last checked" date so nothing can be skipped.

Timing: the Sunday task fires again 2026-12-20 22:00. I aim to have R26d merged before then. If it is not, I will tell you, so you can disable that one run.

**2026-12-10 23:40, STOPPED FOR THE WEEK (owner).** All roles stopped; nothing uncommitted. Resume next week: see docs/team/HANDOVER.md. Open for you: none blocking. Optional: register the two Windows tasks (item Z step 4); the weekly task is re-enabled.
<!-- data_refresh_daily 2026-12-10 -->
### Data refresh failed for 2026-12-10 (2026-12-10 20:37 IST)
- day: 2026-12-10
- failed step: calendar
- exit code 2
- will retry at 22:30
- last log lines:
    the NSE holiday list C:\Users\chris\PycharmProjects\LYNX_V1\docs\vanta\nse_holidays_2026.json is missing; commit it from the official circular first (nothing was written)
- resolved 23:01
<!-- data_refresh_daily 2026-12-10 end -->

2026-12-09 17:30, LEAD: R20-16 is merged (6f72632) and the guard PASSED on real data after it (run 20261209_153955, exit 0). You may now re-enable "LYNX data refresh" (Sunday 22:00); your job-list commit 2f6cff2 carries --start 2026-12-07. "LYNX paper log" stays disabled. cryptography 51.0.1 installed and pinned (47f2391; pip-audit: no known vulnerabilities). NSE has NOT published its 2027 holiday list yet (NSE's own holiday API returns only 2026): the 2027 file stays TO FILL; nothing guessed. Trial run: DEV-A builds a small rehearsal driver (R24-2) first, because the command line runs on the real clock and every past week would be MISSED.

R23-0 security standard amended to your review and committed on row23/security-standard (7ab0ff6). R23-0a (G1, G2) is built and security CLEAR, waiting for TESTER.

Forward log R24-1 MERGED (889cc52), built and not run. Before your go (information, nothing to decide now):
- The official NSE 2027 trading-holiday list goes into docs/vanta/nse_holidays_2027.json. LEAD fills it from NSE's circular, and a second person (you) checks it: a missing holiday makes a deadline a day early, and that MISSED week is permanent. The log refuses to run until it is filled.
- Record go-live only once the price files reach 2027 (otherwise a 2026 holiday list is needed too). A 2028 list is needed by 2027-12-18.
- The job list must be committed before any scheduled run: the log refuses while any file under scripts/ has uncommitted changes.
- A rehearsal on real data, then the models and the calibration file are built and hashed, then your go.

## AC. DONE (2026-12-10: you confirmed it; mechanical check CHECK 1 and CHECK 2 PASS; committed f9ab364; tonight's daily run restarted 22:26 as the final attempt, run 20261210_222602): check the 2026 NSE holiday list I filled from NSE's circulars
**What happened (the notice at the top of this file):**
- The first real daily run (20:37, run 20261210_203717) REFUSED at its first step after 1 second, and wrote nothing.
- The cause: there is no committed `docs/vanta/nse_holidays_2026.json`. The daily path needs the current year's list to decide whether today is a trading day. Until now only the forward log's 2027 list existed, because the forward log reads 2026 sessions from the price files.
- Nobody caught this in R26: not my brief, not the tests, not the reviews. The refusal is the designed fail-closed behaviour (never guess a holiday), and the notice reached this file as designed.

**What I did, under your holiday rule (official circular only, then STOP for your check):**
- I downloaded the official PDFs from nsearchives.nseindia.com and wrote `docs/vanta/nse_holidays_2026.json`. It is **UNCOMMITTED**, and nothing will run with it before your check.
- Sources:
  - **NSE/CMTR/71775**, Circular Ref. No. 172/2025, dated **December 12, 2025**: "Trading holidays for the calendar year 2026" (Capital Market Segment). 15 weekday holidays: Jan 26, Mar 03, Mar 26, Mar 31, Apr 03, Apr 14, May 01, May 28, Jun 26, Sep 14, Oct 02, Oct 20, Nov 10, Nov 24, Dec 25. Muhurat Trading on **Sunday Nov 08, 2026** (entered as a special session).
  - **NSE/CMTR/72260**, Circular Ref. No. 07/2026, dated **January 12, 2026**: adds **Thursday Jan 15, 2026** (Maharashtra municipal elections), in partial modification of 71775.
- **Cross-check against our own price files:**
  - every 2026 weekday without a bhavcopy is on this list, and no listed holiday has a bhavcopy;
  - the data also holds a session on **Sunday Feb 01, 2026** (probably the Union Budget special session). Neither circular covers it, so I did NOT enter it. It is in the past and makes no difference to the daily run.
- Effect: the rest of December has 15 sessions (Dec 10-31, Christmas skipped).

**Your check:**
- Compare the file with the two PDFs (in my scratchpad folder `nse_circ_2026`, or on NSE's site).
- If it is right, say so. I commit it, then run tonight's day again with `run_job.py start data_refresh_daily --resume`, as the final attempt, and report the timing.
- The Windows tasks are not registered yet, so nothing retries by itself.

**2027:** NSE has not published its 2027 circular yet (checked tonight; only unofficial calendars exist). The 2027 file stays TO FILL, and from 2027-01-01 the daily run will refuse until it is filled and checked.

## AB. APPROVED (2026-12-10: R27-P0 PRISM_PREREG.md approved with D1-D6 as proposed; D6: Yahoo-sourced US data for local unlabelled pretraining only, never committed or redistributed, and before any commercial release A4 (remove the US corpus) decides whether it stays. Merged 1d4f7d2; status line records the approval. Also approved and queued: R26c incremental daily rebuild, target under 15 min, proved equal to a full rebuild): approve the PRISM pre-registration (R27-P0), with six decisions D1-D6
Read it: `C:\Users\chris\PycharmProjects\LYNX_V1-devB\docs\vanta\PRISM_PREREG.md` (branch r27/prism-prereg, head 347ae1a; 216 lines; section 0 lists D1-D6).
Reviews:
- TESTER APPROVED. Every corpus count, all 12 fold cutoffs, every v6 citation and the GPU arithmetic were re-run read-only and match.
- LEAD security CLEAR, after two design changes: normalisation from the visible patches only, and fully defined kill criteria.
On your approval I merge it into main with Status APPROVED and your answers written in, and DEV-B starts P1 (data pipeline and leakage tests, no training).

What it freezes:
- **Design:** your design (6 layers, d_model 256, 8 heads, 5-day patches, 40% masked, MSE on masked patches, 250-day windows, stride 5, per-fold split with embargo, WFP with 20% replay, N14). The remaining settings are fixed once with a reason (AdamW, lr 3e-4 then 1e-4, batch 512, 10 epochs for the first fold and 5 for later ones, fp16, seed 0, no early stopping).
- **Corpus:**
  - NSE: 3,132 adjusted series, 1994-2026.
  - SignalForge US: 803 tickers, 2004-2026.
  - 37 NSE indices.
- **Folds:** M4's test years 2015-2025, each encoder cut off 60 sessions before its test year starts. Replay is drawn only from older windows. Lineage is a hash-chained manifest that a verifier walks.
- **Evaluation:** B1/M4 is the bar, under the same gate and criteria. History is labelled "heavily reused period, not confirmatory", and the forward log is the deciding test.
- **Kill criteria:** four, fixed before any result.
- **GPU budget:** about 2.1 GB at batch 512; about 22-53 h in total; never while a data job runs and never 20:30-23:00.

Your six decisions (the recommendation is in brackets):
- **D1.** Which encoder the 2027 fold uses. [The 2026-cutoff checkpoint (2025-10-06), so the 2026 calibration weeks stay unseen. This matches B1, whose 2027 models also take no 2026 data (FORWARD_PREREG §3). The alternative, a 2027 cutoff, would be looser.]
- **D2.** The 2,390 NSE symbols with no adjusted-price file. [Leave them out: an unadjusted split could sit inside a window.]
- **D3.** Index series. [The fixed list of 37 in §2.]
- **D4.** The A18 "material loss" threshold. [Held-out loss more than 2% worse, or (once the supervised head is registered) rank IC lower by more than 0.005. A judgement call.]
- **D5.** PRISM's own forward log. [Yes, separate from B1's, under the same rules; built only after its own plan and your approval.]
- **D6.** The SignalForge US data: Yahoo Finance via yfinance; terms are personal use and no redistribution; mixed adjustment. [Use it unlabelled, local only, never committed. Your call on the terms for a capstone.]

## AA. ANSWERED (2026-12-10: yes to py_webauthn, current stable, pinned, pip-audit clean: R23-2c follows R23-2b; yes to MLflow for P2, pinned, pip-audit clean, file store, UI on 127.0.0.1 only. Labeling guide '(proposed)' items approved): two package questions for the new work
1. **Passkeys (R23-2c) need a WebAuthn library. May DEV-A add `webauthn` (py_webauthn, Duo Labs, BSD-3-Clause), pinned and pip-audited, app only?** Recommendation: yes. It is the most used Python WebAuthn server library, and writing WebAuthn verification by hand is a classic source of security bugs. Alternative: `fido2` (Yubico, BSD-2-Clause). R23-2a (unified scrubber switched on) and R23-2b (rate limits; the `redis` client is already listed in requirements/serve.txt and only gets pinned) go ahead meanwhile.
2. **MLflow for PRISM P2.** `mlflow` is listed in requirements/serve.txt but not installed. It is a large package with many dependencies. When P2 comes, may DEV-B install and pin it? A local file store under mlruns/ in .gitignore, no tracking server. If you prefer, P2 can log to the job log plus a CSV only. Not needed before your P0 approval.

**Information:** your new work has started.
- DEV-B (restarted) has R27-P0: the PRISM pre-registration, docs/vanta/PRISM_PREREG.md, then STOP for your approval. After that comes R27-L0, the labeling guide and tool.
- Corpus finding: the SignalForge US data IS on this machine, at C:\Users\chris\PycharmProjects\SFP\data\raw\ohlcv\ (about 800 per-ticker CSVs, matching v6's "~800 tickers"). DEV-B reads it only, and P1 will reach it through a config/.env path.
- GPU confirmed: RTX 3050 Ti Laptop GPU, 4 GB; torch 2.14.0+cu126 with CUDA available.
- DEV-A has R23-2a now. (R23-1b was already merged as bc49dfd earlier today.)
- Note: your row calls the PRISM track "R27-P". The security standard also uses "R27" for production readiness, where Alembic waits, so I keep them apart as R27-P (PRISM) and R27 (production).

## Z. MOSTLY DONE (2026-12-10 17:45: job list committed d2b71cd and pushed; LYNX_OWNER_FILE in .env; weekly "LYNX data refresh" re-enabled. Left for you: register the two Windows tasks after LEAD reports tonight's timing run. Your follow-up R26b (sub-division spellings; a 60 s per-request deadline, retries, progress every 100 symbols and a stall watchdog for the corporate-actions scan) went to DEV-A, target merged before Sunday 22:00): R26 is merged (b75cdb7); four steps for the daily schedule
1. **Commit the job list.** I added `data_refresh_daily` with the Edit tool. At 20:30 it runs the daily update; `start --resume` at 22:30 is the final attempt.
   The same uncommitted change also raises the weekly `data_refresh` step limit from 2 h to 4 h (`--step-timeout-hours 4`, job max 3 h to 6 h). Why: this afternoon's catch-up (14:51-16:53) got all ten sources in (prices now to 2026-12-09), but the full corporate-action scan, 3,132 NSE requests, hit the 2-hour limit and was stopped. It took 74 minutes on 12-08. So the rebuild steps after it did not run, and processed data is still as of 12-07. Nothing was deleted or damaged. Tonight's daily run rebuilds everything downstream, so this does not block it, but the Sunday safety-net run needs the headroom.
2. **Add one line to .env:** `LYNX_OWNER_FILE=C:\Users\chris\PycharmProjects\LYNX-team\OWNER.md`. Failure notices then appear at the top of this file. Without it they go to logs/data_refresh_daily_FAILED.md.
3. **Re-enable the weekly "LYNX data refresh" task (Sunday 22:00). It is still DISABLED.** The daily run fetches only its own day, so the Sunday run is what fills a day the daily run missed and runs the full corporate-action scan (your safety net).
4. **The Windows tasks.** XML files are in LYNX-team\schtasks\. `schtasks` has no switch for "wake the computer" or "run on battery", so those settings are in the XML. There are two tasks, because one task's triggers all run the same command and the 22:30 retry needs `--resume`. Register them after I report the timing run:
   ```
   schtasks /create /tn "LYNX daily refresh" /xml "C:\Users\chris\PycharmProjects\LYNX-team\schtasks\lynx_daily_refresh.xml"
   schtasks /create /tn "LYNX daily refresh retry" /xml "C:\Users\chris\PycharmProjects\LYNX-team\schtasks\lynx_daily_refresh_retry.xml"
   schtasks /query /tn "LYNX daily refresh" /v /fo list
   schtasks /query /tn "LYNX daily refresh retry" /v /fo list
   ```
   In the query output, check:
   - Status: Ready.
   - Next Run Time: the coming weekday at 20:30 (retry: 22:30).
   - Task To Run: `...python.exe scripts\run_job.py start data_refresh_daily` (the retry adds ` --resume`).
   - Power Management: neither "Stop On Battery Mode" nor "No Start On Batteries" is listed.

   `schtasks /query` does not show wake-to-run. Confirm it in PowerShell with `(Get-ScheduledTask -TaskName 'LYNX daily refresh*').Settings | Select-Object WakeToRun, DisallowStartIfOnBatteries, StopIfGoingOnBatteries`. It must show True, False, False for both tasks.

   The settings mirror your weekly task: your account, runs only while you are logged on, normal privileges, Mon-Fri. "Start when available" is OFF on purpose: a missed 20:30 run must not start the next morning and target the wrong day. The 22:30 retry and the Sunday run cover a missed day.
- Timing run: I started the weekly catch-up at 14:51 to fill 12-08 and 12-09 (the last weekly run covered up to 12-07). Once today's NSE files are out (from about 20:30), I run the daily job once by hand for 2026-12-10 and report its wall time against your 30-minute target.
- Optional (TESTER's note): only the hyphen spelling "sub-division" matches; "sub division" and "subdivision" do not. Say if you want them added.
- From 2027-01-01 the daily run refuses until the NSE 2027 holiday list is filled and checked. NSE has still not published it.

## Y. ANSWERED (2026-12-10: Y1 yes, ten ingesters; Y2 widened: a case-insensitive term match over subject and category for split, sub-division, bonus, consolidation, face value, rights issue, demerger, scheme of arrangement, amalgamation/merger, capital reduction, record date; buybacks out; the Sunday full scan stays. Count on 2026-10-01 to 12-07: 583 announcements selected vs 507 before. R26 merges after DEV-A's change and TESTER's re-check): two R26 answers, plus the trial run result
**Trial run PASSED (run 20261210_100422, 10:04-10:39): all 13 steps exited 0 on real data.**
- 2026 models fitted twice (82 s and 83 s), predictions identical (fingerprint b898275d..., max difference 0.0).
- Calibration on January 2026: 12.4 minutes, peak 1.55 GB.
- Four September decisions: 3.3 to 3.7 minutes each, peak 1.5 GB, including the week across the 2026-09-14 holiday.
- Maturing, recheck, interim and the chain check all passed.
- Full report: data/processed/forward_log_rehearsal/20261210T100423/rehearsal_report.md
- What it showed:
  - The ungated arm published 10 names per run.
  - The three gated arms published nothing in four weeks. Nothing abstained and no fallbacks fired, but the smallest p-value (0.0077) never reached the publication bar (about 0.0017 for ~180 names at q = 0.30). This is the same picture as M4's NO-GO, and it is what the pre-registered test exists to measure, not a fault.
  - My mistake: I merged R23-1b into main during the run, so decision 4 records a different code commit from decisions 1-3. The decision code did not change, and the log correctly shows the commit. New rule: no merge to main while a forward-log job runs.
- **For go-live timing:** after the 2027-01-03 refresh, the 2027 models take about 3 minutes (twice, to check reproducibility) and the calibration about 12 minutes per month of weeks. Each week's decision takes about 3.5 minutes.
**R26: your two answers, needed before the merge:**
1. **The ten ingesters.** There are ten, not nine: announcements is the tenth and feeds the corporate-action step. OK?
2. **Which announcement subjects trigger a corporate-action refresh.** Proposed, from a survey of 31,985 real announcements, 2026-10-01 to 2026-12-07:
   - Dividend, Record Date, Revised Record date, Bonus, Stock split, Rights Issue, Demerger, Scheme of Arrangement, Amalgamation/Merger;
   - that is 507 rows, 1.6% of all announcements: median 4 symbols a day, max 34;
   - excluded: buybacks (47 rows; they do not change past prices);
   - no free-text matching.
   Announcements published after 20:30, and weekend announcements, are caught by the Sunday full scan.
R26 status: DEV-A built it, and my security review asked for two fixes (a crash must also write the failure notice; separate checkpoints for the daily and weekly runs). TESTER reviews after that.

## X. INFORMATION (2026-12-10): R26 daily data update queued as you wrote it (tasks/R26.md); DEV-A started after R23-1b merged (bc49dfd)
- Two readings I chose, say if you want otherwise:
  - (1) You wrote "nine ingesters". The weekly refresh has ten, counting announcements, and the daily corporate-action step needs announcements, so all ten run. DEV-A reports the count to confirm.
  - (2) Corporate-action symbols come from that day's ingested NSE announcements whose subject is a corporate action (split, bonus, rights, dividend, consolidation, scheme or demerger). DEV-A proposes the exact filter from real files, and I confirm it before merge. A symbol whose action changed gets its full adjusted history rebuilt; a split rewrites the whole series.
- The failure notice goes to this file through a path in .env (`LYNX_OWNER_FILE`, no default). After the merge you add that one line. Without it the notice goes to logs/data_refresh_daily_FAILED.md.
- From 2027-01-01 the daily run refuses until the NSE 2027 holiday list is filled and checked. It never guesses a holiday.
- After the merge: I add `data_refresh_daily` to the job list (you commit it), measure a real run against the 30-minute target, then give you the schtasks commands.

## W. INFORMATION (2026-12-10 09:05): the trial run stopped at its first decision; a rehearsal-only fix is queued (R24-5), nothing for you to do
- Steps 1-5 passed on real data: the 2026 models were fitted twice (about 3 and 4 minutes) with identical predictions (fingerprint b898275d..., max difference 0.0); calibration of January 2026 (14 minutes, peak 1.6 GB); maturing; go-live.
- Step 6, decide 2026-09-04, was refused by the live look-ahead guard: "prices after T are on disk (last price date 2026-12-07)". The guard is correct for the live log. The rehearsal decides past weeks with today's files on disk, so it must hide later prices from that one check. The R24-2 tests used a fake whose data ended with the weeks, so they could not see this (my brief's gap again).
- Fix R24-5 changes only the rehearsal driver; the live code is untouched. DEV-A also checks the later steps for any similar check before the rerun. The rerun uses the same committed job entry, so no new commit from you is needed.

## V. ANSWERED (2026-12-10: yes, current stable 2.x, pinned, pip-audit clean, app only; Alembic goes to R27 later. Brief tasks/R23-1b.md sent to DEV-A): may DEV-A add SQLAlchemy for R23-1b, the user store?
R23-1b keeps app users, their encrypted personal fields (R23-1a) and retirement records in Postgres. APP-1 named SQLAlchemy as the database layer, and in item Q I said I would ask separately.
Plan if you say yes:
- the current stable SQLAlchemy 2.x, pinned in requirements/serve.txt and the lockfile, with pip-audit run on it;
- the existing psycopg2 as its driver, so no second driver;
- no migration tool yet. Tables are created by an explicit, tested script, and Alembic would be a separate question if needed later.
Nothing in the decision path uses it; it serves the app only. Until you answer, DEV-A has no queued task.

## U. DONE (2026-12-10: committed c6a5fce and pushed; trial run 20261210_083750 started 08:37 at 5.0 GB free, passed its preflight): commit the job list again, so the trial run uses the 2026 models
The trial run started at 05:15 (after R25-4 was merged as 97b90b3 and the FORWARD_PREREG amendment was committed as 562095f). It stopped at its first step after 0.1 s: "the session calendar ends before 2027". Nothing was fitted and nothing was written except its report folder.
Why:
- The 2027 models are M4's fold for test year 2027. The fold's boundaries come from the real session calendar, which comes from the price files, and the code does not extrapolate.
- So the 2027 models cannot be fitted until the first 2027 trading session is in the price data, after the data refresh of Sunday 2027-01-03.
- A decision also loads its own year's models. A rehearsal of September 2026 weeks with 2027 models would have failed at the decision step anyway.
- The brief (mine) and the tests (synthetic only) missed this.
Fix: the rehearsal driver already has `--model-year`. I changed the `forward_log_rehearsal` entry with the Edit tool to `["--check-determinism", "--model-year", "2026"]` and updated its description. The rehearsal now fits the 2026 models twice (same code path, real data), calibrates January 2026 with them, decides four Sept-Oct 2026 weeks, matures and verifies. Nothing else changes: same folder rule, 6 hours, RAM gate 3 GB, deletes nothing.
Committing the entry is your OK; I start it after you commit.
What this means for go-live (your plan already put the calibration in early January):
- After the 2027-01-03 refresh: fit the 2027 models (the rehearsal measures how long this takes), record their hashes, build the calibration file through the last week before go-live, commit the hashes.
- Then your go.
- The first week that can be decided is 2027-01-08 (deadline 09:00 IST on the next session, Monday 2027-01-11 unless the 2027 list makes it a holiday).
- The NSE 2027 holiday list must be filled and checked before that. NSE has not published it yet.

## T. DONE (2026-12-10: merged 97b90b3 after TESTER's review of round 3; pre-go-live amendment committed 562095f; history check 0 differences over 114 logs, 12.4M calls. Earlier: approved; merges after TESTER's review, plus a pre-go-live amendment in FORWARD_PREREG.md committed before the trial run): may we fix how the gate computes its effective sample size? (R25-4)
The gate falls back to age-only weights when the effective sample size (ESS) is below 200, and arm b abstains on the same test. When every calibration weight is equal (a subset drawn from one matured week), the true ESS is exactly the row count. With exactly 200 such rows, today's floating-point formula gives 199.99999999999991 for some weight values and 200.00000000000003 for others (44% below, 44% above, 12% exact over 20,000 values), so the decision depends on the last bits of the weight, which can differ by processor. By the rule's meaning, 200 rows are not below a floor of 200.
History: I scanned every decision week of M4 at h = 5, 20 and 60 (108,780 decisions per arm each): equal-weight subsets occur, but never with exactly 200 rows (the largest was 197), and no ESS was ever within 1e-9 of 200. No recorded M2/M4 result changes. The fix computes ESS exactly (weights scaled by their maximum, sums correctly rounded); the floor and the strict test are unchanged. It touches the frozen gate code the forward log uses, so I ask you; the log is not live, so nothing closes. DEV-A has built it (369d7af, my security review CLEAR). I have already rerun the history check with the fix: every M4 decision at h = 5, 20 and 60 (108,780 per arm each) is unchanged, and published counts are identical. It merges after TESTER's review, on your yes.

## S. DONE (2026-12-10: job list committed d69ff5e and pushed; GitHub CI run 48428155179 on d69ff5e is GREEN, 880 passed, 7 skipped): commit the job list to approve the forward-log trial run
I added one job, `forward_log_rehearsal` (R24-2, merged 46365b0), to the job list with the Edit tool; the uncommitted change is yours to review and commit. It fits the 2027 models twice to check the fit is reproducible (by predictions, since CatBoost's model files differ byte-for-byte), calibrates January 2026, decides four Sept-Oct 2026 weeks on a fixed clock, matures and verifies, all inside a new folder data/processed/forward_log_rehearsal/<timestamp> (never the real log). It is not resumable, so standing orders need your OK; committing the entry is that OK. Up to 6 hours; RAM gate 3 GB; deletes nothing. I start it only after R24-3 (a wider probe for the reproducibility check) is merged.
Also: two untracked leftovers you may delete by hand if you like (the teammates' own delete commands were denied, and I will not delete on their behalf): DEV-A's worktree tests/_round2_never_written*/ and TESTER's worktree catboost_info/.

## R. DONE (2026-12-10 08:36, LEAD on your instruction: passwords changed inside Postgres (ALTER USER) and Neo4j (ALTER CURRENT USER) from your _NEW values; .env updated (POSTGRES_PASSWORD, NEO4J_USER, NEO4J_PASSWORD, DATABASE_URL; _NEW lines removed); `docker compose up -d --force-recreate`, no -v, all 3 volumes kept; proof 17/17 PASS; 5433/6379/7474/7687 listen on 127.0.0.1 only; indicators table intact, 6,977,101 rows / 2,320 symbols; no password printed or logged): restart the databases on localhost with your own passwords
Postgres and Neo4j store the password in their data volume at first start and IGNORE later `.env` changes. So the password must be changed INSIDE each running service first. Editing `.env` alone would leave the old `lynx_dev_only` working and break LYNX's own connection.
Today `.env` holds only `DATABASE_URL` and `POSTGRES_HOST_PORT`, and the Docker engine is stopped.

Choose three new passwords, one each for Postgres, Redis and Neo4j. Use letters and digits only, 24 or more characters: then nothing needs escaping in `DATABASE_URL`. Do not type them into a chat or a command line. Type them only at the prompts below and into `.env`.
1. Start Docker Desktop. (I could not find it under `C:\Program Files\Docker`; only your user profile's Docker folders and the compose plugin are present. If it was uninstalled, reinstall it first. The volumes live inside Docker Desktop's own disk image, so check `docker volume ls` shows `postgres_data` and `neo4j_data` before anything else, and stop and tell me if they are missing.) Run `docker ps`: `lynx_postgres` and `lynx_neo4j` come back by themselves, still on the old password. Do not run `docker compose` yet; it refuses until step 3.
2. Change the passwords inside the volumes. Both commands prompt, so nothing lands in shell history or the server log.
   - **Postgres:** `docker exec -it lynx_postgres psql -U lynx -d lynx`, then type `\password lynx`, enter the new Postgres password twice, then `\q`. Inside the container no password is asked.
   - **Neo4j:** `docker exec -it lynx_neo4j cypher-shell -u neo4j -d system`. At the prompt give the old password `lynx_dev_only`. Then type `ALTER CURRENT USER SET PASSWORD FROM 'lynx_dev_only' TO '<new Neo4j password>';` and `:exit`.
     - cypher-shell writes its history file inside the container's home folder, not in the data volume.
     - Step 4 recreates the container, which deletes that file.
3. Edit `.env`:
   - add `POSTGRES_PASSWORD=<new Postgres>`, `REDIS_PASSWORD=<new Redis>`, `NEO4J_USER=neo4j` and `NEO4J_PASSWORD=<new Neo4j>`;
   - change the password inside `DATABASE_URL` (`postgresql://lynx:<new Postgres>@localhost:5433/lynx`) to the same new Postgres value. `config.py` reads DATABASE_URL for every database connection: the data refresh, indicators and the API.
   - `REDIS_HOST_PORT` is optional (default 6379; R23-0c, merged 75c25d9, makes compose and config.py read the same value). Leave it out unless you need another port.
4. From the repo folder: `docker compose up -d --force-recreate`. Never add `-v` and never run `docker compose down -v` (that deletes the data volumes). Redis takes its password at every start.
5. Tell me. I run the proof below and report only PASS/FAIL lines; no password is printed or logged.
   - New passwords work for all three.
   - The old `lynx_dev_only` is refused by Postgres, Neo4j and Redis.
   - Redis refuses a command sent without a password (NOAUTH).
   - `DATABASE_URL` matches `POSTGRES_PASSWORD`.
   - Ports 5433, 6379, 7474 and 7687 listen on 127.0.0.1 only, never on 0.0.0.0 or `::`.
   
   One thing I will report but not touch: your Odoo PostgreSQL service listens on port 5432 on all addresses (0.0.0.0 and `::`). It is not part of LYNX.
If step 2 fails (for example, the old password was something else), stop and tell me; do not recreate the containers.

## Q. ANSWERED (2026-12-09: yes; cryptography 51.0.1 + cffi 2.1.1 + pycparser 3.12 pinned in 47f2391, pip-audit clean): new package for R23-1a
The approved standard's field encryption (DATA-2) uses the `cryptography` package, which is not installed. May DEV-A add it (pinned, in requirements/serve.txt and the lockfile)? Recommendation: yes. It is the standard Python library for AES-GCM, maintained by the Python Cryptographic Authority. R23-1b (the user store) will later need a database layer (SQLAlchemy, named in APP-1); I will ask for that separately.

## P. ANSWERED (2026-12-09: yes to both; 2026 calibration scored with the 2027 models; counts-only interim summary added; committed 0be1e0b): approve docs/vanta/FORWARD_PREREG.md
1. Section 3: may a separate calibration file score the 2026 weeks? It is not part of the log and is never judged. Without it the gate publishes nothing for the first year. Recommendation: yes.
2. Section 6: 52 matured weeks, judged once per horizon: about 24 January 2028 (h = 20) and 22 March 2028 (h = 60) if the first entry day is 2027-01-04. 26 weeks would be about 26 July and 22 September 2027, with even less power. Recommendation: 52.
Building starts after your approval; the log starts only on your separate go.
Also: commit the job list (the retired paper log's job is removed).

## N. ANSWERED (2026-12-09: NO-GO recorded, no more B1 variants on 2016-2025): the M4 verdict and what comes next
Every cell fails criterion 2 (mean FDR 0.47-0.48 at h = 20, 0.38-0.39 at h = 60; limit 0.35) and criterion 3. No single run passes either.
Recommendation: record NO-GO and run no further variants on the 2016-2025 window. Next evidence should be new data: a forward paper log of the frozen M4 model, with its own short plan first. The current paper log uses the old inputs.

## O. ANSWERED yes (2026-12-09, R20-15): history guard rule (reports/R20-14-test.md)
Wrong adjusted prices pass for any stock with a split or bonus dated after 2026-09-29, even if only announced; a second split of a stock already in the baseline is a false alarm.
Recommendation: count only actions that are newer than the snapshot AND reached. Before the scheduled tasks are re-enabled.

## L. ANSWERED (2026-12-08): approve M4, and decide on macd_delta and obv_trend
Both have the fut_oi look-ahead (later splits and bonuses rescale past values) and both were filled in M3. 26.5% of candidate rows are affected.
Recommendation: drop both (37 inputs). Say "approve M4, drop both". LEAD then updates section 3, commits, has the runner built and reviewed, tunes, and runs.
Two readings to check in section 4: each of the 5 seeds is a full M3-style 5-model score (25 models); criterion 3 uses each year's mean over the seeds.

## M. ANSWERED yes (2026-12-08): data_refresh's built-in guard still uses the old expected-changes files
It will fail against the new baseline. DEV-A should fix it (R20-14, small) before you re-enable the scheduled tasks.

## J. ANSWERED yes (2026-12-08): 11 of M3's 40 model inputs were empty
All 4 delivery and all 7 F&O OI/option columns were empty in the original M3 run and both re-runs. The data is on disk. build_features reads only the decision date's row; the store releases delivery and F&O OI rows one session later, so they are always masked. M2's B1 scores and the paper log use the same function.
So fut_oi leaked nothing into M3 (LEAD's earlier statement was wrong), and the nofutoi run shows only training randomness.
If the inputs are fixed, the fut_oi leak becomes real, so both must be fixed together. A fixed model is a new experiment: it needs its own pre-registration. The paper log must not change models silently.
Recommendation: "J: fix". DEV-A writes the fix (latest available row per block, no raw fut_oi level), tests first, including one that fails on an all-empty input column. No run and no paper-log change without your separate go.
Reports: logs/m3_report_datafix.md, logs/m3_report_datafix_appendix_breadth.md, logs/m3_report_nofutoi.md, logs/row21/affected_trades.md.

## K. ANSWERED yes, done (2026-12-08): the weekly history guard
The standing guard compares with the snapshot from before row 21 and has no row 21 exemption, so it is expected to fail on its next run, including the one in C. Recommendation: re-take the snapshot now that row 21 is accepted, keeping the old one.

Your order with I: for row 21 only, every changed breadth date must be explained by approved stocks crossing their 200-day average, and no non-approved adjusted close may change (both hold). The 4,500 dates go in an appendix file, not the report body. The 288 backed-up raw files (logs/row21/before/) are kept until you say otherwise.

## I. ANSWERED (accepted 2026-12-08): go on to the M3 re-run
Done: R20-13 merged, guard PASSED (1485 allowed), row 21 applied (297 changes, 288 symbols, 0 failed, 44 held), everything rebuilt. The row 21 guard has one failure: features_breadth. Nothing else.
Your condition: every changed breadth date must be a date on which an approved symbol's adjusted close changed. 4,500 breadth dates changed (2006-04-18 to 2026-12-07; median change 0.45 points, largest 4.23, in January 2008). 4,479 meet the condition; 21 do not: every session with prices on disk from 2026-11-06 to 2026-12-07.
Cause: breadth compares each close with its 200-day average. After a split date the close itself does not change, but for up to 199 more sessions the average does. The 21 dates come from ANGELONE (split ex 2026-02-26), E2E (ex 2026-06-05) and TDPOWERSYS (ex 2026-08-24), all approved.
Proof (read-only): breadth recomputed from the saved and the new prices matches both files; all 18,852 stock-days that moved above or below their average belong to approved symbols; no changed date is without one; no other symbol's adjusted close changed.
Note: the condition is weaker than it looks. An approved close changed on 7,958 of 7,980 sessions, so almost any date would pass. 3,928 of the 4,500 changed dates are really due to the average effect and pass only because another approved stock's close changed that day. The attribution above is the stronger test.
The 21 dates are after 2026-09-30, the last date the M3 re-run uses.
Recommendation: "accept I": replace the condition, for row 21 only, with "every changed breadth date is explained by approved symbols crossing their 200-day average", which is met. LEAD then runs M3 and puts all 4,500 dates with old and new values in the report.
Files: logs/row21/breadth_changed_dates.csv (all dates, old and new), logs/row21/breadth_attribution.py.txt.

Your answers of 2026-12-08:
- A: keep 11-09. B: done, both scheduled tasks disabled; you re-enable them after the M3 re-run. D: done.
- C: approved, after the M3 re-run report: merge R20-11, run the FII flows catch-up, 2026-09-28/29 declared to the guard as expected fills.
- E: approved: move (not delete) the two October paper-log models to a dated folder before any backfill. The backfill itself still needs your explicit go.

- F: approved for row 21 only, with your condition: every changed breadth date must be a date on which an approved symbol's adjusted close changed. Anything else, or any other guard failure, stops LEAD before the M3 re-run. The M3 report will list every changed date with old and new values.

- G: accepted, with the addition that an action whose ex-date is after the last price date on disk is not applied until that date is reached (today: SPAL and KAPSTON, both ex 2026-12-10).
- H: approved: after the data-corrected M3 report, a separate test without the raw fut_oi level, labelled not pre-registered (R21-7). M3_PREREG.md unchanged.
- Both scheduled tasks stay disabled until you say otherwise.

---
(2026-11-16 text follows)
Updated 2026-11-16 18:05, LEAD. TEAM STOPPED on your STOP FOR TODAY. No job is running. Nothing was pushed. Nothing from row 21 was applied to data. Full picture: docs\team\HANDOVER.md (top section).

## WHERE WE ARE
- Merged today: only the restart commit d894e5c (your lean-mode team scripts, STAGE_QUEUE rows 20-22) and the handover commit. No task was merged: none had all its reviews.
- Step 1 (data_refresh): NOT done. It failed three times at the corporate-actions refresh on NSE timeouts (3, 19, then 1 symbol out of about 2,300). The fix (R20-12) is built, tester-approved and security-cleared; it lacks only the verifier report.
- Step 2 (row 21): apply step (R21-3) and guard extension (R21-4) are in the same state. The dry run on real data gives 297 changes in 288 symbols, 0 failures, 44 held.
- Step 3 (M3 re-run): tooling (R21-5) is written; not yet reviewed.
- Step 4 (app track): queue rows added; brief APP-1 written; not started.

## WHAT IS NEXT (on your restart)
1. TESTER writes the three verifier reports (item 00 below), or you tell me to do the verifier's checks. 2. I merge R20-12 and run data_refresh. 3. I merge R21-3/R21-4, apply row 21, re-adjust, rebuild, run the guard. 4. M3 data-corrected re-run and the affected-trade count, then I stop for you. DEV-A in parallel: NSDL step (R20-11), then the API (APP-1).

## YOUR OPEN ITEMS, in order of urgency
- Item 00: the TESTER nudge (or hand the checks to me).
- Item 0: restart the DEV-A tab.
- Item 1: decide whether to disable the "LYNX paper log" scheduled task before Monday 2026-11-23 08:50. Also: the "LYNX data refresh" task fires Sunday 2026-11-22 22:00 and will fail again at the same step unless R20-12 is merged before then (harmless when it fails).
- Items 01, 2 and 4: my provisional choices; change any.

## 00. BLOCKING (17:20): the TESTER tab needs a nudge from you
Three tasks are fully built, TESTER-approved on tests and security-cleared by me, but TESTER has not written the verifier report for any of them (lean mode: TESTER does the verifier's checks), and I do not merge without it: R20-12 (retry fix for data_refresh), R21-3 (row 21 apply step), R21-4 (guard extension). The request has been at the top of BOARD.md since 16:10 and again, as a first action, since 16:50. The TESTER loop has probably stopped as "idle".
Please type in the TESTER tab:  `Read BOARD.md and do the ">>> TESTER" line now, then restart your loop.`
(Or tell me "LEAD: you do the verifier's checks yourself" and I will write the three verify reports and merge.)
Everything after this is ready to go as soon as they merge: data_refresh rerun, then row 21 apply -> re-adjust -> guard.

## 01. App track started (brief APP-1 goes to DEV-A after the small NSDL task): four provisional choices, change any of them
The API only reads a snapshot file and serves it; it computes nothing. Because the current baseline is hold-to-horizon, a signal has an entry rule and an exit rule but NO stop and NO target (none is invented).
 a. Lite = date and COUNT of published signals per horizon, no names (v6: Lite is fixed at Stage 26).
 b. Max = gated list plus the full ranking as a watchlist, without entry/exit rules for names the gate rejected (v6 section 17 item 2 recommendation).
 c. Access = bearer tokens stored only as hashes; passkeys/Argon2id (v6 13.2) later, because they need a new dependency, which needs your approval.
 d. Disclaimer text on every signal: "Research output of an academic project. Not investment advice and not a recommendation to buy or sell. LYNX does not execute trades. The selection gate has not met its pre-registered acceptance criteria (M3: NO-GO), so these signals are unvalidated. Past results do not predict future returns."
Note: the file the API serves must be written by an exporter from the paper log's decision rows. That exporter is a later task and will not touch the paper log before your backfill go; until then the API runs on test fixtures only.

## 0. One thing to do when you can (16:10)
DEV-A reports its context is long and asks for a tab restart (its handoff is written). Close the DEV-A tab and start it again with `C:\Users\chris\PycharmProjects\LYNX-team\bin\start-DEV-A.cmd`, then paste its line from START-LINES.txt. Until then DEV-A continues, more slowly.
Status 16:10: data_refresh has now failed three times today at the same step (a few NSE timeouts among about 2,300 requests stop the chain: 3, then 19, then 1 symbol). I am not starting a fourth pass. The fix (R20-12: retry only the failed symbols) is written, tested and security-cleared; it merges when TESTER's verifier report is in, and then I rerun. R21-3 (apply step) is in the same state. Nothing has been applied to data.

## 1. Things that happened while the team was stopped (your three Windows scheduled tasks ran)
- "LYNX data refresh" ran Sunday 2026-11-15 22:00 (run 20261115_220002). The nine ingesters succeeded: raw sources are on disk to 2026-11-13 (announcements to 2026-11-14). It then FAILED at the corporate-actions refresh: KICL, MANINFRA and PIRAMALFIN timed out against NSE (files untouched). Nothing downstream ran; nothing was damaged.
- "LYNX paper log" ran Monday 2026-11-16 08:50 (run 20261116_085004) and CRASHED (`ValueError: No objects to concatenate` in candidate building) because adjusted prices still ended 2026-11-09. It wrote NO paper-log row (`runs.jsonl` is unchanged since 2026-11-09). It did write a model refit file under `data/processed/paper_log/models/`.
- TO DECIDE (not urgent before Monday 2026-11-23 08:50): the paper-log task will fire again next Monday. By then data will be current, so it will append a permanent forward row. If row 21 is not applied by then, that row would be computed on uncorrected prices, and it would be appended before the six backfill weeks. If you want it held until the backfill has run, disable the task yourself:
  `schtasks /Change /TN "LYNX paper log" /DISABLE`   (re-enable with `/ENABLE`). My recommendation: disable it until you give the backfill go. I have not touched any scheduled task.
- A crash instead of a clean "stale data" refusal is a small bug in the paper-log staleness check (it looks at the raw bhavcopy, not at the adjusted prices). I will brief it as a small task after row 21.

## 2. Step 1 (data_refresh): one deviation from your wording, please check
You said: set `--start` to the last date on disk and rerun. The raw sources are on disk to 2026-11-13, but the downstream corporate-actions refresh uses `--start` as its "refresh from" date, and last night's run left three symbols unfetched from 2026-11-09. With `--start 2026-11-13` any action of those three dated 2026-11-09..12 would have been skipped (logged, not added). So I reran with the existing `--start 2026-11-09` (run 20261116_131529, started 13:15; ingesters skip what is on disk, so nothing is downloaded twice). When it passes I will move `--start` to 2026-11-13 in the job entry (an edit to the allowlist file, which only you can commit).
Proposed rule from now on: `--start` = the last date for which the WHOLE chain passed, not the newest raw file. Say so if you want the literal reading instead.

## 3. Row 21 (decision A applied as you ordered: 297 approved, 44 held and NOT applied)
Approved: the 297 lines with a consistent ex-date price check, in 288 symbols (293 splits gain a factor, 4 non-equity bonuses lose theirs). Briefs R21-3 (apply step) and R21-4 (guard extension) are with DEV-A.

### The 44 held lines (nothing will be applied; adjusted prices of these symbols keep the uncorrected split-day drop)
Reason 1, price INCONSISTENT with the split (1):
| Symbol | Ex-date | Factor | Evidence |
|---|---|---|---|
| JINDALSTEL | 2008-01-21 | 0.2 | close 14,363.85 (2008-01-18) -> 2,104.25 = ratio 0.1465, 27% below the split-implied price; the market-crash Monday |

Reason 2, NO USABLE PRICE: more than 10 calendar days between the sessions around the ex-date in our data (33). "Sessions" = last session before / first session on or after the ex-date.
| Symbol | Ex-date | Factor | Sessions around it |
|---|---|---|---|
| ADVANIHOTR | 2007-10-22 | 0.2 | 2007-09-20 / 2007-12-03 |
| AICHAMP | 2008-09-11 | 0.5 | 2008-09-05 / 2008-12-01 |
| AKSHAR | 2023-07-31 | 0.1 | 2023-06-07 / 2023-10-09 |
| BIRLACOT | 2009-10-23 | 0.1 | 2009-02-19 / 2009-11-20 |
| CUPID | 2024-04-04 | 0.1 | 2023-12-12 / 2024-10-28 |
| DBEIL | 2026-06-19 | 0.1 | 2026-06-01 / 2026-09-07 |
| DIACABS | 2024-12-03 | 0.1 | 2024-10-03 / 2025-01-13 |
| DOLPHIN | 2024-01-25 | 0.1 | 2023-09-06 / 2024-04-15 |
| DRCSYSTEMS | 2022-03-16 | 0.1 | 2021-10-13 / 2022-08-08 |
| GOYALALUM | 2023-04-25 | 0.1 | 2023-03-09 / 2023-05-23 |
| INDOTHAI | 2025-07-18 | 0.1 | 2024-12-11 / 2025-09-15 |
| KANANIIND | 2012-11-01 | 0.2 | 2012-09-13 / 2012-12-03 |
| KMSUGAR | 2010-03-26 | 0.2 | 2009-04-17 / 2010-08-30 |
| LAL | 2024-03-28 | 0.1 | 2024-02-07 / 2024-05-13 |
| MIRZAINT | 2007-04-24 | 0.2 | 2007-03-01 / 2007-06-08 |
| MOTISONS | 2024-11-08 | 0.1 | 2024-10-07 / 2024-12-31 |
| NDL | 2024-09-19 | 0.1 | 2024-09-10 / 2024-12-31 |
| PCJEWELLER | 2024-12-16 | 0.1 | 2024-10-07 / 2024-12-31 |
| PREMIERPOL | 2024-11-05 | 0.2 | 2024-10-17 / 2025-02-24 |
| PTL | 2008-02-25 | 0.2 | 2007-11-29 / 2008-03-04 |
| RNBDENIMS | 2026-04-02 | 0.5 | 2026-02-23 / 2026-05-19 |
| SARVESHWAR | 2023-09-15 | 0.1 | 2023-08-07 / 2024-01-01 |
| SBC | 2022-02-22 | 0.1 | 2022-01-12 / 2022-03-29 |
| SERVOTECH | 2023-07-28 | 0.5 | 2023-06-12 / 2023-09-25 |
| SEZALGLASS | 2010-10-21 | 0.1 | 2010-08-19 / 2010-12-03 |
| SIKKO | 2025-11-27 | 0.1 | 2025-10-27 / 2026-02-01 |
| SOUISPAT | 2014-09-22 | 0.1 | 2014-09-08 / 2014-10-10 |
| SUJANATOW | 2011-01-10 | 0.2 | 2010-12-02 / 2011-03-07 |
| TTL | 2025-02-12 | 0.1 | 2024-12-11 / 2025-03-17 |
| VERTOZ | 2024-07-05 | 0.1 | 2024-06-27 / 2024-07-08 (11 days) |
| VINNY | 2023-02-24 | 0.1 | 2023-01-11 / 2023-05-23 |
| VISESHINFO | 2013-01-03 | 0.1 | 2012-08-17 / 2013-03-01 |
| VKSPL | 2013-02-27 | 0.1 | 2012-11-30 / 2013-03-01 |

Reason 3, NO USABLE PRICE: no session before the ex-date in our data (10):
3PLAND 2008-03-11 (0.2), ASTRAZEN 2006-06-15 (0.2), BIRLAMONEY 2008-07-11 (0.1), CORALHUB 2009-02-27 (0.1), DELTACORP 2008-01-15 (0.1), ESSENTIA 2022-02-03 (0.3333), KGL 2008-04-04 (0.1), TIPSMUSIC 2023-04-21 (0.1), TPHQ 2023-12-14 (0.1), UJAAS 2012-12-21 (0.1).

Full text and prices of every line: `C:\Users\chris\PycharmProjects\LYNX_V1\logs\row21\proposed_changes.md`. The committed approved file will also carry this held list.
Note for the reason-2 and reason-3 lines: several are large, liquid names (CUPID, PCJEWELLER, TIPSMUSIC, DELTACORP, SERVOTECH, MOTISONS). The missing sessions suggest the symbol traded in another series or under another code around the split. A second look could check the price across the gap (for example CUPID 2023-12-12 against 2024-10-28). Not started; say if you want it as a read-only task.

## 4. Two readings I have chosen; say so if you want the other
- M3 data-corrected re-run: I will keep the committed tuned hyperparameters (`vanta.m3.B1_HOLD_PARAMS_BY_HORIZON`) and NOT re-tune on the corrected data, so the only thing that differs from the original run is the data. M3_PREREG.md is not edited. The report will state this in its first lines. If you want fold-0 re-tuned on corrected data instead, tell me before the re-run starts (I will post here when it is about to).
- Guard after row 21: breadth history WILL change (it is computed from adjusted closes of every member), so, as you decided for breadth on 2026-11-12, I will run the guard once with breadth exempt and give you the compare report of every differing date. After you accept row 21 you will need to decide how the weekly guard treats breadth from then on (my recommendation then: re-take the guard snapshot at a new cutoff; that needs `--force`, which I never use without you).

## 5. Still yours
- Commit `scripts\jobs.json` again when I report the `--start` change (item 2).
- Decision C stands: no paper-log backfill until row 21 is applied AND you say "run the backfill".
- I will STOP for you after the data-corrected M3 re-run and the affected-trade count (your step 3).

## 2026-12-15 23:42 — data refresh DONE (from LEAD)
- data_refresh run 20261215_224000 succeeded (exit 0, ~62 min); history guard PASSED (history unchanged, 4 allowed); data current to 2026-12-15.
- Item Z: ANSWERED 2026-12-16 — owner registered both daily tasks (20:30 refresh, 22:30 retry; Ready; WakeToRun True; battery False/False). LEAD reports the first scheduled run (2026-12-16 20:30) in the 2026-12-17 morning report.
- Note: LEAD hit the usage limit at 23:42; overnight queue resumes when it resets.

## 2026-12-16 — items for the owner (continuous mode)
- **AH (review, not applied):** permission allowlist draft at LYNX-team\ALLOWLIST_DRAFT.md. It covers tests, read-only git, local merges, and run_job for jobs already in jobs.json. Nothing that deletes, rewrites history, pushes or touches secrets. Decide whether `run_job start` stays prompting.
- **AI (information, overrulable):** N1 method. The approved hosts serve only TODAY's index lists, so the 2015 base is today's list with every dated change announcement undone. Every change cites its document; the member-count check runs on every session; failing dates are listed and never patched. Documents only on niftyindices.com will be listed for you, not fetched.
- **AJ (information):** the merged corr_knn edges did not exclude same-sector pairs, which the frozen A1.2 requires (my K2 brief missed it). Nothing has used the edges; DEV-B fixes it in K2b as a new edge version.
- **AK (DECISION NEEDED: a new data job): company names.**
  - **Facts:**
    - sec_list's daily "Security Name" (nsearchives.nseindia.com, from 2019-12-30) is the only dated name source NSE gives us, but our ingester throws it away and it is not on disk.
    - The announcements' COMPANY_NAME is the company's CURRENT name, stamped onto its whole history: Zomato's 2021-2025 rows read "ETERNAL LIMITED", and TATAMOTORS rows from 2011 read "Tata Motors Passenger Vehicles Limited".
  - **Coverage of the current name, by ticker or ISIN:**
    - universe 2015-2026: 1,445 of 1,451 (99.6%; missing ABBOTINDIA, GOODYEAR, JIYAECO, SPICEJET, VISHAL, WATERBASE);
    - universe 2026: 699 of 700 (missing ABBOTINDIA);
    - all years 1996-2026: 2,080 of 2,333 (89.2%; announcements start in 2003).
  - **Former names:** none in the announcements. Ticker changes ARE dated: 320 ISINs have more than one ticker.
  - **What I am doing now (routine, within K1/L1 scope):**
    - K1 stores the announcement name as `name_current`, marked NOT point-in-time.
    - L1 masks the current name, plus every ticker the ISIN ever had (dated), plus the name forms found in the text.
  - **Your decision:** may a DEV add a separate dataset `data/raw/sec_names/` (SYMBOL, SERIES, Security Name, DATE) by re-reading the daily sec_list files from 2019-12-30?
    - About 1,730 small requests to the already-used host nsearchives.nseindia.com, run by LEAD through run_job.
    - Existing sec_list files and the band features stay untouched; nothing is corrected.
    - It gives dated former names from 2019. Before 2019, only the dated tickers exist.
    - Recommendation: yes, after L1-L3 merge. It is new data, so it needs your approval.
- **AL (DECISION NEEDED): niftyindices certificate.** Checked before any fetch, as you asked. www.niftyindices.com presents O="National Stock Exchange of India Ltd." (exact string), CN=www.nseindia.com, issuer GeoTrust TLS RSA CA G1, valid to 2027-06-27. It does NOT name "NSE Indices Limited". The hostname check passes, so the certificate also covers niftyindices. Under your condition N1 does not fetch from it. Options: (a) accept "National Stock Exchange of India Ltd." as the exact per-host string for www.niftyindices.com; (b) keep the host closed, so N1 uses nseindia hosts only and lists niftyindices documents for you. Recommendation: (a). The certificate is NSE's own and valid for the host, and an exact-match check still refuses anything else.
- **N1 items 1-2: DONE.** nsearchives per-host string confirmed live: "NATIONAL STOCK EXCHANGE OF INDIA LIMITED". pypdf 7.4.0 installed (latest, pip-audit clean, no other packages pulled in).
- **AM (DECISION WHEN READY): PRISM full pretraining go.** The smoke run on 2026-12-16 at 10:20 (run 20261216_102012) measured:
  - 1,413 windows/s at batch 512, with no out-of-memory retry;
  - peak 2,052 MiB reserved, under the 3.2 GB cap.
  At that speed the pre-registered work (about 77 M windows) is about 15 h of GPU time: the first fold about 1.9 h, the 11 later folds about 4.2 h, the A18 from-scratch runs about 9 h. That is against the 22-53 h estimate. It runs in chunks outside 20:30-23:00, resumable every epoch.
  Before any real fold:
  - R27-P2 must merge (round 3: test bookkeeping, plus the fix so that only the smoke run may shrink the batch on out-of-memory);
  - the US corpus needs SIGNALFORGE_OHLCV_DIR set (D6), or the run goes without it.
  Nothing starts without your go.
- **AN (DECISION NEEDED, frozen pre-registration wording): PRISM_PREREG A1.1 step 4 warm start.**
  - **The text:** the ridge is fitted on x (z 256 + 37 inputs + missing flags, about 330 dimensions), and "its coefficients initialise the final linear layer", but that layer reads the R-GAT output h, which is 64 wide. A 330-long vector cannot initialise a 64 -> 1 layer, and identity-like layers cannot make h equal x at hidden size 64.
  - **DEV-B's readings**, all keeping every frozen number:
    - **(a) RECOMMENDED (DEV-B and LEAD):** score = w_ridge . x + v . h. w is initialised from the ridge and then trained; v (64 -> 1) is initialised to zero. At step 0 the scores equal the ridge exactly (a true warm start), and ListNet fine-tunes both paths. The graph can only add to the ridge, and the G0 and A14 ablations stay clean.
    - (b) A learned 330 -> 64 projection seeded with the ridge direction. Only partly faithful, and it adds a free choice.
    - (c) Ridge on h. Not a warm start.
  - **Nothing real is built on either reading.** P3 is synthetic-only: DEV-B implements (a) behind a flag and waits for you.
  - **Your choice becomes amendment A1.7 (a clarification, no number changed), committed before any fold plan.** Also recorded: "dates shuffled by seed" means the epoch order of decision dates, with one date's candidate list per gradient step.
- **11:55 UPDATE, pretraining readiness:**
  - Condition **(a) MET.** R27-P2 round 4 is merged: main 77fe21b, P2 merge 4e793aa, CI-equivalent 947 passed, 34 skipped (all named), 0 failed.
  - Condition **(c) READY.** The job `prism_pretrain_fold2015` is added to the job allowlist (uncommitted, for you to commit). It runs detached and resumable, checkpoints every <= 30 min, logs throughput every <= 15 min, and the watchdog exits 75 if the 60-min mean falls below 848 windows/s.
  - **Only (b) is left: your .env line `SIGNALFORGE_OHLCV_DIR=...`.** Then I recount the corpus through config (not a one-off variable), report it, and launch outside 20:30-23:00 with no data job running. The first fold takes about 1.7 h.
  - Also merged: R23-2b rate limits (537cd2f) and R23-2c passkeys (77fe21b).
- **12:40 decisions recorded. PRETRAINING RUNNING** (`prism_pretrain_fold2015`, run 20261216_123541, started 12:35 on main ae3113a).
  - **Corpus as logged:** 3,972 series = NSE 3,132 / US 803 / indices 37.
  - **Fold 2015:** cutoff 2014-09-29, 849,522 eligible windows (NSE 549,015 / US 300,347 / indices 160).
  - **First readings:** 1,371-1,385 windows/s at steps 50-100; VRAM 1,860 MiB allocated, 2,052 MiB reserved. Expected end about 14:20.
  - The 15-min and 60-min readings and the peak VRAM follow in the next update.
  - **Later folds:** each needs the previous fold's finished folder as `--parent-dir`, so I add `prism_pretrain_fold2016` for your commit once 2015 finishes, and so on. They run after 23:00.
- **Done on your other decisions:**
  - PRISM_PREREG A1.7 is written: C1 the NSE count, C2 the warm start (a) with training-fold standardisation, C3 the date order. I commit it after the 60-min reading, because the commit hook's test run would load the CPU during the measurement.
  - `LYNX-team\bin\tab-settings.proposed.json` is ready for you to copy. 25 entries. **One change from the draft:** the 3 `git -C:* ...` entries are dropped, because a wildcard is only accepted at the end of a rule.
  - SEC-NAMES is briefed for DEV-A, after R26c. The crawl job entry comes for your commit when the code merges. It is a re-fetch: the stored sec_list files have no names.
  - niftyindices is passed to DEV-B for N1.
  - LLM_PREREG amendment: I draft it after measuring token counts on the real prompts, PROPOSED for you.
