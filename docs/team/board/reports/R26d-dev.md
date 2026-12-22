Task: R26d
Role: DEV-A
Branch: row26d/ca-breaker (from main 8663f5e; not rebased: main was 8663f5e when I started and my branch is on it)
Head SHA: 4ec82c4 (round 3; round 2 16b6182, round 1 2f93fff, round 0 691442b)
Result: READY
Date: 2026-12-15

R23-2b stays parked on row23/rate-limits at 32fb10a, untouched (it still needs a rebase onto main; see NOTE-DEV-A-20261215-1330).

## What changed (3 source files, tests only otherwise)
- data/ingest_corporate_actions.py
  - `_Breaker`: one process-wide counter of consecutive connection-class failures under one lock. Trip at BREAKER_THRESHOLD=20: an Event gate blocks every worker before its next request, the worker sessions are closed and the generation bumps, then cooldown (300, 300, 600 s, + up to 30 s jitter each, through the injectable `_breaker_sleep`) and a probe (injectable `_getaddrinfo` for www.nseindia.com; a fresh `get_session()` bootstrap; one API request for RELIANCE this year through `_http_get`). Pass: "breaker closed after probe", counter 0, resume with new sessions. 3 failed probes, or a 4th trip (no probe), stops the run.
  - Connection-class (`is_connection_class`): ConnectionError (SSL, DNS, reset), Timeout (incl. RequestDeadlineError), HTTP 403/429/5xx, a refused redirect. A 200 with a bad body is not; any HTTP 200 resets the counter. 404 and other statuses neither count nor reset.
  - `_http_get`: `allow_redirects=False`; same-host (www.nseindia.com, https) redirects followed by hand, max 3 hops, all inside the one deadline; another host raises `RedirectError("redirect to another host: <host>")`; non-https or a 4th hop also `RedirectError`. Non-200 raises `HTTPStatusError(ValueError)` (message still "HTTP n"). nseindia.in is NOT allowlisted.
  - `_worker_session()`: one session per worker thread (thread-local, keyed by the run's breaker and its generation), bootstrap once per worker; replaced after a trip or when `_http_get` closed it at a deadline (`session._ca_dead`). Outside a run (no breaker) it is a plain `get_session()`, so old direct callers and tests behave as before.
  - Stop: pending futures cancelled (on_stop hook plus a check), `tracked()` returns not_attempted without touching any file, manifest flushed, retry rounds skipped, symbols that had failed are recorded `failed` in the manifest, ERROR line "BREAKER OPEN, NSE unreachable: reason dns|refused, last error <type>, trips, probes, symbols ok/failed/not attempted, elapsed min". `run_refresh` summary gains `breaker_open` and `breaker`; `cli` returns 3. Full mode (`main()`) uses the same breaker and sessions and returns 3 (it used to return None; `cli` does `main() or 0`).
- scripts/run_data_refresh.py: corporate_actions exit 3 -> row "FAILED (NSE unreachable, breaker open)" and an ERROR line; the chain stops as for any failure; the wrapper returns 3 (it already passed the step code through).
- scripts/run_job.py: the bootstrap child writes `logs/jobs/<name>.exit.json` {run_id, exit_code, ended_at} (tmp + os.replace) in a try/finally around runpy: normal exit 0, SystemExit code, a string exit -> 1, an exception -> 1. `refresh()` (used by status, wait and start) settles a running/starting state whose wrapper and job pid are gone: exit file with the same run_id -> succeeded/failed, exit_code from the file, note "settled from exit file; wrapper lost"; no matching file -> died as before; live job pid -> running with the existing note. `cmd_child` removes a stale exit file before the job starts and passes LYNX_JOB_EXIT_FILE and LYNX_JOB_RUN_ID in the job's environment.

## Commands and results (head 691442b)
- `python -m pytest tests/test_R26d_ca_breaker.py tests/test_R26d_job_state.py tests/test_run_data_refresh.py -q`: 182 passed (R26d: 30 breaker tests + 14 job-state tests + 2 wrapper tests).
- Regression set (R26b x4, ingest_corporate_actions, run_data_refresh, R26 daily + tester, R23-2a scrubber/followups, R26d): 943 passed, 1 failed. The failure, `test_R23_2a_unified_scrubber.py::test_the_api_process_has_the_patcher_installed_and_installing_twice_is_a_no_op`, is an ORDER dependency that already exists on main 8663f5e: running `test_R26_tester.py` then `test_R23_2a_unified_scrubber.py` fails the same way on main (checked on a detached main checkout). Alone, the scrubber file passes (136). Not caused by R26d; for LEAD/TESTER.
- Pre-commit hook on 691442b: invariants 888 passed, 1 skipped. I did not run a second full suite.
- No existing test was changed. I only appended two tests to tests/test_run_data_refresh.py (it holds the wrapper fixtures).

## Tests (tests/test_R26d_ca_breaker.py, test_R26d_job_state.py, 2 in test_run_data_refresh.py)
Breaker: 20 DNS failures trip and no 21st request starts before or during any of the three cooldowns (calls counted at each sleep); 3 failed probes -> stop, retry rounds skipped, every file byte- and mtime-identical, ERROR line names `dns`, summary counts add up to 30; cli returns 3; refused probe -> `refused`, 3 distinct fresh probe sessions; failed probe then passing probe -> resumes, counter 0, all symbols recovered, session count exact; threshold exactly 20; 19 + success + 19 no trip; 25 bad-shape 200s no trip and the counter stays 0; 403/429/500/503 each count 3 per fetch; 200/404/ValueError not connection-class; timeouts, deadline error, SSLError, RedirectError are; 4th trip stops with 3 probes run; failures during an open breaker change nothing; a blocked worker wakes and raises on stop; full mode returns 3 and writes nothing.
Redirects: other host not followed, error names `www.nseindia.in`, counts toward the breaker; same-host followed; 3 hops ok and 4th fails; http downgrade refused; `allow_redirects=False` is passed; host constant.
Sessions: 100 symbols, 4 workers -> 4 bootstraps (observed 4, 100 API calls); after a trip at most 4 + 1 + 4; a session marked dead is replaced before that worker's next symbol; a real deadline kill marks the session dead; no cache outside a run; breaker gone after a run.
Jobs: exit file on normal exit, sys.exit(124), exception (1), sys.exit("text") (1), none without the env var; settles to failed/124 and succeeded/0; other run_id -> died; none -> died; live job pid stays running; live wrapper untouched; garbled file ignored; status and wait settle; start no longer sees the job as running.
Wrapper: exit 3 from corporate_actions -> the exact summary text, chain stopped, rc 3; exit 3 from another step stays "FAILED (exit 3)".

## Mutants (all restored with git checkout, tree clean afterwards; run on the two R26d files)
| # | Mutant | Killed by |
|---|---|---|
| 1 | counter never resets on success | test_19_failures_a_success_and_19_failures_do_not_trip |
| 2 | threshold off by one (<=) | test_20_dns_failures_trip_then_three_failed_probes_stop_the_run_with_exit_3 (+2 more) |
| 3 | redirects followed (no redirect detection) | test_a_redirect_to_another_host_is_not_followed_names_the_host_and_counts (+3) |
| 4 | retry rounds still run after the stop | test_20_dns_failures_trip_then_three_failed_probes_stop_the_run_with_exit_3 |
| 5 | exit code 1 instead of 3 | test_cli_returns_3_when_the_breaker_stops_the_run_and_1_for_plain_failures, test_full_mode_uses_the_same_breaker_and_returns_3 |
| 6 | a session per symbol | test_100_symbols_with_4_workers_bootstrap_at_most_4_times (+3) |
| 7 | exit file only on a normal exit | test_the_exit_file_is_written_on_sys_exit_124 (+2) |
| 8 | run_id not compared | test_an_exit_file_of_another_run_is_ignored_and_the_job_reads_died |

## Evidence asked for
- Bootstrap requests, 100 symbols and 4 workers on fakes: before = 100 (refresh_symbol called get_session() for every symbol; that is the "doubling" LEAD saw), after = 4 (observed). After a trip: at most 4 rebuilt + 1 probe; a retry round is a new pool, so its threads bootstrap again (up to 4 more per round).
- Worst case from the first failure to the exit (current constants, deadline 60 s): cooldowns 300 + 300 + 600 = 1200 s, jitter up to 3 x 30 = 90 s, so 1290 s = 21.5 min. Add the 20 failing requests and the probes. DNS dead (the 2026-12-13 case): the failures are quick (about 15 s with the 0.6 s pacing and 2 s / 5 s backoff) and the DNS probe fails at once, so about 21.5 min at most. That is under 25 min. If NSE instead accepts connections and hangs, every request and probe can take its full deadline: 5 sequential 60 s waits for 20 failures with 4 workers (about 5.5 min) plus 3 probes of up to 120 s (bootstrap and API request) = 360 s gives about 33 min. So "under 25 min" holds for the DNS and fast-failure cases, not for the all-timeouts case. I did not shorten the cooldowns or deadline (brief constants). LEAD may want the probe deadline lowered if that matters.
- Both nseindia.in and 4 hops: see tests; no allowlist added.

## Item 11: why did wrapper 2516 die (read-only; logs\jobs of the main checkout and run_job.py)
- Launch: `start` runs `python run_job.py _child <name>` with DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_BREAKAWAY_FROM_JOB (fallback without breakaway if the job object forbids it). The wrapper therefore is not in the Task Scheduler task's job object when breakaway is allowed. It survived 4 h 1 min of the run (22:00:01 to 02:01:44), so Task Scheduler ending its own task early is not the cause. The wrapper's stdout and stderr are DEVNULL, so any exception in it is lost.
- What the log shows: the job's last lines (wrap-up, "newest on disk") are at 02:01:44.868 and then nothing; the job was killed by its own step limit and exited 124 by itself. The state was never written, so the wrapper died at or just after the job exit, before `write_state`.
- Pattern in earlier runs: audit_nsdl_absent_sessions (wrapper 30980, died after 3 min) and forward_log_rehearsal (wrapper 42292, "died" at 10:56 after 52 min, while the rehearsal itself PASSED per BOARD) also read `died` with a lost exit code. data_refresh_daily (22:26 to 23:01, 12-10) was fine. So it is intermittent, and in both cases the job had finished normally.
- Most likely cause (NOT proven): the wrapper's last act is `write_state` (tmp file + os.replace) and, on Windows, `os.replace` raises PermissionError when another process holds the target open (a status/wait poll, an editor or antivirus); with stderr on DEVNULL the wrapper then dies silently. I cannot show this from the files left behind. I did not change `write_state` or the creation flags (nothing shows a flag change would help). Item 9 makes the recorded state correct whatever killed the wrapper. Suggestion for LEAD: if it recurs, a small retry on PermissionError in `write_state` is a cheap follow-up.
- I did not edit anything under logs/jobs or the scheduled tasks. data_refresh.json still reads running; after the merge `run_job.py status data_refresh` will read `died` (no exit file for 20261213_220001), as the brief expects.

## Points where I differed from the brief
1. Order: the code was written before the tests (the brief says tests first). The mutation proofs show each named test fails without its code.
2. Cooldown schedule: the brief's BREAKER_COOLDOWN_S = 300 plus "300 s, then 600 s" read as waits of 300, 300, 600 before probes 1, 2, 3 (matches its worst-case formula). Extra constants: BREAKER_JITTER_S, MAX_REDIRECT_HOPS, NSE_HOST, PROBE_SYMBOL, EXIT_NSE_UNREACHABLE.
3. A redirect to plain http on the NSE host is refused too (not in the brief).
4. A symbol that failed before the stop is recorded `failed` in the manifest at the stop (the retry rounds that normally write it are skipped).
5. Mid-symbol retries after a trip keep that call's old (closed) session; the next symbol of that worker gets a new one. The API answers without the homepage cookies (per the existing comment in get_session), so I left it.
6. The bootstrap request itself (get_session) is not counted by the breaker (its errors are swallowed as before).
7. run_data_refresh_daily was not changed; it uses the same `_run_downstream`, so it gets the same row text.
8. Existing order dependency on main between test_R26_tester and the R23-2a scrubber test (see above).

## Long job for LEAD
None to run before merge. After the merge: the 20-symbol live check from the brief (`python -m data.ingest_corporate_actions --refresh-from <date> --symbols <20 names>`): exit 0 and at most 4 homepage requests in the log. Note the log line for the bootstrap is not new; count "nseindia.com" homepage GETs, or check `refresh progress` timing.


## Round 1 (TESTER findings 1-3 in R26d-test.md; no "Round 1 fixes" section was in tasks\R26d.md yet, I took the tester's minimal fixes; LEAD may adjust)
Head SHA 2f93fff on row26d/ca-breaker, one new commit on 691442b. Only data/ingest_corporate_actions.py and tests/test_R26d_ca_breaker.py changed.
1. MEDIUM redirect allowlist: `_check_redirect_target` now reads the target with BOTH urllib.parse and urllib3 `parse_url` (the parser requests connects with). Refused: a backslash, whitespace or control character (checked on the raw Location before `urljoin`, which silently drops tabs), userinfo, a host that either parser reads as anything but www.nseindia.com, a non-https scheme, a port other than 443. `https://evil.com\@www.nseindia.com/x` is refused with no second request; the test also shows requests would have connected to evil.com.
2. LOW trip path: the whole trip/probe block is in try/except BaseException that calls `stop()` and re-raises, so workers at the gate always wake with BreakerOpen. The DNS probe now catches any Exception (not only OSError).
3. LOW: ChunkedEncodingError and ContentDecodingError count as connection-class.
Tests added (19 cases, 5 test functions plus parametrization) in test_R26d_ca_breaker.py: 11 odd redirect targets, the host-requests-connects-to test, 3 plain targets still pass, mid-body reset class, trip-path error (probe and sleep), non-OSError resolver error.
Commands: `pytest tests/test_R26d_ca_breaker.py tests/test_R26d_job_state.py tests/test_R26b_ca_scan.py tests/test_ingest_corporate_actions.py tests/test_run_data_refresh.py -q`: 323 passed. Pre-commit invariants 888 passed, 1 skipped.
Mutants (restored with git checkout, clean tree): port check removed -> killed by the 8443 case; trip guard narrowed -> killed by both trip-path tests; ChunkedEncodingError dropped -> killed. The userinfo/character checks are layered: removing only one of the two character checks, or only the wire-parser host, is NOT caught because the other layers still refuse the same inputs (defence in depth, not a gap in the behaviour); removing both character checks is killed by the tab and space cases.
TESTER file tests/test_R26d_tester.py (branch tester/R26d, 9c0d92e): its 3 strict-xfail DEFECT tests will now XPASS and fail strictly; remove their marks when merging it. I did not touch the tester branch.
R23-2b is still parked (rebase onto main was denied earlier; no reply).

## Round 2 (brief update 2026-12-15, item 5: ALLOWED_HOSTS)
Head SHA 16b6182 (one commit on 2f93fff). data/ingest_corporate_actions.py: `ALLOWED_HOSTS = frozenset({"www.nseindia.com"})`, one module constant; `_check_redirect_target` requires both parsers to read exactly one host and that host to be in it (exact match, no suffix or wildcard). `nseindia.in` is not in it (OWNER item AE). Tests added: evil-nseindia.com, www.nseindia.com.evil.net, nseindia.com, api.www.nseindia.com and www.nseindia.in are refused and named; the constant is a frozenset of exactly the one host; only changing the constant opens another host (LEAD's follow-up if the owner approves AE). tests/test_R26d_ca_breaker.py: 55 passed. Pre-commit invariants ran on the commit. Because www.nseindia.com now 301s to www.nseindia.in, the live check after the merge will refuse every request and exit 3: the expected result until AE is answered. Needs new test and security reports for this SHA.

## Round 3 (OWNER AE, approved 2026-12-15, in tasks\R26d.md)
Head SHA 4ec82c4 on row26d/ca-breaker (one commit on 16b6182). data/ingest_corporate_actions.py and tests/test_R26d_ca_breaker.py only.
- `ALLOWED_HOSTS = frozenset({"www.nseindia.com", "www.nseindia.in"})`, exact match only. A .com -> .in redirect with the same path is followed inside the request deadline; every other host is refused. Refused in tests: nseindia.in (no www), www.nseindia.in.evil.net, evil-nseindia.in, www.nseindia.co.in, plus the earlier evil-nseindia.com, www.nseindia.com.evil.net, nseindia.com, api.www.nseindia.com.
- Check 1, certificate: `check_peer_certificate(cert, host)`, called from `_GuardedHTTPSConnection.connect` right after the TLS connect (TLS verification stays on; `getpeercert()` of the verified connection). For www.nseindia.in the subject must hold exactly one organizationName equal to `National Stock Exchange of India Ltd.`; another org, none, an empty/None cert, two orgs, or a different case/period is refused with ssl.SSLError (a requests SSLError, so connection-class and counted by the breaker), and the socket is closed. I check on every NEW TLS connection to .in, which includes the first of a session and is stricter than "once per session". Not checked for .com.
- Check 2, warm-up: the session warm-up and the breaker probe (which calls get_session) go to `https://www.nseindia.in/`. API requests go straight to `https://www.nseindia.in/api/corporates-corporateActions` (Referer on .in). The probe's DNS check resolves www.nseindia.in. `NSE_HOST` is now www.nseindia.in, plus `NSE_BASE`. The other call sites in the repository are untouched; nsearchives/archives unchanged.
- Tests (76 in test_R26d_ca_breaker.py): certificate right/wrong/missing/doubled/case; guarded connection with a fake TLS socket; .com not checked; refusal is connection-class; warm-up and API on .in; probe on .in; .com -> .in redirect followed with same path; the exact-match list above.
- Commands: `pytest` over the R26d, R26b (4 files), R26 tester, ingest_corporate_actions and real-deadline files: 603 passed. Pre-commit invariants 888 passed, 1 skipped.
- Mutants (restored, tree clean): org not compared -> 10 tests; cert check skipped on connect -> 2; "one org among others accepted" -> 2; warm-up back on .com -> 2; suffix host match -> 3; probe resolves .com -> 1. All killed.
- Not tested live (no network by rule): a real handshake with nseindia.in. LEAD's post-merge 20-symbol check is the first real one; a refusal would log the certificate message and count toward the breaker.
- Known flaky test, not mine: tests/test_R26b_ca_scan.py::test_250_symbols_give_exactly_two_progress_lines_and_one_summary failed once in a combined run (progress counts depend on the completion order of 4 worker threads) and passed 3 of 3 alone; it uses fake refresh_symbol and does not touch R26d code. For TESTER/LEAD.
