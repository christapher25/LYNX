Task: R26d
Role: TESTER (edge-case tests and security review, lean mode)
Branch: tester/R26d-r3 (from row26d/ca-breaker 4ec82c4)
Head SHA: 4ec82c4 (round 3, OWNER AE). Tester branch SHA: 19a713f (4ec82c4 + tests/test_R26d_tester.py, 52 tests), nothing pushed. Supersedes tester/R26d-r2 (4c684ce, for 16b6182).
Result: APPROVED
Date: 2026-12-15

APPROVED at 4ec82c4: www.nseindia.in is allowed by exact match only, every new TLS connection to it must carry exactly one subject organizationName equal to "National Stock Exchange of India Ltd.", and TLS verification stays on. I tested the certificate check against a real TLS handshake (own throw-away CA and server on 127.0.0.1, no network), not only fakes. Nothing new found.

## Findings
1. INFO: certificate pinning is by organisation name, as the owner asked, so it is only as strong as the CA system: a CA that issues a certificate with that organisation to someone else would pass. Out of scope; the owner decided AE.
2. INFO: the organisation check runs on every NEW TLS connection to www.nseindia.in; a kept-alive connection is not re-checked (the certificate cannot change within one connection). www.nseindia.com is not checked, and nothing is requested from it except the redirect answer; every follow-up request goes to .in and is checked. A cert refusal is an SSLError, so it counts toward the breaker.
3. INFO (carried): a 200 with a bad body resets the breaker; a 404 neither counts nor resets. By design.
4. INFO: DEV notes tests/test_R26b_ca_scan.py::test_250_symbols_give_exactly_two_progress_lines_and_one_summary failed once in a combined run (thread-completion order). It passed in all my runs (3 of 3 this cycle, as part of the 350). Not R26d code; I did not chase it.
5. INFO: catboost_info/ untracked in the worktree (not ours).
6. NOTE for whoever writes tests against localhost on Windows: connecting to the name `localhost` costs 2 s per request (IPv6 attempt first); my TLS tests use 127.0.0.1 for that reason. Not a product issue.

## Commands and results (detached at 4ec82c4, then my branch)
- python -m pytest tests/test_R26d_ca_breaker.py tests/test_R26d_job_state.py tests/test_R26b_ca_scan.py tests/test_ingest_corporate_actions.py tests/test_run_data_refresh.py -q: 350 passed (16 s).
- Tester file three runs: 52 passed each time (about 9.5 s).
- Pre-commit hook on my commit passed the invariant suite (full suite not rerun separately).
- Nothing written under data\ or logs\jobs\; no job started; no network (the TLS server listens on 127.0.0.1 only and is shut down by the fixture).

## Tests added this round and mutants killed on 4ec82c4 (scratch edits, restored by git checkout, tree clean)
Round-2 tests updated for the new allowed set (nseindia.in without www, a trailing dot, .in.evil.net, evil-nseindia.in, www.nseindia.co.in are refused; the redirect fuzz now asserts every followed URL goes to an ALLOWED_HOSTS host over https on port 443). Real-TLS tests: correct organisation accepted and a second request works; no organisation, another organisation, different case, missing final period, two organisations (one right, one wrong) and the right one twice are all refused with a requests SSLError that is connection-class, and the next attempt on a fresh connection is refused too; a host outside the checked set is not checked; an untrusted CA fails verification even with the right organisation; the guard fails closed on a missing, empty or organisation-less certificate; the production constants are exactly the owner-approved ones.
| Mutant | Killed by |
|---|---|
| certificate check skipped in connect() | the real-TLS refusal tests (all 6 cases) |
| organisation compared as "in list" | the two-organisation cases |
| organisation compared case-insensitively | the lower-case case |
| no certificate object accepted | test_the_guard_fails_closed_when_there_is_no_peer_certificate_object |
| any organisation accepted | the wrong, different-case and period cases |
| CERT_CHECKED_HOSTS emptied | fail-closed test and the constants test |
Earlier-round mutants (host list, suffix match, nseindia.in no-www, port, userinfo, trip-path guard, run_id, breaker stop) still killed; their tests pass unchanged.

## For LEAD
- Merge tester/R26d-r3 (19a713f) with row26d/ca-breaker 4ec82c4; it replaces tester/R26d-r2, -r1 and tester/R26d (all SUPERSEDED, can be dropped).
- CI note: `cryptography` is in the main venv and lockfile but NOT in requirements/base.txt. The 9 real-TLS test cases (the certificate-organisation set) call pytest.importorskip, so in the base.txt-only CI-equivalent venv they SKIP and the other 43 run. If ci_equivalent flags them, add the skip ids to tests/invariants/ci_expected_skips.txt (reason: cryptography not in base.txt). I did not run the clean-clone CI-equivalent check; that is yours.
- The first real handshake with nseindia.in is your 20-symbol live check. A refusal would log "does not carry organizationName" and count toward the breaker.
