# APP-2: Next.js website, first slice (queue row 22b)

Status: assigned 2026-12-08 · Lane: DEV-A · Branch: `app/web` (from current main) · After R21-6.

## Goal
A website that shows what the LYNX API returns and nothing else: sign in with an access token, Lite summary, Pro signals, Max watchlist. No decision logic in the client; no trade execution, ever.

## Sources
v6 sections 13.1 and 13.2; CLAUDE.md forbidden list; api/main.py and api/snapshot.py (the response models are the contract); tests/api/fixtures/snapshot_ok.json.

## Allowed paths
`web/**`; also api/auth.py, api/snapshot.py and tests/api/test_api_auth.py, tests/api/test_api_snapshot.py for item 8 only.

## Exact behaviour
1. Next.js App Router with TypeScript (strict). Runtime dependencies: next, react, react-dom ONLY. Dev: typescript, @types/node, @types/react, @types/react-dom ONLY. Latest stable, exact versions, package-lock.json committed. Install with `npm install --ignore-scripts`; use `npm ci --ignore-scripts` after that. Anything else needs a NOTE first. Run `npm audit` and report it. Telemetry off (NEXT_TELEMETRY_DISABLED=1 in the npm scripts).
2. The browser never talks to the API and never holds the token in JavaScript. A server route takes the token from the sign-in form, checks it with GET /v1/lite/summary, and sets an HttpOnly, SameSite=Strict, Path=/ cookie (Secure in production; session cookie). Sign-out clears it. Both are POST and refuse a request whose Origin does not match the host. These are the only non-GET routes. Never log the token.
3. Server components fetch the API with `Authorization: Bearer` and `cache: "no-store"`. Base URL from LYNX_API_URL (server-only, no default; unset shows "API not configured"). No NEXT_PUBLIC_ variable.
4. Pages: `/` (what LYNX is, that it never trades, sign-in), `/summary`, `/signals`, `/watchlist`. Order, counts and published state come from the API as they are: no sort, filter, rank, threshold or calculation in web/. The tier is never guessed: a page calls its endpoint and shows the answer.
5. States, each with its own text: 401 (sign in again, cookie cleared by sign-out), 403 (your plan does not include this; show no data), 503 (its detail: auth not configured / no valid snapshot), network error, zero published signals, stale: true (visible banner with the decision date).
6. The disclaimer text from each object is shown on EVERY signal card and watchlist row and on the summary, in full, not behind a click. An object without a non-empty disclaimer is not rendered; the page shows an error instead.
7. No stop, target, price, quantity, order or broker field or button. Entry and exit rules are shown only when the API sends them. No charts in this slice (no price endpoint exists; index licensing is open). No external font, script, image or analytics. Security headers: CSP limited to self, X-Frame-Options DENY, nosniff, Referrer-Policy no-referrer. Readable at 360 px wide; semantic headings and tables; keyboard usable.
8. API follow-ups (TESTER, LOW): RecursionError in load_token_hashes gives 503 "auth not configured"; check load_snapshot for the same case (503 "no valid snapshot"); read the token file as utf-8-sig so a PowerShell BOM works. TESTER removes its own markers.
9. web/.gitignore for node_modules, .next and .env*; the shared exclude file hides .gitignore files, so add it with `git add -f web/.gitignore`. Stage everything else by explicit path; check `git diff --cached --name-only` before each commit.

## Tests to write first
With Node's built-in runner (node --test; no test dependency), keeping fetch, cookie and view-model code in plain .ts modules: every state in item 5; missing disclaimer refused; token absent from every rendered page and log; foreign Origin refused; cookie flags; API order preserved. One end-to-end script: API on the ok fixture with temporary lite/pro/max tokens, `next build` + `next start`, then check each page's HTML per tier (both on 127.0.0.1; stop both processes at the end). A static scan test: no sort/filter on signals, no NEXT_PUBLIC_, no external URL, no order/quantity/broker word in web source.
## Mutation proofs
(a) disclaimer dropped from the card; (b) 403 renders data; (c) cookie without HttpOnly; (d) client-side sort added; (e) Origin check removed.
## Passing check
Type check, node tests, `next build` and the end-to-end script green; tests/api and tests/invariants green.
## Evidence for the report
Dependency list with versions, npm audit output, page HTML size, a description of each page per tier.
## Out of scope
Passkeys, sign-up, payments, admin, charts, the snapshot exporter (APP-1b), deployment, mobile.

## Round 1 fixes (LEAD security review of 1a7be4e, 2026-12-08)
1. REQUIRED (LEAD's brief was wrong): Referrer-Policy `same-origin`, not `no-referrer`, in proxy.ts and in the layout metadata. With no-referrer, real browsers send `Origin: null` on form posts, so sign-in and sign-out are always refused. Keep refusing a null, missing or foreign Origin.
2. REQUIRED: a real-browser step in the e2e: headless Edge or Chrome already on the machine, driven over the DevTools protocol with Node's built-in WebSocket (no new package, temporary profile, stopped at the end). Type a pro token into the form, click sign in, land on /summary with data; open /signals; click sign out; /signals then says "Not signed in". No browser found = the e2e FAILS with a clear message. Show that it fails with no-referrer put back.
3. REQUIRED: the npm dev and start scripts listen on 127.0.0.1 only.
4. Forward-merge main (726286c). TESTER's findings, if any, join this round.
5. REQUIRED (TESTER, LOW): look up the sign-in error key and the 503 detail with Object.hasOwn or a Map. /?error=__proto__ makes the home page throw today; constructor and toString render an empty alert. Unknown keys show no alert. Test all three.
6. No change (TESTER, info): integer-like keys of published_counts come out in ascending order in any JSON object; accepted.
