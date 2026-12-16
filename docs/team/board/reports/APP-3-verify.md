APPROVED

Task: APP-3
Role: TESTER (verifier checks, lean mode)
Branch: app/mobile (checked detached at 4203340)
Head SHA: 4203340
Result: APPROVED
Date: 2026-12-08

## Findings
1. MINOR (platform limit, stated as the brief asks). React Native cannot refuse a redirect: fetch follows it even with `redirect: "error"`. The client never shows or stores a redirected answer, but on some platforms the token may still be sent to the redirect target. This is brief item 3's "if the platform cannot refuse a redirect, say so", and the dev report says so.
2. MINOR (not checked). There was no device or emulator run, so the screens, the secure store's device behaviour, screen-reader output, large text and the merged Android manifest were not seen working. The dev report says this plainly, as the brief asks.

## Checks that passed
a. Every behaviour maps to the brief:
   - Item 1. Expo managed + strict TS. Runtime expo 58.1.1, expo-secure-store 58.0.3, react 19.3.0, react-native 0.88.1 (the SDK's bundled versions); dev typescript, @types/react, @types/node; exact pins; lockfile committed; --ignore-scripts. npm audit is reported with its path, and no force fix was run. EXPO_NO_TELEMETRY=1 is set in scripts/run-expo.mjs. No EAS, owner, projectId or updates (updates.enabled false).
   - Item 2. The address is typed at sign-in: https:// always; http:// only when __DEV__ is set, and only for 127.0.0.1, localhost or 10.0.2.2. No address or token in source, app.json or EXPO_PUBLIC_ (static scan).
   - Item 3. The token is stored only in expo-secure-store with WHEN_UNLOCKED_THIS_DEVICE_ONLY; never in logs or texts (tests). Sign-out deletes it. One check with GET /v1/lite/summary. GET only, no-store. The redirect handling is item 1 above.
   - Item 4. The same states as the website, each with its own text. Only 401 offers sign-in again. The tier is never guessed: all three tabs call their endpoints.
   - Item 5. API order and numbers are kept as sent. The disclaimer is shown on every card, every row and the summary, and an object without one turns the screen into an error. Lookups by outside keys use own().
   - Item 6. No trading field or control, no analytics, ads, web view or external asset. Android permissions are INTERNET only, plus blockedPermissions. allowBackup false, and the secure-store plugin has backup off. The sign-in text says informational, not investment advice, never places trades. accessibilityLabel on the controls; no fixed text heights.
   - Item 7. mobile/.gitignore covers node_modules, .expo, dist, android, ios and .env*.
   - Round 1 (security): the token field allows paste again (contextMenuHidden removed); the other no-autofill and no-autocorrect settings are unchanged and pinned by a static-scan test.
b. Nothing missing:
   - Every tests-first item is covered: client, address rules per build type, views, session with a fake store, every state, the disclaimer, API order, the token absent from errors and the console, sign-out deletes, the static scan.
   - Mutations (a)-(e) shown by the dev; TESTER killed 9 more.
   - The passing check: tsc and node tests (re-run by TESTER); `npx expo export --platform android` (DEV-A 07:54, accepted by LEAD); invariants 841.
c. No pre-registered value involved. The app shows the API's disclaimer verbatim.
d. Data rules: the app computes nothing; there is no sort or filter (static scan and test). Strings are not coerced to numbers (TESTER test). CLAUDE.md holds: signal only, no execution, no broker word or control.
e. Conventions:
   - Allowed paths: mobile/** only (`git diff --name-only main...4203340`).
   - Commits: no node_modules, .expo, dist or .env.
   - No dependency beyond the brief's list.
   - No secrets.
   - Staged by explicit path.
   - LEAD's RAM rules were kept: no second Metro export, and the hook ran outside DEV-A's commit and before 08:15.
f. Tests read: they assert exact states, texts, stored values, store calls, request options and config contents, not only that nothing crashed.
g. Hand check: the screen-per-tier description in APP-3-dev.md matches the API's tier matrix (APP-1) and the website's (APP-2).

| tab | Lite | Pro | Max |
|---|---|---|---|
| Summary | data | data | data |
| Signals | 403 "Not in your plan" | data | data |
| Watchlist | 403 | 403 | data |

- At 4203340: tsc 0; node tests 133/133 (152 with TESTER's file); invariants 841 passed; Security CLEAR (APP-3-sec.md).
