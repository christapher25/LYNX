Task: R21-6
Role: DEV-A
Branch: row21/followups
Head SHA: f7f7e54
Result: READY
Date: 2026-12-08

## Commits (from main 17e3f27; staged by explicit path only)
- item 1: refresh retry "recovered" vs "vanished"
- item 2: approved symbols must be plain stems; null-typed column types
- f7f7e54 item 3: the paper log refuses stale adjusted prices early

## What changed
1. data/ingest_corporate_actions.py run_refresh: retry rounds record each retried symbol's outcome.
   - "recovered" = symbols a retry returned `ok` for. "vanished" = symbols a retry SKIPPED because the file was gone. Vanished symbols get a WARNING, are named in the "refresh complete" line ("vanished N (file gone before its retry) [..]"), and are a new "vanished" key in the returned dict.
   - The exit code is unchanged. The REQUEST_DELAY comment is back under REQUEST_DELAY.
2. scripts/apply_corp_action_reparse.py:
   - load_approved refuses (Refused → exit 2, nothing written) a symbol that is ".", "..", contains "/", "\" or ":", or whose Windows or POSIX Path(...).name differs from itself.
   - _check_written: when a stored column is null-typed and the written one is not, numeric FIELDS must be floating and action_type/parse_confidence must be string. Otherwise SymbolFailed and the original file is kept.
3. scripts/run_paper_log.py:
   - new universe_prices_end(T): newest DATE over the adjusted files of the symbols in UNIVERSE_DIR/<T.year>.parquet
   - new stale_prices_refusal(T, check_only)
   - main() calls stale_prices_refusal after run_outcomes and before the placeholder check, ensure_model and run_decide (so before candidates_for_dates), for stages all, models and decide. With --check it runs before run_decide.
   - If newest < T, or no adjusted file of the universe has a bar: _refuse with "adjusted prices end <date>, before the decision date <T>". The result is exit 3, one REFUSED log line, and one runs.jsonl event {"event": "refused", ...}. Nothing is written for --check.
   - Recorded T: the check is skipped and run_decide stays a NOOP with exit 0.
   - Nothing under vanta/ changed. No decision row, model, score, gate, label or refit rule changed.

## Commands and results
- python -m pytest tests/test_ingest_corporate_actions.py tests/test_apply_corp_action_reparse.py tests/test_paper_log.py tests/test_paper_log_toy.py tests/test_run_paper_log_backfill.py -q → 186 passed
- tests/test_R20-6_tester.py (uses run_paper_log) together with the paper-log files: 83 passed
- tests/test_apply_corp_action_correction.py with the reparse file: 70 passed
- tests/invariants: run by the pre-commit hook on all three commits, passed
- Before the code, the new tests failed:
  - item 1: 3 of 4 (the exit-code test is a regression guard)
  - item 2: 14 of 22 (all 9 bad symbols and all 5 wrong types)
  - item 3: 6 of 14 (every stale case; the unchanged-behaviour cases passed)

## For TESTER: your strict xfail markers on main now XPASS (please remove them)
- tests/test_R20-12_tester.py::test_file_removed_before_retry_is_not_counted_recovered
- tests/test_R21-3_tester.py::test_symbol_with_path_separator_is_refused
Until they are removed, those two show as FAILED (XPASS strict) on this branch. I did not edit TESTER's files.

## Tests added
- tests/test_ingest_corporate_actions.py (4): vanished not recovered and named in the summary; exit code unchanged; no retry means none vanished; comment position.
- tests/test_apply_corp_action_reparse.py (22):
  - refused symbols: ../AAA, .., ., sub/AAA, sub\AAA, C:AAA, C:\AAA, /AAA, AAA/ (exit 2, nothing written)
  - accepted symbols: M&M, BAJAJ-AUTO, AAA
  - null-typed column: wrong type written fails (factor "0.5", ratio "1", dividend "2.0", action_type 1, confidence 0.5); right type passes; left null passes
- tests/test_paper_log.py (16), main() with every heavy step faked and all paths under tmp_path:
  - stale prices for all/models/decide: exit 3, one REFUSED line, the exact runs.jsonl event, no ensure_model/load_model/candidates/decide, no decisions file
  - stage all still runs outcomes first; stage outcomes alone is not checked
  - prices ending exactly on T: calls unchanged; one universe symbol reaching T is enough; a symbol outside T's universe does not count
  - recorded T with stale prices: NOOP exit 0, no event
  - --check stale: exit 3 and nothing written; --check recorded: NOOP; --check current: goes on to run_decide
  - missing universe snapshot: left to the later checks; no adjusted file at all: refused

## Mutation proofs (applied, the test file run, restored with git checkout --; git status clean)
- (a) vanished counted as recovered: test_r21_6_vanished_symbol_is_not_counted_as_recovered
- (b) "../X" accepted: test_r21_6_symbol_that_is_not_a_plain_file_stem_is_refused
- (c) check moved after ensure_model: test_r21_6_stale_prices_refused_before_any_model_or_candidate_work, test_r21_6_stage_all_still_runs_outcomes_first
- (d) `<=` instead of `<`: test_r21_6_prices_reaching_t_change_nothing, test_r21_6_newest_date_over_the_universe_counts_one_symbol_reaching_t_is_enough, test_r21_6_check_with_current_prices_goes_on_to_run_decide

## Where I differed from the brief, and choices it left open
- If the universe snapshot for T.year is missing, this new check does nothing and the existing input_problems refusal handles it, as before. If the snapshot exists but no universe symbol has an adjusted bar, the step is refused with "adjusted prices end None, ...".
- The check sits before the placeholder check of the models stage (both happen before training).
- "Recorded T" is read with P.read_decisions(LOG_DIR), the same test run_decide uses.
- The paper log was never run, and data\processed\paper_log was never read or written. The tests fake P.read_decisions and point LOG_DIR at tmp_path.
- No long job.
