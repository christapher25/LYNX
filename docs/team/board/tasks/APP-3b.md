# APP-3b: mobile app, second slice (queue row 22c continued)

Status: START after R22-1 (2026-12-08); R22-1 review findings come first · Lane: DEV-A · Branch: `app/mobile-2` from current main

## Owner's order (2026-12-08)
"APP-3 (mobile) continues on DEV-A after the input fix."

All rules of tasks/APP-3.md stay in force (items 1-7: no new dependency, secure store only, GET only, API order and numbers as sent, disclaimer everywhere, no trading control).

## Exact behaviour
1. Refresh: pull to refresh plus a labelled button on every screen. One request at a time; no automatic polling. A failed refresh shows its state and never leaves old numbers looking current.
2. App in the background: cover the content while the app is inactive, so the app switcher shows no signals or token where React Native alone can do it. After 5 minutes in the background drop the data in memory and load again on return. Say plainly what the platform does not guarantee.
3. Answers that arrive late (after sign-out, a tab change or a newer request) are discarded.
4. Accessibility: headings, busy and selected states, errors announced, touch targets at least 48 dp, text never cut off at 200% size (layout rules checked by the static scan where possible).
5. iOS bundle: `npx expo export --platform ios` (bundle only), with size.
6. `mobile/DEVICE_CHECK.md`: a short checklist the owner can follow on a phone later (install, sign in, each tier, each error state, paste, large text, screen reader, sign-out). Invented example values only.

## Tests first
Refresh state machine, late answers, background timing with a fake clock, static-scan additions. Mutation proofs: late answer shown after sign-out; old data kept after a failed refresh; background drop removed.
## Passing check
Type check, node tests, Android and iOS bundles (ask LEAD before each bundle: RAM), tests/invariants green.
## Allowed paths
`mobile/**` only.
## Out of scope
Everything out of scope in APP-3.md, the API, the paper log, the exporter.

## Round 1 (LEAD, 2026-12-08, on b8cc57f)
1. App.tsx: the cover can stay on for good if the app becomes "active" before the listener is attached. Set the cover from AppState.currentState again right after attaching it.
2. lib/background.ts: on return after 5 minutes, drop() must run before cover(false).
A test that fails on b8cc57f for each (call order for 2; static scan is enough for 1). No new bundle. See reports/APP-3b-sec.md.
