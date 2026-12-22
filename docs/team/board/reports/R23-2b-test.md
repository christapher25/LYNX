Task: R23-2b
Role: TESTER
Branch: tester/R23-2b (from row23/rate-limits 0dd3447)
Head SHA: 0dd3447. Tester branch SHA: 97a8230 (0dd3447 + tests/test_R23-2b_tester.py, 24 tests: 22 pass, 2 strict xfail), nothing pushed.
Date: 2026-12-16
Result: APPROVED

APPROVED at 0dd3447 (lean mode). Limits, Retry-After, fail-closed sign-in and fail-open read-only, the body and timeout guards all behave as briefed; two LOW keying gaps are pinned as strict xfail and do not block.

## Findings
1. LOW (security), api/ratelimit.py check / api/main.py:157: the counter key is the exact peer string. An IPv6 customer owns a /64, so rotating the low 64 bits gives unlimited fresh counters and voids both the per-IP and the strict sign-in limit. Fix: key IPv6 by its /64. Test: test_addresses_in_one_ipv6_64_share_the_sign_in_counter (xfail strict). Matters only when the listener is reachable over IPv6 (today 127.0.0.1 only, behind a proxy later, see 3).
2. LOW: ::ffff:1.2.3.4 and 1.2.3.4 are different keys (dual-stack). Fix: unmap before keying. Test: test_an_ipv4_mapped_address_is_the_same_client_as_the_plain_ipv4 (xfail strict).
3. INFO (DEV note 2 stands): no proxy header is trusted; behind a reverse proxy all clients share the proxy's IP key. A trusted-proxy setting is needed before that deployment; with it, keying (1, 2) applies to the forwarded address.
4. INFO: the limiter's Redis call is synchronous inside an async middleware; a slow (not dead) Redis blocks the event loop for up to the 0.25 s timeout per call (two calls with a token) until the 5 s circuit opens. Bounded, not a defect today.
5. INFO: fixed window allows up to 2x the cap across a boundary (pinned); a request with no peer address shares one "unknown" counter (pinned); /v1/auth without the trailing slash is not sign-in class (DEV pinned, no such route exists).

## Verified
Encoded sign-in paths (/v1/%61uth/x, /v1/%72ecovery/x, /v1/auth/%2e%2e/...) are counted in the strict class; /v1/authx is not; a store raising an unexpected error never lets a sign-in request through; odd or 9 KB Authorization headers do not crash; 429 body is the fixed text with an integer Retry-After >= 1; the window key rolls over; two tokens do not share a counter; guards: a small declared length with a bigger real body is 413, absurd lengths (26 digits, 1e9, 65537) are refused without running the app, chunk totals counted across chunks (exact limit passes, one over is 413), both headers present is bounded, no-body GET waits for nothing, websocket/lifespan pass through.

## Commands and results
- python -m pytest tests/test_R23-2b_tester.py tests/test_R23_2b_rate_limits.py -q: 66 passed, 2 skipped, 2 xfailed, 1 warning in 3.78s (the 2 skips are DEV's opt-in Redis tests, LEAD runs them).
- My file three runs: 22 passed, 2 xfailed each. Pre-commit invariants passed on my commit. No Redis, no network, nothing under data\ or logs\jobs\.

## Mutants killed (scratch, restored)
Sign-in class off (3+ tests); guard body total not counted (3); Content-Length limit off (3); token key constant/shared (2).

## For LEAD
Merge tester/R23-2b with the task. The two new skips need --allow-new-skips (DEV's note). Redis integration tests (LYNX_REDIS_INTEGRATION=1) are yours.
