CHANGES at 52e0f07 (R26b): the 60 s total deadline does not hold on the real requests stack. Everything else passes.

# R26b test and verify report (TESTER, 2026-12-10)
Head **52e0f07** on row26b/ca-scan-deadline. Tester branch **tester/R26b** (that head plus tests/test_R26b_tester.py: 75 passed, 2 xfailed), nothing pushed. Fakes only, plus one loopback probe (a throw-away server on 127.0.0.1, no NSE, no outside network).

## CHANGES 1 (HIGH, the point of the row): a trickling server still defeats the deadline
DEV-A's tests trickle with a fake `iter_content` generator that yields each byte as a chunk. The real stack does not: `iter_content(8192)` calls urllib3 `read(8192)`, which blocks until 8192 bytes arrive (or EOF); every trickled byte resets the 20 s socket read timeout, so the loop never reaches the deadline check. Probe on the real `requests.Session` against a 127.0.0.1 server, deadline set to 2 s:
- Content-Length body, one byte per 0.25 s: NOT cut at 2 s; ran 10 s and ended only because the server stopped (ChunkedEncodingError). At 1 byte/s a single 8192-byte chunk would take 2.3 hours: this is the 12-10 stall, unchanged.
- Trickled response headers (one byte per 0.25 s): `session.get` returned after 31 s; the deadline is first checked after it returns.
- Chunked encoding with tiny chunks: cut at 2.0 s as designed (the only trickle form the fake models).
So the stated hard bound of 249 s per request is false for a trickle; for a stalled-but-trickling server there is no bound.
Fix ideas (DEV-A's choice): a `threading.Timer` at the deadline that closes the response/socket (`resp.raw`, and for headers the adapter's connection), which unblocks the read from another thread and leaves no thread blocked; or read with a small `chunk_size` through `resp.raw.read1` / `raw._fp`-level socket reads. Whatever is chosen: test it on a loopback server like mine. The two tests are in my file as `xfail(strict=True)` (`test_real_stack_content_length_body_trickle...`, `test_real_stack_header_trickle...`); they flip to XPASS (a failure) when fixed, so remove the marker then.

## Verified, no finding
- **Size cap:** exactly the cap passes, one byte over is refused; decoded bytes are counted; reading stops at once; response closed.
- **Closing:** closed on 200, on 403/404/429/500/503/204 (without reading), on cap, on deadline, on a reader that raises mid-body, on a late-returning get, and in the bootstrap.
- **Retries:** exactly 3 attempts for ConnectionError, ReadTimeout, ConnectTimeout, RequestDeadlineError, ValueError, bad JSON, empty body, invalid UTF-8, a non-list. A RuntimeError is not retried (1 call). The last error is the one raised. The rate limiter is taken once per attempt (3 for 3, 1 for 1). Backoff with no jitter is exactly [2, 5] and never a third sleep. Two WARNINGs name symbol, year, "1/3" and "2/3". A failed symbol leaves the file byte for byte, no tmp, and a first-year failure does not go on to the second year.
- **Progress:** 100 symbols give 1 line, 101 and 199 give 1, 200 gives 2, 300 gives 3. Counts (ok/skipped/failed/new) are right across a retry round (round two restarts at its own total). A frozen clock does not divide by zero.
- **Watchdog:** fires once per quiet period (not every 15 s poll), names only the in-flight symbols with their durations, silent on a fast run, stops (thread gone) on a normal end and when the run raises, is a daemon, never kills (the slow symbol finishes ok).
- **Own log:** holds the progress and summary lines; the sink is removed after a normal and after a failed run (later log lines do not reach the file); exit code 1 when a symbol fails.
- **Sub-division:** all 14 spellings I tried match in CATEGORY only, TEXT only and alone (case, double space, tab, newline, NBSP, thin space, ideographic space, fullwidth letters, plural, padding); near misses (`sub`, `sub-div`, `sudivision`, `sub vision`) do not; the buyback veto still wins for both new spellings in either field; the list is the old twelve plus two. DEV-A's edits to my R26 tests only move the old gap to the owner's rule.
- **Existing tests:** corporate-actions, R26 daily refresh, my R26 tests, run_data_refresh: unchanged and green.

## INFO
- A 404 (permanent) is retried 3 times (security noted it).
- Unicode hyphen or zero-width characters in the sub-division spellings still do not match (pinned).
- Documented worst case 3 x (60 + 20) + 7 + 2 = 249 s: arithmetic checked (a test pins it), but see CHANGES 1.

## Suites (3 passes)
test_R26b_tester + test_R26b_ca_scan + test_R26_tester + test_R26_daily_refresh + the corporate-actions test files: 685 passed, 2 xfailed, each pass.

## Mutants (scratch copy of 52e0f07 + my file; each killed by a named test)
No total deadline; cap `>=`; 4 attempts; response not closed; limiter outside the attempt; progress every 50; watchdog unthrottled; watchdog not stopped; sink kept; ValueError not retried; failed not counted: all killed (names in the run log). The rest (new actions not counted, watchdog names none, flat backoff, unbounded bootstrap): see the addendum below.

## Verdict
CHANGES at 52e0f07: fix the deadline for trickled bodies and headers on the real stack. Re-send the head and I re-run.

---
# Round 2 (head 44cdadb): APPROVED at 44cdadb
Tester branch **tester/R26b2** (44cdadb + tests/test_R26b_tester2.py, 15 tests). Loopback servers on 127.0.0.1 only, plain and TLS (a throw-away self-signed cert made in the test with `cryptography`; the test skips if it is missing).
- **My two xfails** (body trickle, header trickle) are now real passes in tests/test_R26b_tester.py; the first round's CHANGES 1 is fixed.
- **TLS:** trickled body and trickled headers cut at the deadline (0.5 to 1.6 s for 0.6); a fast response is ok and the connection is reused (one accept for two requests); reused connection then a trickle is cut and the session still works; a silent TLS handshake is bounded by the connect timeout (the raw socket is detached by ssl wrapping, so the timer cannot reach it; the 10 s connect timeout bounds it, inside the 60 s).
- **Keep-alive:** five reuses on one socket, then past every old timer, still one accept: an old timer never kills a pooled healthy socket.
- **Kill racing a finish:** 40 requests with a 0.05 s deadline against a server answering at 0.05 s: every result is ok or RequestDeadlineError, none hangs (all < 1 s), no timer thread left, no thread growth, and the next request works.
- **After a kill:** the next requests get a fresh connection and succeed; 15 killed requests in a row leave no thread.
- **Concurrency:** 4 requests in flight on one session while a fifth is killed at 1.5 s: the four finish ok (>= 1 s), untouched; 18 parallel requests (6 trickles, 12 fast): each gets its own result; a holder on thread A never kills thread B's request.
- **Gzip bomb** on the real stack is refused by decoded size.
- INFO: a kill landing between the last chunk and `finish()` can kill a socket that goes back to the pool; urllib3 drops a dead pooled socket on reuse, so at worst one attempt fails and tenacity retries (my race test shows only ok or deadline errors).
- INFO: `session.close()` after a kill and `shutdown` before `detach` were not needed to pass on Windows (mutants survived); they are cheap guards for other platforms and for a pooled-socket case. The "expired after the loop" check also survived (an early EOF gives a short body that fails JSON parsing, so it is retried anyway).
- INFO: a hung request counts as a kill for the "timer never expires" mutant (every trickle test waits for the server to finish).
Suites: 892 passed, each of 3 passes (R26b, R26, corporate-actions and refresh files). Mutants killed by a named test: no expiry (hang), no getresponse note, timer not cancelled, global holder (not thread-local); done flag and no-detach killed by DEV-A's tests, not mine.
APPROVED at 44cdadb.
