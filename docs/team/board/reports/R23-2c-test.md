Task: R23-2c
Role: TESTER
Branch: tester/R23-2c (from row23/passkeys 20310cc, stacked on row23/rate-limits 0dd3447)
Head SHA: 20310cc. Tester branch SHA: 1b39c06 (20310cc + tests/test_R23-2c_tester.py, 52 tests: 47 pass, 5 strict xfail), nothing pushed.
Date: 2026-12-16
Result: APPROVED

APPROVED at 20310cc: passkey sign-in, token rotation, server-side sessions, IDOR and the default wiring behave as briefed; refusals are indistinguishable; every mutant on the security checks is killed. Two LOW configuration findings are pinned. Merge only after R23-2b (stacked).

## Findings
1. LOW, api/auth_types.py Settings (F1): refresh_ttl_s is not validated: zero or negative gives refresh tokens born expired, and nothing caps it. Fix: 0 < refresh_ttl_s <= a stated ceiling. Test: test_a_non_positive_refresh_ttl_is_refused (2 cases, xfail strict).
2. LOW, api/auth_types.py Settings (F2): rp_id, origin and rp_name of only spaces pass the emptiness check (no strip), and an http:// origin is accepted. A wrong RP fails every ceremony (closed), but plain http should be refused at configuration time. Fix: strip, require https (localhost excepted). Test: test_blank_or_plain_http_settings_are_refused (3 cases, xfail strict).
3. INFO: no absolute session lifetime: refresh tokens rotate for 30 days each, so an active session can live forever. Decide whether AUTH-3 wants a ceiling.
4. INFO: adding a passkey needs only a live access token (no fresh sign-in): a stolen 15-minute token can register an attacker's passkey. Consider step-up (recent sign-in) for /register/ in the recovery task.
5. INFO: CORS allows GET only (allow_methods), so a browser app on another origin cannot call the POST sign-in routes; fine for same-origin or native clients, note for the web app.
6. INFO: login/options writes one DB row per call before any proof; bounded by the sign-in rate limit and 5-minute sweep, but the IPv6 /64 gap in R23-2b (finding 1) lifts that bound. Fix that one.
7. INFO (DEV note 2 stands): there is no first-passkey path over HTTP; enrolment is the signup/recovery row.

## Verified
- Tokens: a refresh token is not an access token and the reverse (HTTP and service); refresh after access expiry works until the refresh token expires; an expired refresh token is a generic 401 and does not revoke; reuse of a spent refresh token revokes the session so the winner's new access token and refresh token die too; two concurrent refreshes of one token give at most one pair; logout kills the refresh token as well; revoke_all kills only that user's sessions; account deletion kills tokens and credentials; a tier change applies on the next request; odd tokens (empty, 5000 chars, spaces, unicode, "Bearer x") are simply unknown; no raw token or challenge is stored.
- Refusals: wrong key, unknown credential, wrong origin, no user verification and a malformed credential give the identical status, headers and empty body; a replayed assertion is 401 and a fresh challenge still works; challenges are fresh (>= 43 chars) and expired ones are swept; a registration challenge cannot sign in and a login challenge cannot register; extra, missing or non-JSON body fields are 422, GET on a sign-in POST route is 405.
- Registration: needs a live session and registers for that session's user only; a bad device label is refused before the challenge is spent; the same passkey cannot be registered twice by one user or by two; a user deleted mid-ceremony is refused.
- IDOR: someone else's id and a made-up id give the same 404; case, trailing slash, dot-segments and a suffix variant never answer 200; no token or a bad token is 401 even for a real id; the listing never carries keys or counters.
- Settings: TTL ceilings hold (access 900 s, challenge 600 s), empty settings refused; blank WEBAUTHN_* counts as unconfigured (503 path).
- R23-1b KNOWN_GAP tests (LEAD's question): diff of tests/test_R23-1b_tester.py between main d10551f and 20310cc touches only the two tests: both renamed, docstrings updated, expectations changed (RuntimeError for LYNX_ENV=prod; accounting == 2 and accounting_unset == 0); set-up lines and every other test untouched. CONFIRMED.

## Commands and results
- python -m pytest tests/test_R23-2c_tester.py tests/test_R23_2c_passkeys.py tests/test_R23-1b_tester.py tests/test_R23-1b_userstore.py tests/test_R23_2b_rate_limits.py tests/api -q: 518 passed, 3 skipped, 5 xfailed, 1 warning in 26.90s.
- My file three runs: 47 passed, 5 xfailed each. Pre-commit invariants passed on my commit. In-memory SQLite, software authenticator; no network, nothing under data\.

## Mutants killed (scratch, restored, tree clean)
Access-token kind unchecked (1+); refresh kind unchecked (2); refresh ignores a revoked session (3+); refresh expiry ignored (3+); logout does not revoke (3); revoke_all revokes only the first (2); IDOR check off (2); device label check off (3+); challenge sweep off (1). DEV's own mutants (challenge, origin, UV, counter, reuse) not repeated.

## For LEAD
Merge R23-2b first, then R23-2c with tester/R23-2c (it includes tester/R23-2b's commits). The set of real values (WEBAUTHN_*, Redis, master key) and the Redis integration tests are yours.
