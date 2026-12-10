# LYNX tab-team handover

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
