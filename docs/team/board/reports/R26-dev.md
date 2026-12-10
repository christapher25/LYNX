# R26 dev report (DEV-A): the daily data update
Branch row26/daily-refresh from main bc49dfd. Tests first 9462b82, code 23f3801. Head 23f3801 (no further commit after the mutants).

## What was built
- `scripts/run_data_refresh_daily.py` (new): `python -m scripts.run_data_refresh_daily [--date D] [--final-attempt] [--step-timeout-hours H]`. It reuses `rdr.STEPS`, `rdr.downstream_commands`, `rdr._run_downstream` (with its checkpoint and guard), `rdr._currency`, `rdr.failed_records` and the manifest readers. It copies none of them (a test checks that it names no weekly step).
- `scripts/run_data_refresh.py`: the weekly behaviour is unchanged (all 6 weekly test files pass unchanged: 225). Added only: `state_dir`, `atomic_write_text`, `read_state`, `update_state`, a heartbeat, optional `commands=`, `key=`, `on_step=` arguments on `_run_downstream`, and in `main` the shared lock plus the state file (`last_weekly`, `last_failure`). The lock class lives in the daily module because the weekly module is tested to contain no delete.
- `config.py`: `OWNER_FILE = os.getenv("LYNX_OWNER_FILE") or None`.
- `tests/conftest.py` (new, autouse): sends the refresh lock and state to a temp folder through `LYNX_REFRESH_STATE_DIR`. Needed because data/ is linked to the main checkout; the weekly tests would otherwise write the real lock and state file.

## Behaviour, against the brief
1. Day: D defaults to today IST. Holiday or weekend (committed list through `extend_calendar`): "holiday, nothing to do", state written, exit 0. A year without a usable list (missing or "TO FILL") is REFUSED: exit 2, notice, nothing runs.
2. Ten ingesters (the count is ten, announcements included; say so to the owner) with `--start D --end D`, no `--weekends`. nsdl_fpi keeps its monthly call and a lag WARNING. fii_dii runs with no arguments and must leave a file for D. A missing file for D fails with "not yet published", also when the manifest says `empty` or `holiday` (a 404 is recorded as `holiday` by the ingester). `HOLIDAY_RECORD_OK` is the explicit exception list and is EMPTY: I know of no source that legitimately records `holiday` on a session. LEAD or the owner may name one after the first real run.
3. Corporate actions: symbols = TICKER of D's announcements whose CATEGORY is in `CA_CATEGORIES`, minus symbols without a corporate-actions file (`--symbols` requires an existing file, else exit 2; those are logged and left to the Sunday scan). Then `data.ingest_corporate_actions --refresh-from D --symbols ...`. Empty list: skipped with a log line. D's own announcements are read (`--start D --end D`; the ingester's end is explicit, so the "ends yesterday" rule does not apply). Announcements published after the run are NOT read the next day (the chunk for D exists); the weekly scan covers them. Weekend announcements (about 8% of the volume) are covered only by the weekly scan too.
4. Downstream: the weekly chain after its first step (adjust_prices, universe, delivery, pledging, circuits, fno, flows, breadth, history guard). None of these steps takes a date or symbol list today, so they run in full, as the brief allows ("run as it is"). I did NOT measure their cost: no real rebuild was run and a synthetic case would not be representative; LEAD's real run gives the wall time. The probable slow steps are the full rebuilds (adjust_prices, universe, the per-symbol blocks); if over 30 minutes they go to the follow-up row for an incremental option.
5. Previous data intact: nothing is deleted; the state file, checkpoint and notice are written through a temp file and `os.replace`; the ingesters already write atomically. State file keys: `last_complete_day`, `in_progress` {day, step}, `last_failure` {day, step, rc, at}, and `last_weekly`.
6. Notice: a block directly under the first line of the owner's file: day, failed step, exit code, the last 5 log lines (credentials in URLs, secret query values and the values of sensitive environment variables are replaced by [REDACTED]), and "will retry at 22:30" or "final attempt". The file's own line endings are kept; every other line is untouched. Unset `LYNX_OWNER_FILE` (or a missing file): the notice goes to logs/data_refresh_daily_FAILED.md and the log says so. A later success adds `- resolved HH:MM` inside the block.
7. Lock (shared with the weekly run): live owner (pid alive, lock touched within the step timeout) -> exit 0 "already running". A dead owner or a lock untouched for longer than the step timeout is broken and logged. D already complete -> exit 0 "already complete".
8. Resume: checkpoint keyed by D holds completed ingester steps, corporate actions and downstream steps. A rerun skips them and always re-runs the guard.

## Subject filter proposal (read-only, announcements 2026-10-01..2026-12-07, 31,985 rows)
The subject is the `CATEGORY` column. The filter: Dividend, Record Date, Revised Record date, Bonus, Stock split, Rights Issue, Demerger, Scheme of Arrangement, Amalgamation/Merger.
| CATEGORY | rows |
|---|---|
| Record Date | 223 |
| Dividend | 139 |
| Amalgamation/Merger | 72 |
| Scheme of Arrangement | 38 |
| Rights Issue | 11 |
| Demerger | 8 |
| Stock split | 7 |
| Bonus | 7 |
| Revised Record date | 2 |
That is 507 of 31,985 rows (1.6%), 503 with a resolved TICKER, 285 distinct symbols over 67 days. Per day: median 4 symbols, mean 6.6, max 34, minimum 0 (a day with none skips the step).
- Left out: Buyback, Public Announcement - Buyback of Shares, Post Buyback Public Announcement, Closure of Buy Back (47 rows): a buyback is not a price-adjusting corporate action in this pipeline. The owner decides.
- No CATEGORY says "consolidation" or "sub-division" in this range (0 rows); a consolidation or a sub-division reaches us as "Stock split" or inside "Outcome of Board Meeting" text.
- 62 rows in other categories mention split, bonus, rights, demerger or consolidation in their TEXT (mostly Monitoring Agency Report, General Updates, Updates, Newspaper Publication, Acquisition, Outcome of Board Meeting 6). I did not add a text filter: it is noisy and these are mostly follow-ups. The Sunday full scan covers them.
- Resolved rate overall: 98.2% of announcements have a TICKER.

## Tests (36 in tests/test_R26_daily_refresh.py) and mutants
Holiday, weekend, missing year, list "TO FILL"; ten ingesters and their command lines; late file at 20:30 then success on the 22:30 retry with "resolved"; `empty` and `holiday` records on a trading day fail; a `failed` record fails despite exit 0; NSDL lag is not a failure; state file in_progress; atomic write (a kill before the replace leaves the old file, the temp file complete); a failure keeps the previous day's files; resume skips completed steps and re-runs the guard (also with the state lost); the notice position, line preservation, CRLF, last five lines, final attempt, no secret, scrub; resolved appended; unset owner file; live lock, stale lock (dead pid, old lock of a live pid), lock released after success and failure, already complete, the weekly run shares the lock; symbol selection from a fixture announcement file; skipped when empty; the chain after corporate actions; the weekly chain unchanged; the weekly run writes the state file; the daily module copies nothing; the job list untouched.
Mutants (each restored; the six named in the brief, all killed):
1. `empty` treated as success: fails `test_an_empty_manifest_record_on_a_trading_day_is_a_failure` (1). Note: a weaker mutant that only widens the status set survives, because the missing-file check also fails the step. The two checks are redundant on purpose.
2. Holiday list ignored: fails 2 (holiday, weekend).
3. Non-atomic write: fails `test_an_atomic_write_replaces_only_a_complete_file` (1).
4. The notice replaces the file: fails 3 (position and lines, CRLF, resolved).
5. No lock: fails `test_a_retry_that_finds_a_live_run_exits_0_and_runs_nothing` (1).
6. The guard skipped on resume: fails the existing weekly `test_t5_guard_runs_even_when_the_checkpoint_lists_it` and my resume test.

## Command line for the job
The 20:30 run: `python -m scripts.run_data_refresh_daily`
The 22:30 retry: `python -m scripts.run_data_refresh_daily --final-attempt`
Both from the repo root with the project interpreter. Exit 0 also means "holiday", "already running" or "already complete". `LYNX_OWNER_FILE` must be set in .env.

## Limits and decisions for LEAD or the owner
- The wall time of the downstream chain is not measured (no real run by me). If the real run is over 30 minutes, the per-symbol blocks and adjust_prices need incremental options (a follow-up row).
- `HOLIDAY_RECORD_OK` is empty; the first real run shows whether some source needs it.
- The daily run reads announcements once per day; late announcements wait for the Sunday scan.
- The stale-lock rule uses the step timeout (2 h by default) and a dead-pid check; a crashed run is cleared at once, a hung one after two hours.
- A new symbol without a corporate-actions file is not refreshed daily.
- Fix disclosed: `tests/conftest.py` is a new shared file; it only sets one environment variable per test.
- Commits at 6.96, 5.11 GB free RAM; the pre-commit invariant suite passed on both (889).

## Security round 1 (MEDIUM 1, LOW 2) - head 56a4639 (tests first in ae23ee4)
- MEDIUM 1: `main` now catches any other exception: it logs the exception type and a scrubbed, cut message (no traceback text), and calls `_fail` with the step that was in progress (or "crash"). `_fail` also clears `in_progress`. Tests: `ca_symbols` raises a ValueError carrying a `token=...`; `_has_file` raises OSError. Both give exit 1, a notice, `last_failure`, no secret, lock released. Mutant (no catch): 2 fail.
- LOW 2: the daily run keeps its own checkpoint file (`data_refresh_daily_checkpoint.json`); `_read_checkpoint`, `_write_checkpoint` and `_run_downstream` take an optional path (weekly default unchanged). Test: a weekly checkpoint survives a daily run. Mutant (shared file): 1 fails.
- Also: `scrub` now removes `token=value` style secrets anywhere in a line (the test found a plain `token=...` was not covered).
- Weekly tests and the invariant suite pass (889); RAM 5.5 GB.

## Round 3 (TESTER LOW 1, LOW 2, INFO 5) - head 4aca03b, on tester/R26 (fast-forwarded, TESTER's pins kept)
Tests first f2afd68 (TESTER's known-gap pins flipped to real tests), code 4aca03b.
- LOW 1, scrub: an empty URL user (`redis://:pw@host`); `user:pw@host` without a scheme; `Bearer` and `Basic` tokens; `name=value` and JSON `"name": "value"` pairs whose name CONTAINS a secret word (client_secret, PGPASSWORD, db_password, AWS_SECRET_ACCESS_KEY, access_token); the existing query-string and environment-value passes; then `api.privacy.scrubber.scrub` when it imports (emails, phones, payment ids, cards). Ordinary lines stay readable (test). Eight shapes from TESTER's gap list are now clean.
- LOW 2: a non-UTF-8 owner file is never rewritten: the notice goes to logs/data_refresh_daily_FAILED.md with a warning, `last_failure` holds the real step (indices in the test), the owner file's bytes are unchanged, and the later `resolved` line goes to the logs file. `_fail` also survives a UnicodeError.
- INFO 5: CATEGORY is stripped; the TICKER matches the corporate-actions file names case-insensitively and the file's own spelling goes to the child.
- Mutants (restored, all killed): URL user must be non-empty (1 fails), no name prefix before the secret word (4), strict decode crashes (1), ticker case-sensitive (9), no strip on CATEGORY (1).
- The tester file referenced an undefined `IST` in my first draft of the flipped tests; fixed to `daily.IST`. 131 R26 tests pass; invariants 889 at commit; RAM 5.7 GB.

## Round 4 (TESTER CHANGES at 4aca03b) - head 2d7dc50, on tester/R26r3 (0b81172)
Tests first 7cea23e, code 2d7dc50.
1. Quadratic scrub: the name prefix is now bounded (`(?<![\w.-])[\w.-]{0,64}` before the secret word, `[\w-]{0,64}` after, values at most 512), `_BARE_CRED` bounded the same way, and every line is cut at 2000 characters BEFORE the patterns run ("[cut]" marker; a secret straddling the cut is dropped, not half kept). Both xfails are removed and pass; new test: 100k hostile characters (a*, a-a-, tokentoken, a.a., a:a:, a long Bearer run, a long URL run, a long word before `token:`) scrub in under 50 ms each (with the API scrubber's pass included).
2. The `api.privacy.scrubber` import AND call are wrapped in `except Exception`; TESTER's pin for a non-ImportError import failure is flipped: the run still ends with exit 1 and a notice.
3. Bearer and Basic take only a 16+ character token-like value (`basic checks passed`, `bearer of bad news`, `Bearer abc` stay readable). The API scrubber would take any next word, so a Bearer/Basic word that mine left alone is set aside (a placeholder) during its pass and put back. An `Authorization:`/`auth` header value after the scheme word is still removed by the named-secret rule (`Authorization: Bearer GapValue123` is clean).
4. `resolve_notice` resolves the day's open block in each of the owner file and logs/ (the TESTER pin is flipped to assert both).
- Mutants (restored): no line cap (100k tests fail), no cap and an unbounded prefix (fails), Bearer/Basic take any word (fails), only ImportError caught (fails), only the first file resolved (fails). One survivor, disclosed: an unbounded name prefix WITH the 2000-character cap still on is equivalent (the cap alone bounds the work to about 2000 characters); both defences are kept on purpose.
- 183 R26 tests pass; invariants 889 at commit; RAM 5.4 GB.

## Round 5 (TESTER CHANGES at 2d7dc50) - head see below, on tester/R26r4 (d67b9be)
Tests first f67322e, code dc67fdf, extra tests after.
1. Scrub first, cut after (R23-1c's rule): a hard bound of 100,000 characters for the WORK only (cut back to whitespace, the partial run dropped, "[cut]"); the whole line is scrubbed; then the cut to 2000 characters, and a cut that lands inside a run of non-whitespace drops that whole run and puts "[cut]" in its place. The three strict xfails (env value, URL credential, email at the cut) are flipped and pass.
2. No in-band placeholder: a NUL in the input is escaped as the text `\x00`; the Bearer/Basic words are kept out of the API scrubber's reach by scrubbing the line as separate pieces around them. Fail closed: any internal fault returns the fixed text "[line withheld: scrub failed]", never the input (tests for a fault in the patterns and in the environment pass). The API scrubber failing at import with a non-ImportError also fails closed. A missing API package (ImportError) still lets this scrub stand alone.
3. Timing: the new order exposed a second quadratic, `_URL_CRED`'s scheme (`[a-z0-9+.-]*` retried at every `\b` position: `a-`*50000 took 36 s). It is bounded (`{0,31}`, user and password 256). Plain substring prefilters (`://`, `@`, Bearer/Basic, the secret words) skip patterns that cannot match.
   WORST 100k figure: 8.8 ms inside the pytest run (13 shapes: a*, a-, a., a:, token*, w w, 1*, 1 1, x+token:, Bearer run, URL run, password= run, a@a@), at most about 12 ms standalone. Before the prefilters the worst was 36-50 ms. A regression test I wrote earlier checked only secrets, and a bad edit of mine turned the URL replacement into "[REDACTED]@" without the scheme; found by hand and pinned by `test_scrub_keeps_the_scheme_and_the_user_name_of_a_credential`.
- Mutants (restored): no final cut (3 fail), the cut keeps a partial run (1, after a test was tightened: the first test only checked that the whole run was not there), fails open (3), NUL not escaped (1), Bearer/Basic words not set apart (4), cut before the patterns (15). One survivor, disclosed: unbounded URL scheme. With the `://` prefilter and 100k characters I could not build an input that is slow in the unbounded form; the bound stays as a belt.
- 206 R26 tests pass; invariants 889 at commit; RAM 6.7 GB.

## Owner change (Y2 widened), on tester/R26r5 (1742c39), commit 47199e8
- `CA_CATEGORIES` (exact match) is replaced by `CA_TERMS`: a case-insensitive substring match over CATEGORY and TEXT together. Terms: split, sub-division, bonus, consolidation, face value, rights issue, demerger, scheme of arrangement, amalgamation, merger, capital reduction, record date. `BUYBACK_TERMS` (buyback, buy-back, buy back) in either field means the row never triggers.
- Normalised first: NFKC, casefold, whitespace collapsed; NaN, None or a non-string counts as empty. TEXT is read when the chunk has the column and is optional; a chunk without CATEGORY is still a failure with a notice. "dividend" alone no longer triggers (a record date still covers a dividend that has one). The Sunday full scan stays. Docstring updated.
- Tests (my file): every term in CATEGORY only and in TEXT only (24), four buyback exclusions, dividend-alone, normalisation, and an end-to-end `ca_symbols` run with a TEXT column. TESTER's tests that used "Dividend" now use "Record Date"; the category-list test is a term-list test.
- Mutants (restored): no buyback exclusion (5 fail), category only (15), text only (26), dividend added (3), no NFKC (1), buyback checked in category only (4). All killed.
- LEAD's read-only count (2026-10-01 to 2026-12-07: 606 match, 23 buybacks, 583 selected, 507 under the old list) is quoted, not re-run by me (no data/ access).
- 278 R26 tests pass; invariants passed at commit.
