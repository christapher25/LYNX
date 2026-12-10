APPROVED

Task: APP-2
Role: TESTER (verifier checks, lean mode)
Branch: app/web (checked detached at e8acd7d)
Head SHA: e8acd7d
Result: APPROVED
Date: 2026-12-08

## Findings
1. MINOR (for the later deployment task, not this slice). The Origin check matches the Origin host against the Host header. A reverse proxy that rewrites Host would refuse every sign-in (fails closed). It needs a line in the deployment brief.
2. MINOR (accepted by LEAD, recorded). Integer-like keys of published_counts come out in ascending numeric order, not necessarily the API's order. Today they are the same.

## Checks that passed
a. Every behaviour maps to the brief and Round 1:
   - Item 1. App Router + strict TS. Runtime next 16.5.1, react 19.3.1, react-dom 19.3.1; dev typescript 7.0.2 and the three @types; exact versions; lockfile committed; installed with --ignore-scripts; telemetry off through run-next.mjs; npm audit 0.
   - Item 2. The token lives only in an HttpOnly, SameSite=Strict, Path=/ session cookie (Secure in production). Sign-in and sign-out are the only non-GET routes, both refuse a foreign, missing or null Origin, and nothing logs the token. Round 1 item 1: Referrer-Policy same-origin, so real browsers send a real Origin; proven in the browser step.
   - Item 3. Server-side fetch with Bearer, no-store and redirect "error". LYNX_API_URL has no default. No NEXT_PUBLIC_.
   - Item 4. The pages are /, /summary, /signals and /watchlist. Rows keep the API's sequence; the scan finds no sort or filter. Every page calls its own endpoint, so the tier is never guessed.
   - Item 5. Each state has its own text: 401, 403 (no data), 503 with its detail, network error, not configured, zero published, stale banner.
   - Item 6. The disclaimer is shown in full on every card, every row and the summary. A missing or blank disclaimer turns the page into an error.
   - Item 7. There is no stop, target, price, quantity, order or broker field. Rules appear only when sent. There are no charts and no external resources. CSP is self plus a nonce for Next's own scripts; X-Frame-Options DENY, nosniff. The page works at 360 px and has semantic tables.
   - Item 8. Token file read as utf-8-sig. RecursionError fails closed in load_token_hashes and load_snapshot. TESTER's markers are removed and its BOM test is updated on tester/APP-2.
   - Item 9. web/.gitignore; staged by explicit path.
   - Round 1 items 2-5: real-browser e2e (Edge over DevTools, temporary profile, fails when no browser is found); dev and start bind to 127.0.0.1; main merged forward; own-key lookups.

   Choices the brief left open, all stated in the dev report and none widening anything: the CSP nonce; "Not signed in" without an API call when there is no cookie; sign-in accepted on 503 "no valid snapshot".
b. Nothing missing:
   - Every tests-first item has a test: each state, missing disclaimer, token absent from pages and logs, foreign Origin, cookie flags, API order, the e2e per tier, the static scan.
   - Mutations (a)-(e) and item 5 shown by the dev; TESTER killed 7 more.
c. No pre-registered value involved. The site shows the API's disclaimer (M3 NO-GO) verbatim.
d. Data rules: web/ computes nothing. No sort, filter, rank, threshold or calculation (static scan). Numbers are passed through, and strings are not coerced to numbers (TESTER test). CLAUDE.md holds: signal only, no execution, no broker word or field.
e. Conventions:
   - Allowed paths only: web/**, plus api/auth.py, api/snapshot.py, tests/api/test_api_auth.py and tests/api/test_api_snapshot.py for item 8 (`git diff --name-only main...e8acd7d`).
   - No other dependency.
   - No secret in the repo.
   - Servers on 127.0.0.1 only, all stopped after the e2e (checked).
f. Tests read:
   - The node tests assert exact states, texts and headers.
   - The static scan pins the forbidden constructs and the package list.
   - The e2e checks real HTML per tier and a real browser round trip.
g. Hand check: the tier table in APP-2-dev.md matches the e2e checks I ran.

| page | lite | pro | max |
|---|---|---|---|
| summary | data | data | data |
| signals | "not in your plan" | 3 cards in API order | 3 cards in API order |
| watchlist | "not in your plan" | "not in your plan" | 5 rows in API order (AAA, BBB, CCC, AAA, DDD), rules on published rows only |

   Not signed in: every protected page says "Not signed in". This matches the API's own tier matrix from APP-1.
- At e8acd7d: tsc 0; node tests 107/107 (117 with TESTER's file); e2e 42/42; tests/api 245 passed with TESTER's update; invariants 841 passed.
