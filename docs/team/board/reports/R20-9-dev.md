Task: R20-9
Role: DEV-B
Branch: row20/data-refresh-chain (from main 28448dd)
Head SHA: 972d89f
Result: READY
Date: 2026-11-12

## Commands run
- python -m pytest tests/test_run_data_refresh.py -q -> 124 passed (96 existing, all untouched and green, + 28 new). Before the change the new tests failed or errored (missing seam / flag), existing ones passed.
- Pre-commit hook: tests/invariants 825 passed.
- No pipeline was run: the downstream children are faked in tests through the new seam `_run_child`; three tests run the real child runner on tiny `python -c` children (output capture, exit code, timeout kill).

## What changed (scripts/run_data_refresh.py, tests/test_run_data_refresh.py only)
- New flags: --downstream, --restart-downstream. Without --downstream behaviour is exactly as before. --only + --downstream and --restart-downstream without --downstream are usage errors (exit 2, nothing runs).
- After ALL ingester steps passed (every existing check included), `downstream_commands(start)` runs, one child at a time, same interpreter, argument lists, no shell, step timeout = --step-timeout-hours:
  a corporate_actions: data.ingest_corporate_actions --refresh-from <start date>; b adjust_prices; c universe (data.build_universe); d delivery; e pledging; f circuits; g fno (features.blocks.X --no-resume --list-orphans-only); h flows; i breadth; j history_guard: scripts.history_guard verify --skip-db --expected-changes docs/agent-team/corrections/2026-11-10_precutoff_corporate_actions.json --expected-fills docs/agent-team/corrections/2026-11-12_guard_expected_fills.json.
  The four per-symbol blocks are built ONLY by `_per_symbol_block`, which always appends --list-orphans-only; there is no code path in the wrapper that builds them without it.
- First non-zero child stops the chain; the wrapper exits with that code (124 on timeout) and names the step. A guard failure logs "history guard FAILED: stop, do not use the rebuilt data until the owner decides".
- Checkpoint data/processed/data_refresh_checkpoint.json (PROCESSED_DATA_DIR from config.py): {"key": {"start", "today"}, "completed": [...]}, written atomically (tmp + os.replace) after each successful non-guard step. Same key -> completed steps are skipped; different start date, a new day, or --restart-downstream -> the chain starts at (a). The guard always runs last and is never skipped nor recorded as completed. A checkpoint write failure is a warning, not a failed step.
- Child output is relayed line by line to the log (so it is also in LOG_DIR/data_refresh_<ts>.log); orphan lines ("orphan symbol file(s) ... NOT deleted") are collected and repeated in the final summary together with per-step status and seconds (ingester steps included), total time, newest date on disk per source, and the guard's last line. The wrapper deletes nothing (the existing never-deletes test still passes).

## Tests (new, in tests/test_run_data_refresh.py)
T1 order and exact args a..j after the ingesters (plus: no flag = no downstream; --days range gives the refresh-from date; argument lists only); T2 failed ingester / manifest failure = no downstream; T3 circuits exit 3 -> exit 3, g..j never run, checkpoint holds a..e, rerun resumes at circuits; failure names the step; T4 different start, new day, --restart-downstream restart at (a), same-key rerun runs only the guard; T5 guard runs although the checkpoint lists it, guard failure = non-zero + message, guard never recorded; T6 every per-symbol command has --list-orphans-only (parametrized x4) and cannot be built without it; T7 usage errors; T8 orphan lines + guard line + per-step table in the summary, wrapper deletes nothing; T9 atomic checkpoint (os.replace failing mid-run leaves a valid file), run key recorded; timeout -> 124 naming the step; real child runner x3.

## Mutation proofs (applied, run, restored from the in-memory original, file identical, git status clean)
- M1 continue after a failed child -> test_t3_failed_step_stops_the_chain_and_a_rerun_resumes, test_t3_failure_names_the_step fail.
- M2 drop --list-orphans-only from circuits -> test_t6 (both) and the T1 exact-args test fail.
- M3 checkpoint may skip the guard -> test_t5_guard_runs_even_when_the_checkpoint_lists_it fails.
- M4 run downstream although an ingester failed -> test_t2_failed_ingester_means_no_downstream (+ 3 existing failure tests) fail.
- M5 swap adjust_prices and the corporate-actions refresh -> T1 exact-order test fails (+ 8 others that depend on the order).

## Job line for LEAD (LEAD adds the job; I did not touch scripts\jobs.json)
python -m scripts.run_data_refresh --downstream --start <YYYY-MM-DD>     (resumable: rerun the same command with the same --start the same day; --restart-downstream to force a full chain)
Expected runtime (CORRECTED after VERIFIER finding 1): the corporate-actions refresh is paced by R20-2(d)'s process-wide limiter, which spaces request starts 0.6 s apart across all workers, so the workers do not divide the time: 3,132 symbol files x 1 year chunk x 0.6 s = about 31 min (about 63 min if --start falls in an earlier year than today). My first estimate of 8-10 min was wrong. Rest of the chain from the 2026-11-11/12 timings: adjust_prices 3 min + universe 17 s + delivery 86 s + pledging 4 min + circuits 4 min + fno 6 min + flows 1 s + breadth 10 s + guard 2-3 min = about 22 min. Downstream total about 50-55 min (about 85 min if --start crosses a year), plus the ingesters (minutes for a weekly gap). LEAD: max_hours 3 still has margin, but not the 2x it looked like; the per-step timeout default is 2 h.
Checkpoint limit (VERIFIER finding 2, as briefed, no code change): a same-day rerun skips downstream steps already completed even if the ingesters added newly published files in between; use --restart-downstream in that case.
Guard (VERIFIER finding 3): the chain's guard line has no --exempt-dataset, so the weekly chain verifies breadth strictly; any one-time exemption stays a manual flag on the single run it was granted for.

## Differences from the brief
- New seam `_run_child(cmd, timeout) -> (exit code, kept lines)` for the downstream steps only (it streams output through Popen to capture orphan lines); the ingester steps still use subprocess.run, so every existing test is untouched. The real runner keeps only orphan lines and the last non-empty line, not the whole output.
- Checkpoint temp file: the module's existing never-deletes test forbids any unlink, so a failed write leaves a fixed-name .tmp that the next write overwrites and consumes; the checkpoint itself is never half-written.
- The summary also lists the ingester steps (status, seconds) next to the downstream steps.
- The history guard paths are repo-relative (children run with cwd = repo root); the correction files exist on main (2026-11-12_guard_expected_fills.json arrived with R20-7).
Nothing under data\ was written, no network, no job started.
