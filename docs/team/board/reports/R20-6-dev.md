Task: R20-6
Role: DEV-B
Branch: row20/paper-log-backfill (from main 5b403b7)
Head SHA: abaeab5
Result: READY
Date: 2026-11-11 (Round 1)

## Commands run
- python -m pytest tests/test_run_paper_log_backfill.py -q -> 15 passed. Before the script existed: collection ImportError.
- Pre-commit hook: tests/invariants 825 passed.
- Real data, read only: python -m scripts.run_paper_log_backfill --dry-run (no child, nothing written, no jsonl, no logs\ file created).

## Dry-run week list (decisions log is empty today; latest complete decision date 2026-11-08)
6 weeks, all would_run: 2026-10-01, 2026-10-09, 2026-10-16, 2026-10-23, 2026-10-30, 2026-11-08.
Note for LEAD/owner: 2026-11-08 is a Sunday special session (it is the last session of ISO week 45 in the calendar), and 2026-11-09 exists in the data, so that week is late too; this is the paper log's own calendar, not a choice of the wrapper.

## Tests (tests/test_run_paper_log_backfill.py)
T1 order + exact child args + jsonl lines with the statement; T2 middle week already logged is skipped; T3 refusal stops, third never runs, rerun resumes at the refused week; T4 exit 0 with no rows -> failed, exit 0 with late False while a later session exists -> failed; T5 --dry-run runs nothing and writes nothing, lists already_logged / would_run; T6 --from after the latest complete week = nothing to do, --to limits, --from inclusive; T7 weeks follow rpl._weekly / trading_sessions / P.latest_complete_decision_date (patched in the paper-log module), NaT or an exception in the calendar -> exit 1 before anything runs; T8 nothing under the paper-log dir is touched (mtimes), plus a test of the default lookups against a tmp decisions.jsonl, plus a source-conventions test (no print, no append_decisions, no unlink).

## Mutation proofs (each applied, run, restored with git checkout, git status clean)
- M1 keep going after a refusal -> test_t3_refusal_stops_and_rerun_resumes fails.
- M2 drop --allow-late from the child args -> test_t1_runs_each_week_in_order_with_allow_late fails.
- M3 skip the post-run row check -> test_t4_exit0_without_rows_is_failed and test_t4_exit0_with_late_false_is_failed fail.
- M4 run already-logged weeks -> test_t2, test_t3 and test_t5 fail.

## Functions used
- Calendar: scripts.run_paper_log.trading_sessions + rpl._weekly (-> report_nel_coverage.weekly_decision_dates), vanta.paper_log.latest_complete_decision_date (same call as run_paper_log.main).
- "Already logged": vanta.paper_log.read_decisions(rpl.LOG_DIR), the test run_decide uses before it appends (decision_date present). Rows for the post-run check come from the same function.
- Child: [sys.executable, -m, scripts.run_paper_log, --decision-date D, --allow-late], cwd = config.PROJECT_ROOT, one at a time.

## Job line for LEAD (after the owner confirms; do NOT run without --dry-run unless that is intended: it trains models and appends permanent rows)
python -m scripts.run_paper_log_backfill            (defaults --from 2026-09-30, to the latest complete week)
Record: config.LOG_DIR\paper_log_backfill.jsonl (one line per run: decision_date, status logged|refused|failed, child exit code, UTC start/end, the fixed statement). Exit 0 only if every week is logged or already logged; on a refusal it stops and a rerun resumes there.
Runtime: not measured (I did not run the child). From the paper-log code: the first week (2026-10-01) is the quarterly refit date for Q4, so ensure_model trains the live B1 for h=20 and h=60 (5 seeds each) once; later weeks reuse models and only score the week plus the outcomes stage, so they should be far shorter. Treat the first week as the long one.

## Differences from the brief
- Weeks after a stop are recorded in the summary as not_attempted (not in the jsonl).
- jsonl lines are written only for weeks that were run (not for already_logged weeks).
- If the latest equity session is unknown the post-run check fails the week (cannot verify the late flag).
- No edit to scripts/run_paper_log.py or vanta/paper_log.py; nothing under data\ written.

## Round 1 (DEV-B, 2026-11-11)
Head abaeab5 = 2c5caeb + one commit. Result: READY. (Delayed by free RAM below 3 GB for the pre-commit hook; see NOTE-DEV-B-20261111-0700.md, now moot.)
REQUIRED 1 done: _check_rows treats a missing (NaN/None) late flag as NOT late: `(late.notna() & (late == True)).all()` replaces `.astype(bool).all()` (which turned NaN into True). A week with a missing late flag while a later session exists is `failed` (stop, exit 1).
OPTIONAL (sec LOW 1) done: each jsonl record now carries code_head = `git rev-parse HEAD` of the checkout (subprocess call only; null if git cannot answer).
Tests first: 4 new Round 1 tests (NaN late flag, one NaN among True rows, code_head on every record, code_head None without git); 3 of the 4 failed on 2c5caeb (the None-valued flag case already passed because astype turns None into False), all pass now.
Commands: python -m pytest tests/test_run_paper_log_backfill.py -q -> 20 passed. Tester's tests/test_R20-6_tester.py from tester/R20-6 bd5a998 (run from a copy in the scratchpad) -> 10 passed, including test_late_flag_missing_value_is_not_treated_as_late. Pre-commit hook: tests/invariants 825 passed.
Mutation proof: put back `.astype(bool)` -> test_round1_missing_late_flag_is_not_treated_as_late[nan] and test_round1_one_missing_late_flag_among_true_rows_fails fail; restored, tree clean.
Differences from the brief: none. No merge of main needed (main still 5b403b7). Nothing under data\ written; the real backfill was not run.
