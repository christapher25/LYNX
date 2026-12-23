# LYNX tab-team handover

## STOP OF 2026-12-22 (written by LEAD on the owner's order STOP ALL AGENT WORK AND SAVE EVERYTHING, 10:50 Central / 22:20 IST; newest first)

All five roles are stopped. Nothing is half merged. **The price corrections (D-3, D-11, VERTOZ) are NOT applied and NOT approved.** Decision trail: `logs/agent_team_decisions.md`. Role notes: `LYNX-team\board\handover\<role>.md`.

### 1. main
- **main = d2ebefe plus this handover commit.** origin/main was at d2ebefe at the stop: it was pushed at 10:47:54 Central, not by an agent. This handover commit is local only.
- Data: `data_refresh_daily` run 20261222_203000 succeeded in 19 min; the history guard passed; data runs to 22 December.
- **KNOWN FAILING TEST ON MAIN:** `tests/test_R20-2_tester.py::test_expected_entry_dated_after_the_cutoff_cannot_be_used_to_hide_a_row` (1 failed, 8 passed).
  - It came in with the CA-COMBINED merge (guard change 86fb720 / 7aa6303). That change deliberately accepts an approved correction dated after the guard's cutoff if exactly one matching row is in the file; the older test demands a failure.
  - LEAD missed it: the CI-equivalent and the targeted tests did not include this file, and no full suite was run on main after the merge.
  - The daily and weekly refresh do not use this path (no `--expected-changes`). It matters for the correction step. **Settle it with VERIFIER BEFORE the corrections are applied:** is the new rule right (then change the test, with the reason), or does it hide something (then change the guard)?
  - One full suite on main is still owed.

### 2. Jobs
- **No job was running, so none was stopped and there is nothing to resume.** PRISM pretraining folds 2015 (run 20261222_004102) and 2016 (run 20261222_190340) both succeeded. No fold after 2016 is started until the owner decides on repeating folds 2015 and 2016 on corrected prices.
- The three Windows refresh tasks stay on: `LYNX daily refresh` 09:00 Central, its retry 11:00, the weekly `LYNX data refresh` Sunday 27 December 10:30. The laptop must be on, awake and online. `LYNX paper log` stays disabled. The daily job writes its failure notice into OWNER.md; the weekly job writes NONE, so LEAD checks `run_job status data_refresh` first on restart.

### 3. Open branches of current work (nothing here is in main)

| Branch | Head | State |
|---|---|---|
| r27/fold-driver | d59a6b6 | PRISM fold script. VERIFIER, LEAD and TESTER (CPU) approved; the commit equals the approved diff. Open: CUDA run, CI-equivalent, merge. Never run on real data. |
| tester/R27-fold | e3420cd | TESTER's 4 tests on d59a6b6. WIP: CUDA run open. |
| data/ca-follow-up | 83897c0 | WIP, NOT reviewed: a second split or bonus factor on one day is refused and reported. |
| tester/L4c | 0974618 | L4 part B + L4c + tests. LEAD, VERIFIER, TESTER approved, CI-equivalent passed (before today's last merges). Waits for D-9. Contains llm/l4c-test-readiness 74498b5. |
| llm/l5-no-gpu-window | 77f9e5a | L5 (LLM jobs respect the no-GPU window), on 0974618. LEAD and TESTER approved the diff; no VERIFIER report exists. Merges after L4c. |
| tester/L5 | 3b14920 | TESTER's L5 tests, not yet run on 77f9e5a. |
| n1/constituents | da2ff70 | N1, STOPPED: sources not complete, VERIFIER's findings open. The R-GAT runs with the declared edge types. |

- Older branches not in main: app/api-snapshot, lead/merge-P2, llm/l2-eval, llm/l3-qlora, llm/l4-single-annotator, and the other tester/* branches. They are superseded work or tester copies; keep them. The full list of commits not in main is in section 8.
- Stash `stash@{0}` DEVA-L5-WIP4 (DEV-A): kept; its content is committed on llm/l5-no-gpu-window.

### 4. Owner decisions still open: NONE of these is answered
D-3, D-4, D-5, D-7, D-9, D-10, D-11, D-12, D-13, D-14, VERTOZ. Text and recommendations: `LYNX-team\OWNER.md`. The breadth rule and the new guard baseline belong to the D-11 answer.

### 5. Resume order
1. LEAD: `git status`, `git log -1`, the daily refresh results since 22 December, the guard, gaps, notices in OWNER.md.
2. **Price corrections, if the owner has approved them:** settle the failing guard test (section 1); add the three job entries (`LYNX-team\out\CA-COMBINED\job_entries_draft.json`, file names carry 2026-12-22, adjust to the approval date) for the owner's commit; `ca_correction approve` with the owner's own words; dry run; apply with a NEW empty backup folder; adjust prices, universe, feature blocks; guard once with exactly the expected changes; breadth check; VERIFIER; new baseline (old one moved aside, kept). Never between 09:00 and 11:30 Central.
3. **2027 go-live:** forward-log job entries (FORWARD_GOLIVE.md item 7, not in the job list yet), `fit-models --year 2027` twice, calibration 2026-01-02 to 2026-12-24 (about 2.2 h, built once, never rebuilt), hashes committed, the owner's go, `go-live --date 2027-01-01`.
4. CI-equivalent and merge of r27/fold-driver, then CA-FOLLOW-UP after review; L4c and L5 after D-9.
5. PRISM: LEAD's label-free coverage trial and time_fit, the frozen-inputs stage, PRISM_PREREG A1.9 from the owner's answers, then real folds.

### 6. First task per role
- **LEAD:** resume order 1 and 2.
- **VERIFIER:** the failing guard test against the intended rule; then the correction apply step.
- **TESTER:** CUDA run of the fold script on d59a6b6 (outside 09:00-11:30 Central); then review CA-FOLLOW-UP 83897c0.
- **DEV-A:** CA-FOLLOW-UP to READY; then the forward-log job entries as a draft for LEAD.
- **DEV-B:** frozen fold inputs (`tasks\R27-FOLD.md` items 15, 16, a to d), code after d59a6b6.
- Start lines: `LYNX-team\START-LINES.txt`.

### Latest restart for a 4 January go-live
- **Hard limit:** go-live must be recorded by Friday 1 January 23:59 IST (12:29 Central) and never backdated. The calibration is never rebuilt, so the corrections must be in before it.
- **Work left:** corrections, rebuild, guard and checks about 2 to 3 hours if clean (rebuild and guard took about 25 min on 8 December); models about 10 min; calibration about 2.2 h; commits and the owner's go. Estimates, not measured for this change.
- **Latest safe restart: Monday 28 December, 11:30 Central, with D-11, D-3 and VERTOZ answered by then.** Monday: corrections. Tuesday: models and calibration. Wednesday: reserve for one failed check. Thursday 31 December: the go.
- **Wednesday 30 December, 11:30 Central** is the last possible day, without any reserve. Later means first entry on Monday 11 January.

### 7. Untracked leftovers (no work in them; not deleted)
- LYNX_V1-devA and LYNX_V1-test: `catboost_info/` (CatBoost training log). LYNX_V1-devA: `tests/_round2_never_written*/keystore.json` (two 231-byte test leftovers of 9 December). LYNX_V1-sec (detached at 398e3c5): `git status` lists the shared `data/` folders as untracked; nothing of its own.
- LEAD's draft files outside git: `LYNX-team\out\CA-COMBINED\` (correction file NOT APPROVED, expected additions, job entry draft).

### 8. Every commit that is not in main (60, merge commits left out; branch tips in section 3)
- 3b14920 2026-12-22 L5 TESTER: a paused test run keeps one record, is not scored or restarted and resumes to the test ids; a dry run never pauses
- e3420cd 2026-12-22 WIP: CUDA run open. R27-FOLD TESTER: code record read before the fits, repeat scores, unlabelled candidates stay blank
- 77f9e5a 2026-12-22 L5: no real extraction starts 20:30-23:00 IST; a run already going stops between items with exit 75 and resumes
- 83897c0 2026-12-22 WIP (not reviewed) CA-FOLLOW-UP: a refresh never appends a second split or bonus factor; refused notices are kept and stated until cleared
- d59a6b6 2026-12-22 R27-FOLD: the P3 fold driver (coverage, train-val, decide, test), ATR for the gain, edge files with a checked sidecar
- 0974618 2026-12-22 L4c TESTER: the one test run cannot be limited, repeated or resumed after another; a silent model is not invariant; linked worktrees refused
- 74498b5 2026-12-22 L4c round 3: a resumed test run is recorded before its first item, the test scores only the run's own table, a second opening is VOID, invariance nee
- 8771f19 2026-12-22 L4c round 2: no answer is not invariant, --only takes every item, the test runs the picked version, the real ledger only in the main checkout
- cb722de 2026-12-22 L4c and L4 part B round 2: the test can be passed from the command line, and is opened and read once
- 8ccf148 2026-12-22 L4 part B TESTER: dry run, gates before the model, template copies, a real run's ledger; strict xfails for the movable version log and unshown answer
- e9135a7 2026-12-22 L4 part B review: a dry run writes nothing, the dev runner is gated, unanswered items are shown, item text in a template is refused
- 0014bb0 2026-12-22 L4 part B: 1,024/256, the chat wrapper in the budget, answer_cut, prompt development on the 20 tune items only
- cd17c7d 2026-12-22 R27-P3 TESTER: round 3 date keys, setting restore and CLI refusal edge cases
- 2bf8799 2026-12-22 R27-P3 TESTER: edge cases of window eligibility, flags, warm start, R-GAT, manifest chain and CLI refusals
- bde5ed1 2026-12-22 N1 tester round 3: F7 mark removed, cycle propagation and settled-cycle tests
- bc7343c 2026-12-22 K3 tester: edge cases; three findings pinned strict xfail (calendar clamp, duplicate neighbour, unversioned row)
- da2ff70 2026-12-22 R27-N1 round 3: find reference cycles on the naming graph, so a later removal and re-entry no longer hides one (TESTER F7)
- 9cf1a18 2026-12-22 N1 tester round 2: F4-F6 marks removed, niftyindices pins updated (owner AL), cycle cases; F7 pinned strict xfail
- a4b44cd 2026-12-21 P-EXPORT tester: decision-date, cap and surrogate edge cases; review finished (APPROVED, CLEAR)
- 4d60f96 2026-12-21 R27-N1 round 2: tests for the withheld-dependent date boundary (same member earlier, same day)
- 7ba6cae 2026-12-16 P-EXPORT tester: log untouched, TEST key policy, verify-first, atomic write, writer content (parked, review unfinished)
- 072d632 2026-12-16 R27-N1: www.niftyindices.com added to the per-host certificate table (owner AL: exact string, this host only)
- 141ac0c 2026-12-16 R27-N1 round 2: reference cycles, out-of-order supersession and dependents of a conflicted change are withheld and listed (TESTER F4-F6)
- 4e28193 2026-12-16 N1 tester round 1: defect marks removed, superseding edge cases (3 xfail pins)
- 06c4904 2026-12-16 R27-N1 round 1: test for two later notices naming the same earlier one
- 5e504c9 2026-12-16 R27-N1 round 1: owner's superseding rules (superseded_by, conflicts listed and not applied, chains, date amendments); refuse null ISIN, blank list IS
- 609ae33 2026-12-16 N1 tester: quote context test
- daa747e 2026-12-16 N1 tester: reconstruction, round-trip property, URL/cert guard, parser edge cases
- f1ffb90 2026-12-16 R27-N1: end-to-end build script (discover, fetch, parse, ISIN, base by reverse reconstruction, versioned tables and report); every dependency injecta
- b745ba3 2026-12-16 R27-N1: base snapshot by reverse reconstruction (undo newest first, every undo and conflict reported, round-trip test)
- 3e9528d 2026-12-16 R27-N1: symbol to ISIN on the effective date from the bhavcopy; every unresolved or ambiguous row listed, nothing guessed
- 7923023 2026-12-16 R27-N1: circular parser (verbatim quotes, refuses anything unreadable or ambiguous), fixtures from two real 2020 notices, pypdf text wrapper
- 39f3ba9 2026-12-16 R27-N1: per-host exact certificate organisation table (owner decision), no case folding
- b9b7437 2026-12-16 K2-edge-type tester: any-shape bad names, accepted types, no overwrite
- 709919d 2026-12-16 R27-N1: N1 host guard (own allowlist, cert org check per host, R26d helpers imported), circular-feed discovery, short-range script
- 1eb6a34 2026-12-16 K1 tester edge cases (xfails pin open defects)
- 14c4a89 2026-12-16 R27-N1: constituents schema, point-in-time reconstruction, member-count verifier (synthetic tests; no network)
- 3209d7a 2026-12-16 R27-P2 round 2 tester: nvidia-smi check and timeout test
- 344f871 2026-12-16 R27-P2 round 2 tester: torch-free gate tests, importorskip in the r1 file
- feca7c0 2026-12-16 L3 tester: tests for the surviving mutants (short last group, epoch order, grad clip)
- 84309af 2026-12-16 L3 tester edge cases (4 strict xfail pin open defects)
- e7da453 2026-12-16 K2 tester: tie-break and 100-valid-returns boundary tests
- 97793ff 2026-12-16 K2 tester edge cases (1 strict xfail pins a look-ahead on a misaligned returns index)
- 39d7102 2026-12-16 L2 tester: tests for the three surviving mutants
- ad8f415 2026-12-16 L2 tester edge cases (5 strict xfail pin open defects)
- 082ba3f 2026-12-16 R27-P2 round 1 tester: resume, run-dir, later-fold training set, checkpoint load
- 69a3edc 2026-12-16 L1 tester round 1: fixed defects now plain tests, resume on the real-backend path still unchecked
- 1056d6a 2026-12-16 R27-P2 tester edge cases (4 strict xfail pin open defects)
- c5da403 2026-12-16 L1 tester edge cases (8 strict xfail pin open defects)
- 4c684ce 2026-12-15 R26d tester round 2: ALLOWED_HOSTS checks
- 4a3dfe0 2026-12-15 R26d tester round 1: defect marks removed, redirect fuzz, port/userinfo refused
- 9c0d92e 2026-12-15 R26d tester edge cases and security checks (3 strict xfail pin open defects)
- 9c8b7e8 2026-12-07 APP-1: drop committed bytecode (no .gitignore in the repo)
- 78ffed7 2026-12-07 APP-1: read-only FastAPI snapshot API (contract, validator CLI, tiers, disclaimer, 503s, stale flag), token helpers, import invariant, lock pins
- ea34fc4 2026-12-07 R21-5 tester: part B edge cases (entry on ex-date, 252-session look-back boundary, two ex-dates, both lists, cutoff boundary, M2 variant meta, derive
- 33f7966 2026-12-07 R21-5 tester: edge cases for the tagged M3 re-run (cap boundaries, delisted symbol, argument rules, report comparison)
- b4c9f03 2026-11-12 R21-2 tester edge cases
- bd5a998 2026-11-11 R20-6 tester edge cases
- 847e3a3 2026-11-10 R20-5 tester edge cases
- c2ee1b1 2026-11-10 R20-1 tester edge cases

## STOP OF 2026-12-16 (written by LEAD on the owner's PAUSE ALL AGENT WORK, 12:40; newest first, older sections follow unchanged)

Team: LEAD, DEV-A, DEV-B and TESTER were stopped; VERIFIER's session had already ended. Nothing was pushed, and no branch or data was deleted. The decision trail is in `logs/agent_team_decisions.md`. Each role's handover is in `LYNX-team\board\handover\<role>.md`.

### 1. main
- **main = ae3113a** (the owner's jobs.json commit). It is **0 commits ahead of origin/main** and 0 behind: the owner pushed at 12:40.
- **Merged into main on 16 Dec:**

| Row | Merge commit | CI-equivalent |
|---|---|---|
| R24-6 + K2 | 2f2124b | 929 passed |
| L1 | d10551f | |
| L2 | 13f153b | |
| L3 | 1a0be4c | |
| R23-2b | 537cd2f | 937 passed |
| R27-P2 | 4e793aa | |
| R23-2c | 77fe21b | 947 passed, 34 skipped (named), 981 collected |

- **Nothing was merged at the stop.** No unmerged head had every review it needs: TESTER for the exact head, LEAD security, VERIFIER where it applies, and CI.

### 2. Pretraining (fold 2015): STOPPED AT A CHECKPOINT
- **Run:** `prism_pretrain_fold2015`, run_job run id **20261216_123541**.
  - Run folder: **`data/processed/prism/fold2015/20261216_123546/`**.
  - It started 12:35:41 on main ae3113a, launched by LEAD under the owner's 12:40 decisions, which arrived before the pause.
- **The stop:** LEAD stopped it deliberately at **12:46:22**, after the epoch-1 checkpoint.
  - The checkpoint is `checkpoint.pt`, 57,317,867 bytes, written 12:45:51; the archive is intact (328 members).
  - That is about step 1,660 of about 16,600 (10 epochs), with loss 0.943.
  - `run_job status` shows **"died"** because the process was killed; this was a deliberate stop, not a crash. No manifest is written, because the fold is unfinished.
- **Measured before the stop:**
  - **throughput:** 1,371 windows/s at step 50, rising to 1,568-1,573 at steps 1,600-1,650 (smoke 1,413);
  - **VRAM:** 1,860 MiB allocated, **2,052 MiB reserved (peak)**.
  - There was **no 15- or 60-minute reading**: the run lasted 10 minutes.
- **Resume:** the newest fold2015 folder is picked automatically. It continues from the epoch-1 checkpoint; R27-P2's tests prove that a resume gives weights identical to a straight run.
```
PATH="/c/Windows/System32:$PATH" .venv/Scripts/python.exe -m scripts.run_job start prism_pretrain_fold2015 --resume
```
- **Time to finish:** about 1.5 h more at about 1,500 windows/s.

### 3. Open branches (head SHA and state)

**Product track**

| Branch | Head | Row | State |
|---|---|---|---|
| app/snapshot-v2 | 1ceaad2 | P-EXPORT | DEV-A READY, main merged in. TESTER review PARKED: tests are committed on tester/P-EXPORT 7ba6cae (pre-commit passed). LEAD's five checks are covered by tests. Two LOW defects are pinned as strict xfail: the published TEST public key is trusted if it is copied into the production trusted file under another id, and a string-valued `published` column is cast to True. Mutants have not been run, and the -test and -sec reports are not written. Needs TESTER -test and -sec, LEAD security, then CI. |
| row26c/incremental-rebuild | 53f0696 | R26c | In progress. adjust_prices and delivery are done; pledging, circuits, fno, flows, breadth, the daily-job wiring and timing remain. |

**Knowledge graph (K)**

| Branch | Head | Row | State |
|---|---|---|---|
| kg/k1-tables | 72330e3 | K1 | TESTER APPROVED (tester/K1-r1 bf1918b). VERIFIER APPROVED per DEV-A (LEAD has not read the report). Needs LEAD's real-data check, security review and CI. |
| kg/k2-edge-type | 7827afc | K2 follow-up + K2b | 65c7b30 (edge type) is TESTER and VERIFIER APPROVED. K2b is at 7827afc: TESTER APPROVED per DEV-B (tester/K2b c782465); LEAD has not read the report, and VERIFIER has not seen it. Needs LEAD security review and CI. |
| kg/k3-features | 67b17ac | K3 | DEV-A READY, not reviewed. |
| K2c | none | K2c | Not started; needs K1 merged. |

**N1 (constituents)**

| Branch | Head | Row | State |
|---|---|---|---|
| n1/constituents | 072d632 | N1 round 2 | Head 072d632. Holds TESTER's F4-F6 (superseding rules) fixes at 141ac0c, plus the www.niftyindices.com certificate entry, which DEV-B added from the owner's 12:40 decision. **No niftyindices document was fetched.** Not done: mutation proofs for F4-F6 and the round 2 report. TESTER's tester/N1-r1 file pins niftyindices as refused and has xfails that now pass, so TESTER must update it. |

**PRISM head (P3)**

| Branch | Head | Row | State |
|---|---|---|---|
| r27/prism-p3 | 72bcff8 | P3 (head + R-GAT) | Code complete on synthetic data only, NOT READY. Still to do: A1.7 C2/C3 standardisation with 2 tests, CI-equivalent (DEV-B's run was killed for low memory while pretraining ran), and the READY report. |

**LEAD**

| Branch | Head | Row | State |
|---|---|---|---|
| lead/prism-prereg-a17 | 6564906 | PRISM_PREREG A1.7 | Clarifications C1-C3, approved by the owner at 12:40. Committed on this branch, not main; merge it (ff or --no-ff) in the first hour after restart, before any fold report or P3 real fold. |
| lead/merge-P2 | ec47e31 | — | Scratch merge ref from before round 4. Superseded: P2 is on main via 4e793aa. Keep it; never delete without the owner. |

**Other branches**
- Older tester/* and llm/* branches hold tester files and dev commits whose content reached main through later merges: the tester files are kept off main by design, and the dev work merged under new merge commits.
- app/api-snapshot (APP-1) is superseded by later API rows.
- Section 7 lists every commit, so nothing can be lost.

### 4. First task for each role on restart

**LEAD**, in this order:
1. Merge `lead/prism-prereg-a17`.
2. Resume pretraining: the section 2 checklist, outside 20:30-23:00.
3. Read the daily-refresh results since 16 Dec (top of OWNER.md, `logs/jobs/`).
4. Morning 2027 holiday check on www.nseindia.in.
5. Route P-EXPORT to TESTER.
6. K1's real-data check, then merge it.

**DEV-A**
1. R26c, the remaining blocks.
2. Then SEC-NAMES (`tasks\SEC-NAMES.md`, owner-approved 12:40).
3. Then P-ENROL, then P-CHARTS.
- Fix any P-EXPORT review findings first if they arrive.

**DEV-B**
1. N1 round 2: finish the mutation proofs F4-F6 and the report, then READY.
2. P3: add the A1.7 C2/C3 standardisation and its 2 tests, CI-equivalent (only when no pretraining runs), then READY.
3. K2c after K1 merges.

**TESTER**, queue order:
1. K2b (if not finished).
2. Finish P-EXPORT on tester/P-EXPORT 7ba6cae: mutants, then the -test and -sec reports.
3. N1 round 2, including updating the niftyindices pins in tester/N1-r1.
4. K3.
5. The L2/L3 re-checks.

**VERIFIER** (restart only if the owner starts the tab): K1 at 72330e3 (if not done), K2b, K3, N1, P3.

### 5. Pretraining launch checklist (doable in the first hour after restart)

**Conditions**
- **(a)** P2 round 4 on main: DONE (4e793aa). A real fold fails on OOM; only the smoke halves its batch.
- **(b)** `SIGNALFORGE_OHLCV_DIR` is in `.env` (owner, DONE), and the corpus matches PRISM_PREREG. Logged at launch: 3,972 series = NSE 3,132 / US 803 / indices 37; fold 2015 has 849,522 eligible windows (NSE 549,015 / US 300,347 / indices 160).
- **(c)** The `prism_pretrain_fold2015` entry is committed by the owner (ae3113a). It runs detached through run_job, with:
  - a checkpoint every <= 30 min (also each epoch);
  - throughput logged every <= 15 min;
  - the watchdog exits 75 if the 60-min mean is under 848 windows/s.

**Steps**
1. Check that no data job is running (`run_job status data_refresh_daily`, `data_refresh`) and that the time is outside 20:30-23:00. RAM >= 3 GB free, and GPU other usage < 512 MB.
2. Resume:
```
PATH="/c/Windows/System32:$PATH" .venv/Scripts/python.exe -m scripts.run_job start prism_pretrain_fold2015 --resume
```
   - `resume_args` = `--fold 2015 --i-am-lead --resume`, which continues the newest fold2015 run folder.
   - nvidia-smi lives in System32, which the Git Bash PATH lacks.
3. Report throughput at 15 and 60 min, and peak VRAM. If the 60-min mean stays under 848 windows/s, the run pauses with exit 75: report it, and the owner decides about renting a GPU.
4. When fold 2015 finishes, add `prism_pretrain_fold2016` for the owner's commit:
   - args `--fold 2016 --parent-dir <fold2015 run folder> --i-am-lead`;
   - resume_args add `--resume`;
   - later folds run after 23:00.

### 6. Calendar

| Date | What | Status |
|---|---|---|
| **Mon 28 Dec** | 2027 NSE holiday list (AF.6): without it, the 2027 fit is blocked | Not published as of 16 Dec morning; www.nseindia.in shows the CM list for 2026 only |
| **Fri 18 Dec** | Owner labels 500 items; LEAD commits the 300/100/100 split before any model sees a label | |
| **4 Jan** | Forward go-live (FORWARD_GOLIVE) | |
| **5 Jan** | Product track: work started at the latest | Started (P-EXPORT ready, R23-2b and R23-2c merged) |
| **10 Jan** | N1 cut-off (AG) | |

**Windows tasks** keep running while paused (checked 12:45, not changed):
- "LYNX daily refresh": 20:30, first run tonight;
- "LYNX daily refresh retry": 22:30;
- "LYNX data refresh": weekly, Sunday 22:00.

A failure notice is written directly under line 1 of `LYNX-team\OWNER.md`.

### 7. Commits that exist only on branches (not in main)

Generated at the stop with `git log main..<branch>` for every local branch (worktree branches included):

- `app/api-snapshot` (head 9c8b7e8, 2 commit(s) not in main):
  - 9c8b7e8 APP-1: drop committed bytecode (no .gitignore in the repo)
  - 78ffed7 APP-1: read-only FastAPI snapshot API (contract, validator CLI, tiers, disclaimer, 503s, stale flag), token helpers, import invariant, loc
- `app/snapshot-v2` (head 1ceaad2, 3 commit(s) not in main):
  - 1ceaad2 Merge main into app/snapshot-v2: create_app takes limiter, auth_service, trusted_keys_path, allow_test_keys; tests that serve the signed f
  - 06e6f0d P-EXPORT: v2 tests (fixtures, tamper, key, disclaimer, writer, atomic write, CLI), existing API tests converted to signed fixtures
  - 106467e WIP P-EXPORT: snapshot v2 verifier, signed writer (vanta/snapshot_export.py), CLI, config key paths; tests not written yet, old API tests 
- `kg/k1-tables` (head 72330e3, 2 commit(s) not in main):
  - 72330e3 K1 round 1: strict ISO dates, no self-edge for one ISIN, duplicate windows collapse, both files or neither, clean exit on bad --as-of/--na
  - f70ec33 K1: KG entities (ISIN bridge spans, loud overlaps, no nearest-span) and same_promoter_group loader (verified rows only, O-2), build job, l
- `kg/k2-edge-type` (head 7827afc, 3 commit(s) not in main):
  - 7827afc R27-K2b: corr_knn excludes same-known-sector pairs before the top 8 (PRISM_PREREG A1.2); CLI passes the sector spans and reports exclusion
  - 8912126 Merge main d10551f into kg/k2-edge-type
  - 65c7b30 K2 follow-up: write_edges validates edge_type like version (plain name, nothing created on refusal); TESTER xfail F2 removed
- `kg/k3-features` (head 67b17ac, 1 commit(s) not in main):
  - 67b17ac K3: KG event features (decayed counts and signed magnitude, days since, group and supply spillover) with coverage NaN rules and leakage te
- `lead/merge-P2` (head ec47e31, 3 commit(s) not in main):
  - ec47e31 Merge R27-P2: PRISM encoder (6 pre-norm blocks, d256, 8 heads, 4.77 M params), masked-MSE training loop (AdamW, cosine with 5% warm-up, ba
  - 3209d7a R27-P2 round 2 tester: nvidia-smi check and timeout test
  - 344f871 R27-P2 round 2 tester: torch-free gate tests, importorskip in the r1 file
- `lead/prism-prereg-a17` (head 6564906, 1 commit(s) not in main):
  - 6564906 PRISM_PREREG A1.7: clarifications approved by the owner 2026-12-16 12:40 (no frozen value changed): C1 NSE window count, the frozen 30-day
- `llm/l2-eval` (head 0c83502, 1 commit(s) not in main):
  - 0c83502 Merge main into llm/l2-eval (L1 merged)
- `llm/l3-qlora` (head d2816f9, 2 commit(s) not in main):
  - d2816f9 Merge llm/l2-eval (main with L1, L2 round 1) into llm/l3-qlora
  - 0c83502 Merge main into llm/l2-eval (L1 merged)
- `n1/constituents` (head 072d632, 13 commit(s) not in main):
  - 072d632 R27-N1: www.niftyindices.com added to the per-host certificate table (owner AL: exact string, this host only)
  - 141ac0c R27-N1 round 2: reference cycles, out-of-order supersession and dependents of a conflicted change are withheld and listed (TESTER F4-F6)
  - 06c4904 R27-N1 round 1: test for two later notices naming the same earlier one
  - 5e504c9 R27-N1 round 1: owner's superseding rules (superseded_by, conflicts listed and not applied, chains, date amendments); refuse null ISIN, bl
  - ea3288d Merge main 1a0be4c into n1/constituents
  - f1ffb90 R27-N1: end-to-end build script (discover, fetch, parse, ISIN, base by reverse reconstruction, versioned tables and report); every depende
  - b745ba3 R27-N1: base snapshot by reverse reconstruction (undo newest first, every undo and conflict reported, round-trip test)
  - 3e9528d R27-N1: symbol to ISIN on the effective date from the bhavcopy; every unresolved or ambiguous row listed, nothing guessed
  - 7923023 R27-N1: circular parser (verbatim quotes, refuses anything unreadable or ambiguous), fixtures from two real 2020 notices, pypdf text wrapp
  - 39f3ba9 R27-N1: per-host exact certificate organisation table (owner decision), no case folding
  - aaf3409 merge main d10551f into kg/k2-edge-type
  - 709919d R27-N1: N1 host guard (own allowlist, cert org check per host, R26d helpers imported), circular-feed discovery, short-range script
  - 14c4a89 R27-N1: constituents schema, point-in-time reconstruction, member-count verifier (synthetic tests; no network)
- `r27/prism-p3` (head 72bcff8, 8 commit(s) not in main):
  - 72bcff8 Merge main (P2 merged, 77fe21b) into r27/prism-p3
  - 9c6611c R27-P3: N14 matured_dates and the A1.6 invariants (truncation end to end, no LLM/KG/regime imports, absent candidate)
  - 72dd9fc R27-P3 slice D: scripts/prism_head.py synthetic smoke (edge types exactly as named, MLflow, seconds per fit, peak VRAM; real fold refused)
  - b79736d R27-P3 slice C: head training loop (30 epochs, AdamW, clip 1.0, dates shuffled by seed, 5x5 seeds) and the head manifest chained to the en
  - e6970a8 R27-P3 slice B2: R-GAT in plain PyTorch (relation-specific attention, 2 layers, hidden 64, 4 heads, residual, layer norm, identity-like st
  - ecb0d4c R27-P3 slice B1: ridge warm start (alpha 10) and ListNet loss; P3 test files collect without torch and skip by name (listed)
  - 1f775e6 Merge r27/prism-p2 (round 4) into r27/prism-p3
  - 0c5683b R27-P3 slice A: head node features (z from the frozen encoder, training-fold-only imputation and winsorisation, gain); tests first
- `row26c/incremental-rebuild` (head 53f0696, 3 commit(s) not in main):
  - 53f0696 R26c: delivery block daily path (21-row window, stale-file and gap fallbacks) equal to the full rebuild
  - 2a209bf Merge main into row26c/incremental-rebuild
  - 0ad33d5 R26c: shared incremental contract (watermark, changed-symbols file) and adjust_prices daily path equal to a full rebuild
- `tester/K1` (head 1eb6a34, 2 commit(s) not in main):
  - 1eb6a34 K1 tester edge cases (xfails pin open defects)
  - f70ec33 K1: KG entities (ISIN bridge spans, loud overlaps, no nearest-span) and same_promoter_group loader (verified rows only, O-2), build job, l
- `tester/K1-r1` (head bf1918b, 3 commit(s) not in main):
  - bf1918b K1 tester round 1: defect marks removed, strict-date, same-ISIN, both-files tests
  - 72330e3 K1 round 1: strict ISO dates, no self-edge for one ISIN, duplicate windows collapse, both files or neither, clean exit on bad --as-of/--na
  - f70ec33 K1: KG entities (ISIN bridge spans, loud overlaps, no nearest-span) and same_promoter_group loader (verified rows only, O-2), build job, l
- `tester/K2` (head e7da453, 2 commit(s) not in main):
  - e7da453 K2 tester: tie-break and 100-valid-returns boundary tests
  - 97793ff K2 tester edge cases (1 strict xfail pins a look-ahead on a misaligned returns index)
- `tester/K2-edge-type` (head b9b7437, 2 commit(s) not in main):
  - b9b7437 K2-edge-type tester: any-shape bad names, accepted types, no overwrite
  - 65c7b30 K2 follow-up: write_edges validates edge_type like version (plain name, nothing created on refusal); TESTER xfail F2 removed
- `tester/K2b` (head c782465, 4 commit(s) not in main):
  - c782465 K2b tester: same-sector exclusion edge cases
  - 7827afc R27-K2b: corr_knn excludes same-known-sector pairs before the top 8 (PRISM_PREREG A1.2); CLI passes the sector spans and reports exclusion
  - 8912126 Merge main d10551f into kg/k2-edge-type
  - 65c7b30 K2 follow-up: write_edges validates edge_type like version (plain name, nothing created on refusal); TESTER xfail F2 removed
- `tester/L1` (head c5da403, 1 commit(s) not in main):
  - c5da403 L1 tester edge cases (8 strict xfail pin open defects)
- `tester/L1-r1` (head 69a3edc, 1 commit(s) not in main):
  - 69a3edc L1 tester round 1: fixed defects now plain tests, resume on the real-backend path still unchecked
- `tester/L2` (head 39d7102, 2 commit(s) not in main):
  - 39d7102 L2 tester: tests for the three surviving mutants
  - ad8f415 L2 tester edge cases (5 strict xfail pin open defects)
- `tester/L3` (head feca7c0, 2 commit(s) not in main):
  - feca7c0 L3 tester: tests for the surviving mutants (short last group, epoch order, grad clip)
  - 84309af L3 tester edge cases (4 strict xfail pin open defects)
- `tester/N1` (head 609ae33, 10 commit(s) not in main):
  - 609ae33 N1 tester: quote context test
  - daa747e N1 tester: reconstruction, round-trip property, URL/cert guard, parser edge cases
  - f1ffb90 R27-N1: end-to-end build script (discover, fetch, parse, ISIN, base by reverse reconstruction, versioned tables and report); every depende
  - b745ba3 R27-N1: base snapshot by reverse reconstruction (undo newest first, every undo and conflict reported, round-trip test)
  - 3e9528d R27-N1: symbol to ISIN on the effective date from the bhavcopy; every unresolved or ambiguous row listed, nothing guessed
  - 7923023 R27-N1: circular parser (verbatim quotes, refuses anything unreadable or ambiguous), fixtures from two real 2020 notices, pypdf text wrapp
  - 39f3ba9 R27-N1: per-host exact certificate organisation table (owner decision), no case folding
  - aaf3409 merge main d10551f into kg/k2-edge-type
  - 709919d R27-N1: N1 host guard (own allowlist, cert org check per host, R26d helpers imported), circular-feed discovery, short-range script
  - 14c4a89 R27-N1: constituents schema, point-in-time reconstruction, member-count verifier (synthetic tests; no network)
- `tester/N1-r1` (head 4e28193, 12 commit(s) not in main):
  - 4e28193 N1 tester round 1: defect marks removed, superseding edge cases (3 xfail pins)
  - 06c4904 R27-N1 round 1: test for two later notices naming the same earlier one
  - 5e504c9 R27-N1 round 1: owner's superseding rules (superseded_by, conflicts listed and not applied, chains, date amendments); refuse null ISIN, bl
  - ea3288d Merge main 1a0be4c into n1/constituents
  - f1ffb90 R27-N1: end-to-end build script (discover, fetch, parse, ISIN, base by reverse reconstruction, versioned tables and report); every depende
  - b745ba3 R27-N1: base snapshot by reverse reconstruction (undo newest first, every undo and conflict reported, round-trip test)
  - 3e9528d R27-N1: symbol to ISIN on the effective date from the bhavcopy; every unresolved or ambiguous row listed, nothing guessed
  - 7923023 R27-N1: circular parser (verbatim quotes, refuses anything unreadable or ambiguous), fixtures from two real 2020 notices, pypdf text wrapp
  - 39f3ba9 R27-N1: per-host exact certificate organisation table (owner decision), no case folding
  - aaf3409 merge main d10551f into kg/k2-edge-type
  - 709919d R27-N1: N1 host guard (own allowlist, cert org check per host, R26d helpers imported), circular-feed discovery, short-range script
  - 14c4a89 R27-N1: constituents schema, point-in-time reconstruction, member-count verifier (synthetic tests; no network)
- `tester/P-EXPORT` (head 7ba6cae, 4 commit(s) not in main):
  - 7ba6cae P-EXPORT tester: log untouched, TEST key policy, verify-first, atomic write, writer content (parked, review unfinished)
  - 1ceaad2 Merge main into app/snapshot-v2: create_app takes limiter, auth_service, trusted_keys_path, allow_test_keys; tests that serve the signed f
  - 06e6f0d P-EXPORT: v2 tests (fixtures, tamper, key, disclaimer, writer, atomic write, CLI), existing API tests converted to signed fixtures
  - 106467e WIP P-EXPORT: snapshot v2 verifier, signed writer (vanta/snapshot_export.py), CLI, config key paths; tests not written yet, old API tests 
- `tester/R20-1` (head c2ee1b1, 1 commit(s) not in main):
  - c2ee1b1 R20-1 tester edge cases
- `tester/R20-5` (head 847e3a3, 1 commit(s) not in main):
  - 847e3a3 R20-5 tester edge cases
- `tester/R20-6` (head bd5a998, 1 commit(s) not in main):
  - bd5a998 R20-6 tester edge cases
- `tester/R21-2` (head b4c9f03, 1 commit(s) not in main):
  - b4c9f03 R21-2 tester edge cases
- `tester/R21-5` (head ea34fc4, 2 commit(s) not in main):
  - ea34fc4 R21-5 tester: part B edge cases (entry on ex-date, 252-session look-back boundary, two ex-dates, both lists, cutoff boundary, M2 variant m
  - 33f7966 R21-5 tester: edge cases for the tagged M3 re-run (cap boundaries, delisted symbol, argument rules, report comparison)
- `tester/R26d` (head 9c0d92e, 1 commit(s) not in main):
  - 9c0d92e R26d tester edge cases and security checks (3 strict xfail pin open defects)
- `tester/R26d-r1` (head 4a3dfe0, 1 commit(s) not in main):
  - 4a3dfe0 R26d tester round 1: defect marks removed, redirect fuzz, port/userinfo refused
- `tester/R26d-r2` (head 4c684ce, 1 commit(s) not in main):
  - 4c684ce R26d tester round 2: ALLOWED_HOSTS checks
- `tester/R27-P2` (head 1056d6a, 1 commit(s) not in main):
  - 1056d6a R27-P2 tester edge cases (4 strict xfail pin open defects)
- `tester/R27-P2-r1` (head 082ba3f, 1 commit(s) not in main):
  - 082ba3f R27-P2 round 1 tester: resume, run-dir, later-fold training set, checkpoint load
- `tester/R27-P2-r2` (head 3209d7a, 2 commit(s) not in main):
  - 3209d7a R27-P2 round 2 tester: nvidia-smi check and timeout test
  - 344f871 R27-P2 round 2 tester: torch-free gate tests, importorskip in the r1 file

---

## STOP OF 2026-12-10 (written by LEAD on the owner's STOP FOR THE WEEK; newest first, older sections follow unchanged)

Team: LEAD, DEV-A, DEV-B (restarted 2026-12-10 for PRISM), TESTER. All roles stopped with nothing uncommitted. NO job is running. Nothing was pushed, and no branch or data was deleted. The full trail of decisions is `logs/agent_team_decisions.md`. The live board is `LYNX-team\` (copied to `docs/team/board/` in this commit).

### 1. Progress this week
- **Forward log (B1)**: built and rehearsed on real data.
  - Rehearsal run 20261210_100422 passed all 13 steps: 2026 models fitted twice with identical prediction fingerprints, January 2026 calibration, four September 2026 weeks decided including a holiday week, matured, chain verified.
  - Gated arms published nothing in four weeks (min p 0.0077 vs a BH bar of about 0.0017), consistent with M4 NO-GO; ungated publishes 10 per run.
  - The Kish ESS precision fix (R25-4) is in, with FORWARD_PREREG amendment 1 (562095f).
- **Daily data update (R26, owner row)**: merged and run for real.
  - Run 20261210_222602: 35.4 min, exit 0, history guard PASSED. Data are now to 2026-12-10. The owner accepted 40 min for now.
  - The 2026 NSE holiday list was committed (f9ab364, from NSE/CMTR/71775 + 72260, mechanically checked against the bhavcopy files).
  - The corporate-actions scan can no longer stall (R26b: a 60 s total deadline per request, proved on real plain and TLS sockets).
- **Security**:
  - user store with per-user crypto-shred keys (R23-1b);
  - one log scrubber switched on for the API and every job child (R23-2a);
  - a Windows key-store race found and fixed (content-digest stamp);
  - database passwords rotated inside Postgres and Neo4j, every port on 127.0.0.1 only (owner item R, 17/17 PASS).
- **PRISM track**:
  - the pre-registration was approved by the owner (R27-P0, D1-D6 as proposed; D6: Yahoo US data for local unlabelled pretraining only, never committed or redistributed, A4 decides before any commercial release);
  - the labeling guide and tool were merged, with the owner-approved items marked;
  - the 500-item sample was drawn at `data/labeling/items.csv` (git-ignored; 50 double, kept out of the 20-item warm-up).

### 2. Merged to main this week (first parent, newest first)
1d4f7d2 R27-P0 · 35dcefa labeling guide approved items · f9ab364 2026 holidays · 2b6e73b R23-2a · 267b19c R27-L0 · eeb7969 R26b · d2b71cd owner job list (daily job, weekly 4 h step limit) · b75cdb7 R26 · bc49dfd R23-1b · 57ac3f9 R24-5 · c6a5fce owner job list (rehearsal 2026) · 68e3134 R24-4 · 75c25d9 R23-0c · 271f400 R23-1c · 562095f FORWARD_PREREG amendment 1 · 97b90b3 R25-4 · d69ff5e owner job list · 816b9cc R25-6 · ff78fd9 R23-0b · 036dca6 R25-2 · 887a637 R23-1a · 1ac657a R25-5, plus this handover commit.
Every merge had TESTER APPROVED for the exact head, LEAD security CLEAR, and the CI-equivalent run passing on a scratch merge.

### 3. Open branches
| Branch @ head | State |
|---|---|
| row23/rate-limits @ 32fb10a | R23-2b WIP (DEV-A). Rate limits; Redis integration tests not run (no Redis up). Not reviewed. State note: reports/R23-2b-dev.md |
| app/api-snapshot @ 9c8b7e8 (2026-12-07) | old; superseded by the merged APP-1 work; kept, not deleted |
| tester/R20-1, R20-5, R20-6, R21-2, R21-5 (Nov) | old tester branches whose work reached main by other routes; kept |
All other dev and tester branches of this week are merged.

### 4. The owner's pending items
- None blocking.
- Optional: register the two Windows tasks "LYNX daily refresh" (20:30) and "... retry" (22:30). The commands are in OWNER.md item Z; the XML is in LYNX-team\schtasks\. The weekly "LYNX data refresh" is re-enabled.
- At the turn of the year: the NSE 2027 holiday circular (not published as of 2026-12-10). The daily run and the forward log refuse 2027 days until it is filled and checked. Then fit the 2027 models after the 2027-01-03 refresh, record the hashes, build the calibration file, and go-live waits for the owner's go.

### 5. First task for each role on restart
- **DEV-A**: finish R23-2b (rate limits; tasks/R23-2.md part 2b; WIP 32fb10a), send READY, then R23-2c passkeys (py_webauthn approved: pinned, pip-audit clean).
- **DEV-B**: R27-P1, the PRISM data pipeline only (float16 per-ticker arrays, lazy windowing, fold-boundary split, N14 and leakage tests; no training), per docs/vanta/PRISM_PREREG.md §6. The US path goes in .env as SIGNALFORGE_OHLCV_DIR. MLflow is approved for P2 only.
- **First free developer**: R26c, the incremental daily rebuild (tasks/R26c.md; target under 15 min; equivalence with a full rebuild proved by tests; LEAD's real-data equivalence check after the merge).
- **TESTER**: review R23-2b when READY, then R27-P1.
- **LEAD**: review in arrival order. Before every merge run the scrubber/IO checklists where relevant: hostile timing, straddle at every cut with whitespace-terminated padding, fail-closed, and network deadlines on a real loopback server. No merge to main while a forward-log job runs. Gate the commit command itself on the RAM figure (a breach on 2026-12-10 is logged).

### 6. Lessons of this week (all in the decision log)
- Tests with fakes missed real-socket behaviour (R26b), worktree junctions (R27-L0) and Windows mtime granularity (Vault race). Check real I/O behaviour where it matters.
- Twice a probe artifact (padding glued to a keyword) faked scrubber leaks. Padding must end in whitespace.
- Scratch folders get a fresh name, an exists-guard and an ancestry check (a reused name once tested the wrong merge).
- The daily path needed the current year's holiday list, which no brief foresaw. A new data path needs a "what does day one need" check.

## STOP OF 2026-11-16 (written by LEAD on the owner's STOP FOR TODAY; newest first, the 2026-11-13 handover follows unchanged)

Lean mode today: LEAD, DEV-A, TESTER. All loops are stopped. NO job is running. Nothing was pushed, no branch or data deleted. Nothing from row 21 has been applied to data.
main = d894e5c (team restart: lean-mode team scripts, stage queue rows 20-22) plus this handover commit. NOTHING ELSE WAS MERGED TODAY: no task had all three reviews.

### 1. Owner's order of 2026-11-16 and where each step stands
1. data_refresh rerun: NOT DONE. Three runs failed at the same downstream step (corporate-actions refresh), each on transient NSE timeouts: 20261115_220002 (the owner's Sunday scheduled task; 3 symbols), 20261116_131529 (19 symbols), 20261116_143635 (1 symbol, SUMIT). One failed symbol in about 2,300 stops the chain; a pass takes about 80 minutes. The nine raw ingesters did succeed: raw sources are on disk to 2026-11-13 (fno_ban 2026-11-16, announcements 2026-11-15). Adjusted prices, universe and features still end 2026-11-09. The fix is task R20-12 (below). `--start` is still 2026-11-09 on purpose (it is also the corporate-actions refresh-from date); move it to 2026-11-13 only after a run passes.
2. Row 21 (owner decision A: 297 price-consistent changes approved in 288 symbols; 44 held, listed with reasons in OWNER.md section 3): apply step and guard extension are built and waiting for review (R21-3, R21-4). Not applied.
3. M3 data-corrected re-run + affected-trade count: tooling built, waiting for review (R21-5). Not run.
4. App track: queue rows 22a/22b/22c added; brief APP-1 written (FastAPI read-only snapshot). Not started by DEV-A.
Also done: row 20 status in STAGE_QUEUE.md updated; tools\team\setup-team.ps1 and launch-team.ps1 committed (d894e5c).

### 2. Unmerged work (every branch below is kept; none is merged)
| Task | What | Branch @ head | Tester branch | Dev | Test | Security (LEAD) | Verify |
|---|---|---|---|---|---|---|---|
| R20-12 | Corporate-actions refresh retries only its failed symbols (2 more rounds) | row20/refresh-retry-failed @ 92526cb | tester/R20-12 @ 16ef1d5 | READY | APPROVED | CLEAR | MISSING |
| R21-3 | Row 21: build the approved file (297) and apply only parser-derived fields | row21/apply-reparse @ f04da58 | tester/R21-3 @ 6aa210b | READY | APPROVED | CLEAR | MISSING |
| R21-4 | History guard `--expected-reparse` | row21/guard-reparse @ 483f315 | tester/R21-4 @ 6fcff28 | READY | APPROVED | CLEAR | MISSING |
| R21-5 | M3 datafix re-run tooling (tag `datafix`, `--data-end` cap) + affected-trade count | row21/m3-datafix-rerun @ 7ebdc52 | - | READY | MISSING | MISSING | MISSING |
| R20-11 | NSDL FPI step in data_refresh + two R20-10 follow-up warnings (owner decision B) | not started (brief written) | - | - | - | - | - |
| APP-1 | FastAPI read-only signal snapshot (queue row 22a) | not started (brief written) | - | - | - | - | - |
Why nothing merged: in lean mode TESTER also writes the verifier report (`reports\<ID>-verify.md`); it wrote the test reports but no verify report, although BOARD.md asked for it from 16:10. LEAD does not merge with a review missing. Briefs: LYNX-team\tasks\ (copied to docs/team/board/tasks/). Reports: LYNX-team\reports\.
Low findings logged for a small follow-up task after the merges (not blocking): R21-3: refuse a `symbol` that is not a plain file stem (tester xfail test waits for it); tighten the in-code comparison for null-typed columns. R20-12: a symbol whose file vanishes before its retry is counted "recovered" (tester xfail test waits for it); a dangling comment line.

### 3. Found today (not in the 2026-11-13 handover)
- Three Windows scheduled tasks exist: "LYNX data refresh" (ran Sun 2026-11-15 22:00), "LYNX paper log" (ran Mon 2026-11-16 08:50), "LYNX publication monitor". LEAD touched none of them.
- The scheduled paper log CRASHED (`ValueError: No objects to concatenate`, run_m1b.build_candidates) because adjusted prices ended 2026-11-09. It appended NO row (`data/processed/paper_log/runs.jsonl` unchanged since 2026-11-09); it wrote a model refit under `data/processed/paper_log/models/`. Its staleness check looks at the raw bhavcopy, not the adjusted prices: a small fix to brief later.
- It will fire again Monday 2026-11-23 08:50 and would then append a permanent row, before the six backfill weeks and, if row 21 is not applied by then, on uncorrected prices. Owner decides whether to disable it (command in OWNER.md).
- The Sunday data_refresh task will fire again 2026-11-22 22:00 and will fail at the same step unless R20-12 is merged first. It is harmless when it fails (files of failed symbols untouched, nothing downstream runs).
- M3 caches (candidates, labels, features, regime) are keyed by code and file stat, and a tagged run wrote labels into the shared `m3/labels_hold` and read candidates from `m1b/`: R21-5 isolates the tagged run and caps sessions at the original run's last session, so the re-run differs from the record only in the corrected data.

### 4. LEAD's choices today that the owner may overrule (also in OWNER.md)
- data_refresh `--start` = last date for which the WHOLE chain passed (kept at 2026-11-09), not the newest raw file.
- M3 data-corrected re-run: committed tuned hyperparameters, no re-tune; last decision date 2026-09-30; sessions and prices capped at the original run's last session.
- After row 21, breadth history will change (computed from every member's adjusted close): one guard run with breadth exempt + compare report, as decided for breadth on 2026-11-12; the weekly guard then needs a new snapshot (owner's `--force`).
- Guard rule for the universe after row 21: only AVG_TURNOVER may differ (float product of adjusted close and volume); LEAD will bound it with a before/after comparison. Keep a copy of `data/processed/universe/` and the breadth file BEFORE applying.
- APP-1: four provisional points (Lite = counts only; Max watchlist without rules for rejected names; bearer tokens stored as hashes, passkeys later; disclaimer text naming M3 NO-GO). No stop/target fields: hold-to-horizon has none.

### 5. Next, in order (on the owner's restart)
1. TESTER: write `R20-12-verify.md` (92526cb), `R21-3-verify.md` (f04da58), `R21-4-verify.md` (483f315); then test + verify for R21-5 (7ebdc52). Or the owner tells LEAD to do the verifier's checks. LEAD: security review of R21-5.
2. LEAD: merge R20-12 (+ tester/R20-12), then start `data_refresh` (about 1.5-3 hours with the rebuilds; RAM gate 2 GB); confirm the guard passes at its end; then set `--start` to 2026-11-13 in the job entry (owner commits the allowlist).
3. LEAD: merge R21-3 and R21-4 (+ tester branches). Run `build-approved` to the committed file `docs/agent-team/corrections/2026-11-16_row21_approved_reparse.json` (expect 297 / 288 symbols / 44 held), commit it. Copy the universe directory and the breadth file to `logs/row21/before/`. Add job entries (apply, guard with `--expected-reparse`, one-run guard with breadth exempt) with the Edit tool; owner commits the allowlist. Then: apply (expect 288 applied, 0 failed) -> adjust_prices -> universe -> delivery, pledging, circuits, fno, flows, breadth -> guard -> compare_breadth report -> universe comparison.
4. LEAD: merge R21-5, add the `m3fix_*` job entries from its report, run the datafix re-run (`--tag datafix --end 2026-09-30 --data-end <original last session>`), the report (`logs/m3_report_datafix.md`; `logs/m3_report.md` untouched) and the affected-trade count. Then STOP for the owner.
5. DEV-A in parallel: R20-11, then APP-1. Then the small follow-up task for the low findings, and the paper-log staleness check.
6. Paper-log backfill: only after row 21 is applied AND on the owner's explicit go (decision C).

### 6. The owner's open items
- Nudge TESTER for the verify reports, or hand the verifier's checks to LEAD (OWNER.md item 00).
- Restart the DEV-A tab (long context; its handoff is in reports\R21-5-dev.md).
- Decide whether to disable the "LYNX paper log" scheduled task before 2026-11-23 08:50.
- Confirm or change the choices in section 4.
- Later: commit `scripts\jobs.json` whenever LEAD reports an allowlist edit (none is pending today: the file is unchanged).

---

## HANDOVER OF 2026-11-13 (written by LEAD, 2026-11-13, on the owner's WRAP-UP AND STOP)

Team: LEAD, DEV-A, DEV-B, TESTER, SECURITY, VERIFIER, each in its own tab and worktree (set-up scripts in `tools/team/`).
All loops are stopped. No job is running. Nothing was pushed, no branch was deleted, no data was deleted.
The board as it stood at the stop is in `docs/team/board/` (BOARD.md, STATE.md, OWNER.md, DECISIONS-OWNER.md, `tasks/`, `handover/`). The full decision record is `logs/agent_team_decisions.md` (git-ignored, in the main checkout).

## 1. Progress

Overall build (30 stages = v6 stages 1-26 plus 13A, 13B, 13C, 13M): about 40% by effort. This is LEAD's estimate, not a measured figure.
- Done (17): stages 1-9, 10 (closed with the known flows publication-timing and DII gaps), 12, 13, 13A, 13B, 13C, 14, 16.
- In progress (2): stage 11 (ban and circuit gates only), 13M (M1, M1b, M2, M3 all NO-GO; the forward paper log is the only live evidence path).
- Not started (11): stage 15 and stages 17-26.
- By stage count that is 57%; it is weighted down because the unstarted stages are the heavy ones and the gate has no GO.

Queue rows (`docs/agent-team/STAGE_QUEUE.md`): 1-18 ticked except the publication-monitor rows 12 and 12a. Row 19 (forward paper log) has its tooling but no logged week. Row 20 (data catch-up) is done except one clean run of `data_refresh` and the paper-log backfill. Row 21 (split/bonus parser correction) is half done and waits for the owner.

## 2. What is merged (main, in order)

Every task below passed TESTER, SECURITY and VERIFIER on the head named, and LEAD ran the invariant suite on main afterwards (825 passed each time).

| Task | What | Reviewed head | On main at |
|---|---|---|---|
| R20-4 | Read-only report on unexplained >20% moves and top-200 exposure | f6deaac | 07cf8cc |
| R20-1 | Corporate-actions refresh mode (`--refresh-from`, `--symbols`), audit script | e781c8f | cafdf68 |
| R20-3 | Owner-approved correction script (AASTHA bonus + 112 pre-cutoff dividends) | 41cb950 | 606d73d |
| R20-5 | `run_data_refresh` follow-ups (manifest-failed check, stale re-serve excuse, range keys) | 162bccd | a10686b |
| R20-2 | History guard: empty-column tolerance, `--expected-changes`; refresh keeps stored schema; process-wide NSE rate limiter | 8cbe2db | 5b403b7 |
| R20-6 | Paper-log backfill wrapper (NOT run on real data) | abaeab5 | dd403e5 |
| (lead) | Team tools: `tools/team/`, `scripts/start_lead.ps1` | - | bdb9ee5 |
| R20-7 | History guard: `--expected-fills` (circuits late fills), `--exempt-dataset` | c40d643 | 3d02c5b |
| R20-8 | Breadth before/after comparison with the owner's STOP rule | d80327c | 28448dd |
| R21-1 | Parser fix: face-value splits in "Re"/short wordings get a factor; non-equity bonus gets none. No stored data changed | 2c9edf7 | 28448dd |
| R20-9 | `data_refresh --downstream` chain (corporate actions, adjust, universe, feature blocks, guard last) | 972d89f | 91790e9 |
| R21-2 | Read-only proposal of corporate-action factor changes with ex-date price evidence | 23597ce | ead0771 |
| R20-10 | `data_refresh`: range-chunk step starts after the newest chunk; superseded overlap refusals excused | 398e3c5 | 21962b7 |

Data work done by LEAD through the job runner (all recorded with run ids in the decision log):
- Nine raw sources brought to 2026-11-09 (eight of them now to 2026-11-11). FII/DII forward capture cannot be backfilled; 2026-09-30..2026-11-08 stays missing and flagged.
- Corporate actions refreshed (163 new actions); owner-approved correction applied (113 rows: AASTHA bonus 2026-09-28 factor 0.5 and 112 dividends).
- `adjust_prices`, universe, delivery, pledging, circuits, F&O, flows, breadth rebuilt to 2026-11-09.
- History guard (cutoff 2026-09-29, Postgres indicators skipped by owner decision): PASSES with 1,475 allowed differences, all of owner-approved kinds: 5 symbols with a new action after the cutoff (BLSE, BUILDPRO, CONCORDBIO, MOLDTECH, MOLDTKPAC), 13 empty-column type changes, 114 from the approved correction (113 rows + AASTHA's adjusted prices), 1,343 circuits late fills (band columns on 2026-09-28 and 2026-09-29 only).
- Breadth: rebuilt under the owner's one-time exemption; comparison with the kept old file shows 0 history differences (7,934 dates before 2026-09-30 identical).
- No block listed any orphan symbol file.
- Combined Stage 10 verifier: 4 of 5; flows fails only on the known publication-timing check.

## 3. Open branches

There is NO unreviewed work on any branch. Every task branch is merged. The only branches not merged into main are four superseded tester branches, each replaced by a later `-r2` branch that IS merged; they are kept, not deleted:

| Branch | Head | Status |
|---|---|---|
| tester/R20-1 | c2ee1b1 | superseded by tester/R20-1-r2 (merged) |
| tester/R20-5 | 847e3a3 | superseded by tester/R20-5-r2 (merged) |
| tester/R20-6 | bd5a998 | superseded by tester/R20-6-r2 (merged) |
| tester/R21-2 | b4c9f03 | superseded by tester/R21-2-r2 (merged) |

Uncommitted in the main checkout, left for the owner as he decided: `scripts/jobs.json` (job entries added since 88dd5a5: history guard, corporate-actions refresh and correction, adjust_prices, universe and feature rebuilds, data_refresh, the one-run breadth guard entry) and `docs/agent-team/STAGE_QUEUE.md` (row 20 status, new row 21). The shell guard stops LEAD from staging the allowlist.

Worktrees: `LYNX_V1-devA` (row21/reparse-proposal, clean), `LYNX_V1-devB` (row20/refresh-announcements-range, clean), `LYNX_V1-test`, `-sec`, `-verify` (detached at 398e3c5, clean).

## 4. Blockers

- OWNER item 0, circuits guard failure: RESOLVED. The owner chose A (2026-11-12); the narrow guard extension (R20-7) is merged and the guard passes with the 1,343 late fills listed as approved. Breadth (A2) is also done with 0 history differences. Nothing is blocked on item 0 any more.
- OWNER item 1, split-parser bug: OPEN, waiting for the owner. The parser is fixed (R21-1) but no stored data has changed. The proposed list is `logs/row21/proposed_changes.md` and `.json` (sha256 544381d44a1689dc630cb79fd0e74650f26a65e27fe025849f1d4c30095109ef): 341 changes in 331 symbols: 337 splits gain a factor (164 at 0.1, 105 at 0.2, 62 at 0.5, 6 others), 4 non-equity bonuses lose theirs (ZEEL 2014-03-03, DRREDDY 2011-03-17, NTPC 2015-03-20, COROMANDEL 2012-07-13). Price check: 297 consistent, 1 inconsistent (JINDALSTEL 2008-01-21, ratio 0.1465 against 0.2), 43 without a usable price. Until this is applied, adjusted prices for those symbols carry fake split-day drops, and M1, M1b, M2, M3 ran on them.
- `data_refresh` has not completed a run. Its first run failed at the announcements step; the fix (R20-10) is merged; the rerun is not done. Adjusted prices, universe and features end 2026-11-09 while eight raw sources end 2026-11-11.
- Machine: 16 GB laptop. Free RAM fell under the 3 GB gate several times and to 0.5 GB once; commits (the hook runs the full invariant suite) and jobs waited. The machine also slept for hours several times.

## 5. The owner's pending decisions

A. Row 21 changes list: approve all 341 (LEAD's recommendation), or the 297 price-consistent lines only, or name exclusions.
B. FII flows end 2026-09-25 because the NSDL monthly files are not in the row-20 source list: add `data.ingest_nsdl_fpi` to `data_refresh`? LEAD recommends yes, as its own reviewed step.
C. Paper-log backfill (six weeks: 2026-10-01, 10-09, 10-16, 10-23, 10-30, 11-08): the owner's order is "not before row 21 is merged and re-adjusted"; it then needs an explicit go, because its rows are permanent.
D. Commit `scripts/jobs.json` and `docs/agent-team/STAGE_QUEUE.md` (the owner said he would do this himself).
E. Standing choices that hold until changed: no rebases (task branches merge main); a tab with an empty queue stops cycling; LEAD stops its loop when waiting only on the owner; Docker/Postgres stays down and the indicators table is out of scope.

## 6. First task for each role on restart

- LEAD: read `docs/team/board/OWNER.md` and the end of `logs/agent_team_decisions.md`. Check free RAM (2 GB gate) and that no job runs; rerun the `data_refresh` job (about 1 hour; `--start 2026-11-09`; the announcements step should now start at 2026-11-10) and confirm the guard passes at its end. Then, on the owner's answer to A, write briefs R21-3 onward: (1) apply step that changes ONLY the parser-derived fields of approved rows; (2) guard extension admitting exactly the approved rows and their symbols' adjusted columns; (3) re-adjust and rebuild; (4) M3 report re-run on corrected data with `docs/vanta/M3_PREREG.md` unchanged, labelled "data-corrected re-run", original report kept; (5) count of M1-M3 trades and candidate weeks that touched an affected symbol-date.
- DEV-A: R21-3 (the apply step), once LEAD has written the brief after the owner's approval. Until then nothing.
- DEV-B: a small follow-up to R20-10 from the reviews: in `scripts/run_data_refresh.py` ignore, with a WARNING, a chunk file whose end date is today or later (a stray future-dated file would make the announcements step report "already current" forever), and log a WARNING when `--start` falls in a hole before the newest chunk. Tests first. LEAD writes the brief.
- TESTER, SECURITY, VERIFIER: nothing is waiting. Take the oldest READY dev report whose head SHA has no report of yours, as in `roles/`.
- Everyone: every commit runs the full invariant suite in the pre-commit hook (2-4 minutes); check for a running pytest and 3 GB free RAM first; never bypass it. Only LEAD runs jobs or writes under `data/`.

## 7. Known limits worth remembering

- The history guard trusts the files it is given (`--expected-changes`, `--expected-fills`) and its `--exempt-dataset` flag. LEAD passes only the two committed files under `docs/agent-team/corrections/`; the breadth exemption was used for exactly one run (20261112_112406) and its job entry must not be run again.
- The guard snapshot was taken with `--skip-db`: the Postgres indicators table is neither guarded nor rebuilt.
- `data_refresh` checkpoint: a same-day rerun skips completed downstream steps; use `--restart-downstream` if the ingesters added files in between. Its `--start` argument lives in the job entry and must be moved forward before each weekly run.
- The job runner once recorded a finished guard run as "died"; a rerun gave exit 0. A background wait can be stopped by the terminal under memory pressure without affecting the detached job; read the result with `run_job.py status`.
