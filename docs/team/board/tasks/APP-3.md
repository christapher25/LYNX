# APP-3: mobile app, first slice (queue row 22c)

Status: assigned 2026-12-08 · Lane: DEV-A · Branch: `app/mobile` (from main 5f5aca9)

## Goal
A React Native (Expo) app that shows what the LYNX API returns and nothing else: sign in with an access token, Summary, Signals, Watchlist. No decision logic in the client; no trade execution, ever.

## Sources
v6 sections 13.2 and 13.3; CLAUDE.md forbidden list; api/main.py (contract); web/lib/api.ts and web/lib/views.ts (the accepted states and rules).

## Allowed paths
`mobile/**` only.

## Exact behaviour
1. Expo managed workflow, TypeScript strict. Runtime dependencies: expo, react, react-native, expo-secure-store ONLY, at the versions the current stable Expo SDK requires. Dev: typescript, @types/react, @types/node ONLY. Exact versions, package-lock.json committed, `npm install --ignore-scripts`, then `npm ci --ignore-scripts`. Anything else (navigation, Metro or Babel presets the bundler insists on) needs a NOTE first, with the error. Report `npm audit` with each finding's path; no `audit fix --force`. EXPO_NO_TELEMETRY=1 in the scripts. No Expo account, EAS, push notifications or over-the-air updates.
2. API address: entered on the sign-in screen, kept with the token. https:// only; http:// is accepted only in a development build and only for 127.0.0.1, localhost or 10.0.2.2. No address or token in source, app.json or EXPO_PUBLIC_ variables.
3. The token is stored only in expo-secure-store (device-only, when unlocked); never in logs, errors, URLs or plain storage. Sign-out deletes it. It is checked once with GET /v1/lite/summary. GET requests only, no cache, redirects never followed with the token (if the platform cannot refuse a redirect, say so in the report).
4. Same states as the website, each with its own text: 401, 403 (no data shown), 503 with detail, network, unusable answer, zero published, stale banner. On 401 offer sign-in again. The tier is never guessed.
5. API order and numbers as sent: no sort, filter, rank, threshold or calculation. The disclaimer is shown in full on EVERY card and row and on the summary; an object without one turns the screen into an error. Table lookups by outside keys use own keys only.
6. No stop, target, price, quantity, order or broker field or control. No analytics, ads, web view or external asset. No Android permission beyond INTERNET; no backup of app data (allowBackup false). The sign-in screen states that LYNX is informational, not investment advice, and never places trades. Screen-reader labels; readable at large text sizes.
7. mobile/.gitignore for node_modules, .expo, dist, android, ios and .env*, added with `git add -f`. Everything else staged by explicit path.

## Tests to write first
Node's built-in runner on plain .ts modules (client, address rules, views, session with a fake store): every state, disclaimer, API order, address rules per build type, token never in errors or console, sign-out deletes. A static scan like the website's. 
## Mutation proofs
(a) disclaimer dropped; (b) 403 shows data; (c) http:// accepted in a release build; (d) sort added; (e) sign-out keeps the token.
## Passing check
Type check, node tests and `npx expo export --platform android` (bundle only, no Android SDK) pass; tests/invariants green.
## Evidence for the report
Dependency list, package count, npm audit, bundle size, a description of each screen per tier, and plainly what was NOT checked (no device or emulator run).
## Out of scope
Store listings, builds, signing, passkeys and biometrics, payments, notifications, charts, making the API reachable from a phone, the exporter (APP-1b).

## Round 1 (LEAD, 2026-12-08, on 75cb18b)
1. Remove `contextMenuHidden` from the token field so a token can be pasted; add a static-scan assertion for it. Nothing else changes. No new Metro bundle is needed. See reports/APP-3-sec.md.
