Task: APP-3
Role: DEV-A
Branch: app/mobile
Head SHA: 4203340
Result: READY
Date: 2026-12-08

## Status
DEV-A tab restarted. All code is committed in 75cb18b on app/mobile, a single commit on main 5f5aca9 (main has not moved, so no
rebase was needed). All checks pass. The Android bundle ran at 07:54 with LEAD's go.

## Commands run (in LYNX_V1-devA/mobile, Node 25.4.0 / npm 11.7.0)
- `npm install --ignore-scripts`, then `npm ci --ignore-scripts`: 474 packages added (475 in `npm ls --all`, the root included).
  EBADENGINE warnings only (metro wants node ^22.13 || ^24.3 || >=26; Node 25.4 is outside that range but works).
- `npx tsc --noEmit -p tsconfig.json`: clean.
- `npm test` (node --test on plain .ts): 132 tests, 132 passed, 0 failed.
- tests/invariants: ran through the pre-commit hook on 75cb18b: 841 passed.
- `node scripts/run-expo.mjs export --platform android --output-dir dist` (= `npx expo export --platform android`, EXPO_NO_TELEMETRY=1,
  CI=1, no Expo login or account) under a watchdog that would stop it below 1.5 GB free: passed. "Android Bundled 7117ms index.ts
  (602 modules)", one Hermes bundle _expo/static/js/android/index-<hash>.hbc of 1,531,562 bytes (1.5 MB) plus metadata.json (150 B).
  Lowest free RAM during the run: 2.39 GB. No node or Metro process was left running. dist/ is git-ignored, no .expo/ was created,
  and git status is clean.
- The bundler did not ask for a top-level Babel or Metro preset, so no NOTE was needed.

## Dependencies (exact pins; lockfile committed)
- Runtime: expo 58.1.1, expo-secure-store 58.0.3, react 19.3.0, react-native 0.88.1. The react and react-native versions are the ones
  in expo 58.1.1's bundledNativeModules.json; expo-secure-store is the newest stable 58.0.x.
- Dev: typescript 7.0.2, @types/react 19.3.3, @types/node 26.6.11.
- No Babel or Metro preset at top level: expo 58.1.1 brings babel-preset-expo and @expo/metro-config itself, and the export did not
  ask for them.

## npm audit: 3 moderate, no fix without a major downgrade (no audit fix --force)
- minimatch 7.0.0-11.0.7 (GHSA-g3hv-75wg-m249 ReDoS via globparts; GHSA-c859-jr93-m5j4 escape()), at node_modules/minimatch
  -> node_modules/@expo/fingerprint -> node_modules/expo. The only "fix" offered is expo 52.0.49 (a semver-major downgrade).
  @expo/fingerprint is build tooling (project hashing for builds and updates). It is not in the app bundle and never sees API data.

## What was built (mobile/** only)
- lib/address.ts: https:// always; http:// only when __DEV__ is true and the host is 127.0.0.1, localhost or 10.0.2.2. Refused:
  user name or password, query, fragment, other schemes, more than 512 characters. Nothing is "fixed up".
- lib/client.ts (ported from web/lib/api.ts): GET, Bearer header, `cache: "no-store"` plus a Cache-Control: no-store header,
  `redirect: "error"`. One state per answer: ok / unauthorized / forbidden / unavailable(detail) / network / bad_response.
- lib/views.ts (ported from web/lib/views.ts): the same validation, own-key lookups and API sequence. Messages are reworded for the
  app. A message model carries `signInAgain` (true only for 401).
- lib/session.ts: checks the address and the token, calls GET /v1/lite/summary once ("no valid snapshot" 503 = accepted, as on the
  web), then stores {address, token} as JSON under one key. loadSession deletes an unusable stored value, or one no longer allowed in
  this build (e.g. http in a release build). signOut deletes the value and reports whether the delete worked. Nothing logs, and no
  result text carries the token.
- lib/secureStore.ts: the only importer of expo-secure-store; all three calls pass keychainAccessible WHEN_UNLOCKED_THIS_DEVICE_ONLY.
- App.tsx: a switch between loading, sign-in and signed in (no navigation package). components/: SignInScreen, DataScreen (three
  tabs, Refresh, Sign out), Parts (cards, rows, meta, stale banner, disclaimer), styles (light/dark, no fixed text heights, 44 pt
  touch targets).
- app.json: android.permissions ["android.permission.INTERNET"] plus blockedPermissions for common defaults; allowBackup false;
  the expo-secure-store plugin with configureAndroidBackup false and faceIDPermission false; updates.enabled false; no owner, no
  projectId, empty extra.
- package.json scripts run expo through scripts/run-expo.mjs with EXPO_NO_TELEMETRY=1 (start --localhost, export:android).
- mobile/.gitignore: node_modules/, .expo/, dist/, android/, ios/, .env* (added with git add -f; everything else staged by path).

## Screens per tier (from the code and the unit tests; not seen on a device)
- Sign-in (everyone): the research text; "LYNX is informational only and is not investment advice. LYNX never places trades and
  does not connect to any brokerage."; the address field (placeholder "https://"); the token field (secure entry, no autofill, no
  context menu, cleared after every attempt); a Sign in button. A refusal shows its own text.
- Lite token: Summary shows the decision date, the generation time, the stale banner when sent, each horizon's published count as
  sent (or "No published signals for this decision date."), and the disclaimer. Signals and Watchlist show "Not in your plan" (403).
- Pro token: as Lite, plus Signals: the gate meta and one card per signal in API sequence (symbol, horizon, rank, percentile, entry
  rule, exit rule, disclaimer). Watchlist shows 403.
- Max token: all three; watchlist rows show Published yes/no, entry and exit rules only when sent, and the disclaimer.
- On every tab: 401 -> "Sign in again" with a button that deletes the token and opens sign-in; 503 -> its detail; network; unusable
  answer; a missing disclaimer anywhere turns the whole screen into the error.

## Tests added (mobile/test)
address (32), client (17), views (port of the web tests plus the signInAgain test), session (sign-in, every refusal, malformed tokens,
build-type rules, storage failure, sign-out, unusable stored values, no console output), static-scan (no sort/filter, no
EXPO_PUBLIC_, no external URL, no trading words, no console/alert, no plain storage, no WebView/Linking/images/require, no
analytics/notifications/updates, fetch only in client.ts and GET only, secure store options, disclaimer rendered in all three
places, the sign-in wording, __DEV__ as the build type, app.json, package.json, .gitignore). All failed before the code existed
(module not found).

## Mutation proofs (each applied, run, restored with git checkout; git status clean afterwards)
- (a1) views: disclaimer made optional -> "one signal without a disclaimer (absent/empty/blank/not a string) -> the whole page is an error" (4 fail).
- (a2) Parts.tsx: Disclaimer removed from the signal card -> "the signal card, the watchlist row and the summary render the disclaimer".
- (b) client: 403 returns the body as ok -> "403 carries no body to the screen", "status 403 -> forbidden".
- (c) address: the release-build http refusal removed -> "http://127.0.0.1 / http://10.0.2.2 is refused in a release build",
  "http to a local host is refused in a release build, without a call", and the stored http session test (5 fail).
- (d) views: signals sorted by rank -> "signals keep the API order exactly (no sort)", "no client-side ordering or filtering".
- (e) session: signOut stops deleting -> "sign-out deletes the stored session" and the unusable stored session tests (8 fail).

## Differences from the brief, and what was NOT checked
- Redirects: React Native's fetch does not honour `redirect: "error"` (it follows redirects). Whether the Authorization header is sent
  to the redirect target depends on the platform (OkHttp drops it on a cross-host redirect; iOS was not checked). The client refuses
  to show any answer with `redirected` set or a final URL other than the one requested, so a redirected answer is never shown.
  The token itself may still reach a redirect target on some platforms. This is the brief's "if the platform cannot refuse a
  redirect, say so".
- No device, emulator, Android SDK or native build was run, so the screens, the secure store, screen-reader output, large text,
  permissions in the merged manifest and allowBackup were not seen working. They are checked by unit tests, the static scan and
  config review only.
- Bundle size: 1.5 MB Hermes bytecode (Android only; iOS was not exported).

## Long jobs for LEAD
None.

## Round 1 (LEAD and SECURITY, on 75cb18b) -> head 4203340
- Required fix 1 (reports/APP-3-sec.md): removed contextMenuHidden from the token field so a token can be pasted. secureTextEntry,
  autoCorrect false, autoComplete off, importantForAutofill no, autoCapitalize none and textContentType none are unchanged.
- New static-scan test "the token field can be pasted into: secure entry, no autofill or autocorrect, context menu not hidden".
  It fails on 75cb18b's SignInScreen.tsx and passes now.
- Commands: tsc clean; npm test 133/133 passed; pre-commit tests/invariants 841 passed (07:56, within LEAD's window).
- No new Metro bundle, as LEAD said. Nothing else changed: 2 files, +10/-1.
