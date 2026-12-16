Task: APP-2
Role: DEV-A
Branch: app/web
Head SHA: e8acd7d
Result: READY
Date: 2026-12-08

## Commits (from main 068d1f6; everything staged by explicit path, web/.gitignore with `git add -f`; `git diff --cached --name-only` checked before each commit)
- 2c7ca9a item 8 (Python): token file read as utf-8-sig; RecursionError fails closed in load_token_hashes and load_snapshot
- fdffb4e web/: the site, lib modules, node tests, static scan
- 1a7be4e web/scripts/e2e.mjs

## Dependencies (exact versions, web/package-lock.json committed; `npm install --ignore-scripts` once, then `npm ci --ignore-scripts`)
- Runtime: next 16.5.1, react 19.3.1, react-dom 19.3.1
- Dev: typescript 7.0.2, @types/node 26.6.11, @types/react 19.3.3, @types/react-dom 19.3.0
- All are the npm "latest" tags on 2026-12-08. TypeScript 7.0.2 is the new native compiler: checked first that `tsc --noEmit` and `next build` both work with it. Next 16.5.1 runs its type check with TS 7.
- `npm ci --ignore-scripts`: 32 packages. `npm audit`: "found 0 vulnerabilities".
- `npm ls` marks 3 packages extraneous: @emnapi/runtime 1.11.3, @img/sharp-wasm32 0.35.6, tslib 2.9.1. They come from the lockfile's optional image-tooling entries that npm resolved for this platform. Nothing in web/ imports them, and they add nothing to package.json.
- Telemetry: NEXT_TELEMETRY_DISABLED=1 is set by web/scripts/run-next.mjs, which the dev/build/start scripts call (a `VAR=1 cmd` prefix does not work in Windows npm scripts).
- Node: 25.4.0 from C:\Program Files\nodejs (not on PATH in my shell). The node tests use Node's built-in runner with native type stripping, so there is no test dependency.

## What was built
- lib/api.ts: the only place the site calls the API. Server-side only, Bearer token, cache "no-store", redirect "error". LYNX_API_URL is server-only with no default; unset gives "API not configured". Each answer maps to one state: ok / signed_out / unauthorized (401) / forbidden (403) / unavailable (503 + detail) / network / not_configured / bad_response.
- lib/views.ts: turns a state into what a page shows.
  - Rows keep the API's sequence and numbers pass through as sent: no sort, filter, rank, threshold or calculation.
  - If any object lacks a non-empty disclaimer, or any field has the wrong type, the whole page becomes the "Cannot show this answer" error.
  - Only listed fields reach a page, so an extra field such as stop/target is dropped.
- lib/session.ts: sign-in and sign-out handlers on standard Request/Response.
  - Origin must equal the Host, otherwise 403 with no cookie. A missing or "null" Origin is also refused.
  - Token format: 1-512 printable ASCII characters, checked before calling the API.
  - One check against /v1/lite/summary. Accepted → 303 to /summary with `lynx_session=<token>; HttpOnly; SameSite=Strict; Path=/` (+ `; Secure` when NODE_ENV=production). It is a session cookie with no Max-Age.
  - A 503 "no valid snapshot" also signs in, because the API checks the token before the snapshot. Other failures go to `/?error=<key>` with a fixed message on the home page; the query value is never echoed.
  - Sign-out sets Max-Age=0. Nothing logs.
- app/api/session/route.ts (POST sign-in) and app/api/session/signout/route.ts (POST sign-out) are the only non-GET routes; GET on them gives 405.
- lib/server.ts: reads the HttpOnly cookie through next/headers, calls the page's endpoint and builds the page model.
- proxy.ts sets these headers on every response:
  - CSP `default-src 'self'; script-src 'self' 'nonce-<per request>'; style-src 'self'; img-src 'self'; font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'`
  - X-Frame-Options DENY, X-Content-Type-Options nosniff, Referrer-Policy no-referrer
  - The nonce exists because Next's App Router puts inline bootstrap scripts in every page. Next reads the nonce from the request's CSP header and puts it on each of its scripts (the e2e checks that every script carries it). 'unsafe-eval' is added only in `next dev`.
- next.config.ts: poweredByHeader false.
- No client component, no external font, script, image or analytics, no browser storage. Navigation is plain links and forms, so the site works without JavaScript.

## Pages per tier (e2e, fixture snapshot dated 2026-09-25 so the API marks it stale)
| page | not signed in | lite | pro | max |
|---|---|---|---|---|
| / | About text ("LYNX never places trades and does not connect to any brokerage"), sign-in form | same | same | same |
| /summary | "Not signed in" | stale banner with 2026-09-25, decision date and generated time, published count per horizon (20: 2, 60: 1), disclaimer in full (10,410 B) | same (10,410 B) | same (10,410 B) |
| /signals | "Not signed in" | "Your plan does not include this page.", no data (8,512 B) | stale banner, metadata (model version, gate q/cap/arm, source), 3 cards in the API's sequence (AAA 20, BBB 20, AAA 60), each with rank, percentile, entry rule, exit rule and its disclaimer in full; CCC and DDD (unpublished) absent (14,652 B) | same (14,652 B) |
| /watchlist | "Not signed in" | "not in your plan", no data (8,524 B) | "not in your plan", no data (8,524 B) | every row in the API's sequence (AAA, BBB, CCC, AAA, DDD) with published yes/no; entry/exit rules on published rows only ("not sent" on CCC and DDD); each row's disclaimer in full on the line below it (17,291 B) |
Other states, each with its own text (unit tests): 401 "Sign in again" with a sign-out button; 503 with its detail ("auth not configured" / "no valid snapshot"); network error; API not configured; unusable answer; zero published signals ("No published signals for this decision date."); stale banner.
Layout: one column, the tables scroll sideways inside a focusable region at 360 px; semantic headings, a table caption, th scope, a skip link and visible focus outlines.

## Commands and results
- npx tsc --noEmit -p tsconfig.json (TS 7.0.2, strict + noUncheckedIndexedAccess): exit 0
- node --test "test/**/*.test.ts": 101 tests, 101 pass. Before the lib code existed, every test file failed to load.
- node scripts/e2e.mjs (fresh next build + next start + real API): 36/36 checks passed. Both process trees are stopped with taskkill /T at the end; no leftover node or python process.
- python -m pytest tests/api -q: 224 passed, 3 failed. All 3 are in TESTER's tests/api/test_APP-1_tester.py and are expected after item 8 (see below).
- tests/invariants: the pre-commit hook passed on all three commits.

## Tests
- test/api.test.ts (21): Bearer + no-store + exact URL; trailing slash; 401/403/500/404; 503 details; network error; a 200 that is not JSON; unset base URL (no call); no token (no call); apiBaseUrl reads LYNX_API_URL; no state carries the token.
- test/views.test.ts (44):
  - data views; API order kept; watchlist rules only when sent
  - every state × 3 pages gives its own message with no data; the 503 detail is shown; texts are all different
  - 403 shows no data
  - a missing, empty, blank or non-string disclaimer on the summary, any signal or any watchlist row turns the whole page into an error
  - malformed bodies; zero published; stale passed through; extra fields such as stop dropped; no token in a page model
- test/session.test.ts (24): cookie flags in production and outside it; cleared cookie; sameOrigin cases; sign-in outcomes for 200/503 no snapshot/401/403/503 auth/500/network/not configured; malformed tokens (no API call); foreign or missing Origin refused for sign-in and sign-out (no cookie, no call); sign-out; the token never appears in a Location, a body or any console output.
- test/static-scan.test.ts (12):
  - no .sort/.filter/.reverse in app/, components/, lib/, proxy.ts or next.config.ts; no NEXT_PUBLIC_; no external URL
  - none of the words order, quantity, broker, buy, sell, stop, target, price, execute
  - no "use client"; no next/font, next/script, next/image, <script>, <img> or @import; no browser storage
  - only lib/api.ts uses fetch; the only route handlers are the two POSTs; the card, the row and the summary render the disclaimer
  - package.json has exactly the allowed packages with exact versions and telemetry off
- e2e (36 checks): headers; nonce on every script; home text and form; the three pages without a cookie; foreign and missing Origin refused; wrong token; GET on the session route is 405; per tier: sign-in cookie flags and each page's content as in the table above; sign-out; no token in any page or in the API/Next output; no stop/target/quantity/broker word in any page.

## Mutation proofs (applied, tests run, restored with git checkout --; git status clean)
- (a) disclaimer removed from SignalCard: static scan "the signal card and the watchlist row render the disclaimer"; e2e "pro/max: signals shows the published rows ... each with its disclaimer"
- (b) 403 turned into data (api.ts returns ok with the body): "status 403 -> forbidden", "sign-in: 403 -> /?error=invalid"; e2e "lite: signals ... shows no data", "lite/pro: watchlist ... shows no data"
- (c) cookie without HttpOnly: 4 session tests, incl. "session cookie flags (production)"
- (d) client-side sort of signals: "signals keep the API order exactly (no sort)" and static scan "no client-side ordering or filtering"
- (e) Origin check removed from sign-in: "sign-in and sign-out refuse a foreign or missing Origin" (both cases)

## Item 8 (API follow-ups) and TESTER's markers
- api/auth.py: read_text(encoding="utf-8-sig"); except (OSError, ValueError, RecursionError). api/snapshot.py load_snapshot: RecursionError added to the except.
- A deeply nested snapshot already gave None (pydantic's own recursion limit raises a ValidationError); it is now pinned by tests.
- Tests added: test_api_auth.py (deep list/dict → not configured; BOM file is read) and test_api_snapshot.py (deep list/dict refused; a RecursionError during parsing refused).
- TESTER, in tests/api/test_APP-1_tester.py:
  - test_deeply_nested_token_file_is_503_not_500[list] and [dict]: strict xfails that now XPASS. Please remove the marker.
  - test_token_file_with_a_utf8_bom_fails_closed pins the OLD behaviour (a BOM file gave 503). Item 8 makes a BOM file valid, so that test now fails by design and needs your rewrite.

## Where I differed from the brief, and choices it left open
- CSP: 'self' plus a per-request nonce for Next's own inline scripts. Without the nonce, every page's bootstrap scripts are blocked. The site still works without them (server-rendered, plain forms and links), but the browser would log CSP errors on every page. No external source is allowed either way.
- Pages show "Not signed in" without calling the API when there is no cookie, since the API would answer 401 anyway. With a cookie, every page calls its own endpoint and shows the answer, so the tier is never guessed.
- A 503 "no valid snapshot" at sign-in signs the user in (the token was accepted), and /summary then shows the 503 state.
- The e2e uses LYNX_PYTHON (default "python") to start the API. Here: C:\Users\chris\PycharmProjects\LYNX_V1\.venv\Scripts\python.exe. It calls create_app with the temp fixture and token files, so nothing is written under data\.
- web/.gitignore also ignores next-env.d.ts (Next regenerates it) and *.tsbuildinfo. Next added allowJs to tsconfig.json during its first build; I kept it.

## For LEAD: no long job
To run locally: `cd web; npm ci --ignore-scripts; npm run build; set LYNX_API_URL=http://127.0.0.1:8000; npm run start`.

## Round 1 (2026-12-08): head e8acd7d, Result: READY
Commits: 74ef790 forward merge of main 726286c (no conflicts); e8acd7d the fixes.
1. Referrer-Policy is now `same-origin` in proxy.ts and in the layout metadata. A null, missing or foreign Origin is still refused (lib/session.ts unchanged).
   Test: static scan "Referrer-Policy is same-origin"; the e2e header check now expects same-origin.
2. Real-browser step in web/scripts/e2e.mjs.
   - Browser: headless Edge (C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe); Chrome is the fallback. LYNX_BROWSER, when set, is the only candidate. The browser gets a temporary profile and `--remote-debugging-port=0` (the port is read from the profile's DevToolsActivePort). It is driven with Node's built-in WebSocket over the DevTools protocol, with no new package.
   - Steps: open /; type the pro token with Input.insertText; click "Sign in". It must land on /summary showing "Published signals per horizon". Then /signals with exactly 3 signal cards; check the token is not in document.cookie (HttpOnly); click "Sign out", which goes home; /signals then says "Not signed in".
   - Teardown: Browser.close over DevTools, wait for the exit, kill the process tree only as a fallback, then delete the profile. With only the kill, Windows held the profile folder for more than 15 s, so a leftover folder is reported as a WARNING, not a crash. In the final runs no folder was left.
   - No browser found: the e2e FAILS. With LYNX_BROWSER=C:\no\such\browser.exe: "FAIL real browser found (Edge or Chrome; set LYNX_BROWSER) (no browser found: the browser step cannot run)", 35/36, exit 1.
   - With no-referrer put back (proxy.ts and layout, fresh build): FAIL "browser: signing in with a pro token lands on /summary with data". The browser stayed on /api/session, refused because it sent Origin: null. /signals and sign-out also fail, as does the header check: 38/42, exit 1. Restored with git checkout --.
3. package.json: "dev": "node scripts/run-next.mjs dev -H 127.0.0.1", "start": "node scripts/run-next.mjs start -H 127.0.0.1". Pinned by the static scan "dev and start listen on 127.0.0.1 only".
4. main 726286c merged forward (74ef790).
5. (TESTER finding 1, LEAD item 5)
   - The home page's error text moved to lib/views.ts signInError(raw). It and the 503 detail lookup go through own(): `typeof key === "string" && Object.hasOwn(table, key)`. So "__proto__", "constructor", "toString" and other inherited names give no text, and the query value is never echoed.
   - Tests: signInError with known, inherited, unknown, empty, missing and array values; a 503 detail of __proto__, constructor or toString gives the generic text plus the detail.
   - Mutation (the hasOwn guard removed): those 4 tests fail. Restored.
TESTER finding 2 (published_counts key order): no change, per LEAD. For the record: the summary response has no horizons array, and JSON.parse already orders integer-like keys before web/ code sees them.

Commands at e8acd7d:
- tsc exit 0
- node tests 107/107
- node scripts/e2e.mjs (fresh next build): 42/42, exit 0, no leftover process or temporary folder
- npm audit: 0 vulnerabilities
- python -m pytest tests/api: 224 passed, plus the same 3 expected failures in TESTER's test_APP-1_tester.py from item 8 (two XPASS strict; the BOM test pins the old behaviour)
- invariants: pre-commit passed
Page HTML sizes are unchanged from the table above.
