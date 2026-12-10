APPROVED

Task: APP-2
Role: TESTER
Branch: app/web (tested detached at e8acd7d, Round 1); tester tests on tester/APP-2
Head SHA: e8acd7d
Tester branch SHA: b329eb5 (one commit on e8acd7d: tests/api/test_APP-1_tester.py updated for item 8, web/test/tester-app2.test.ts new; staged by explicit path, `git diff --cached --name-only` checked)
Result: APPROVED
Date: 2026-12-08

## Findings
1. Round 0 finding 1 (LOW, `/?error=__proto__` throws; inherited names render an empty alert): FIXED. Both sign-in errors and 503 details now go through `own()` (Object.hasOwn). I checked every Object.prototype name.
2. Round 0 finding 2 (info, integer-like keys of published_counts come out ascending): no change, accepted by LEAD.
3. Info. `sameOrigin` compares the Origin's URL host with the Host header and ignores the scheme. Behind a TLS-terminating proxy that rewrites Host, sign-in would be refused (fails closed). Deployment is out of scope; this is worth a line in the deployment task.
No new findings.

## APP-1 tester file (item 8)
- test_deeply_nested_token_file_is_503_not_500[list|dict]: strict xfail marker removed; passes (503 "auth not configured", no-store).
- test_token_file_with_a_utf8_bom_fails_closed is replaced by test_token_file_with_a_utf8_bom_is_read. A BOM file is now read and the tiers still hold: pro 200, pro on max 403, an unknown token 401.
- Added: a double BOM gives 503, and a UTF-16 file (PowerShell 5.1's `>` default) gives 503. Both still fail closed.
- tests/api is green with these: 245 passed, no xfail left.

## Commands and results (Node 25.4.0 from C:\Program Files\nodejs; everything bound to 127.0.0.1)
- `npm ci --ignore-scripts` → ok. `npm audit` → "found 0 vulnerabilities".
- `npx tsc --noEmit -p tsconfig.json` → exit 0, my test file included.
- `node --test "test/**/*.test.ts"` → 107/107 at e8acd7d; 117/117 with my file.
- `node scripts/e2e.mjs` (LYNX_PYTHON = main venv; fresh next build) → `42/42 checks passed`, exit 0.
  - The 6 real-browser steps (headless Edge) passed: sign-in with a pro token lands on /summary with data; /signals shows the published signals; the token is not readable from page JavaScript; sign-out goes home; /signals then says "Not signed in".
  - Headers checked: Referrer-Policy same-origin, CSP self + nonce on all 9 scripts, X-Frame-Options DENY, nosniff, no x-powered-by.
  - Afterwards: no node, python, msedge or chrome process with lynx, next start, uvicorn or remote-debugging in its command line, and no lynx-* folder in %TEMP%.
- Round 0 run at 1a7be4e for comparison: 36/36 e2e checks, 101 node tests (no browser step then; LEAD found the Origin: null problem).
- `python -m pytest tests/api tests/invariants/test_api_no_decision_logic.py -q` → `245 passed` (with my APP-1 edits).
- Invariants: pre-commit hook on b329eb5 → `841 passed, 1914 warnings in 81.01s`.
- Branch contains main 726286c. The commits hold no node_modules, .next, __pycache__ or .env file.

## Tests added (web/test/tester-app2.test.ts, 10) and the mutant each killed
Mutants were applied to a scratch copy (git archive of e8acd7d), run with `node --test`, and restored. The restored copy gives 10/10.
- w1 own() without Object.hasOwn → signInError over every Object.prototype name; a 503 detail of an inherited name
- w2 sameOrigin by substring → the sameOrigin cases: other port, subdomain, look-alike `127.0.0.1:3000.evil.com`, `null`, no Host, a non-URL origin
- w3 API redirects followed → callApi: a redirect is a network failure, never followed
- w4 any 2xx counted as data → callApi: 201/302/empty-200 give bad_response
- w5 503 detail matched loosely at sign-in → only the exact "no valid snapshot" signs in; "No valid snapshot", a trailing space and "__proto__" set no cookie
- w6 numeric strings coerced → a "0.95" percentile or a "2" count hides the page
- w7 cookie token not validated → tokenFromCookie: round-trip of `;,=%` and refusal of a broken escape, a space, and 513 characters
- Also passing, no dedicated mutant: one bad watchlist row in the middle hides the whole page; the disclaimer text is passed through exactly.
- The dev's mutation proofs (a)-(e) and the Round 1 item 5 mutation are in APP-2-dev.md. The dev showed the no-referrer regression with the browser step (38/42).

## Flakiness
3 runs each of `node --test "test/**/*.test.ts"` → `pass 117, fail 0`, and of `pytest tests/api tests/invariants/test_api_no_decision_logic.py` → `245 passed`. The e2e ran once for 42/42 (it builds and starts real servers and a browser, about 2 minutes).

## For LEAD
Merge tester/APP-2 (b329eb5) with the task: it carries the APP-1 tester file update, so tests/api stays green after the merge.
