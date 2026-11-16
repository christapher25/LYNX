# OWNER (only what the owner must decide or do; LEAD keeps this current)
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
