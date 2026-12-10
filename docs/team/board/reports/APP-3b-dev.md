Task: APP-3b
Role: DEV-A
Branch: app/mobile-2
Head SHA: b8cc57f
Result: READY
Date: 2026-12-08

Two commits on main 87f8530: 6883f40 (tests first) and b8cc57f (code, plus two test fixes). Only mobile/** changed. No dependency was
added or changed; package.json gains only the `export:ios` script, and .gitignore gains dist-ios/. All APP-3 rules (items 1-7) are kept.

## What was built
1. Refresh: mobile/lib/refresh.ts `PageLoader` (plain TypeScript, no React).
   - One request at a time: a refresh while one is running is refused and sends nothing. The Refresh button is disabled while busy.
   - Every data screen has pull to refresh (RefreshControl) and a labelled Refresh button.
   - Every request first clears the old numbers. Every answer, a failure included, replaces them. A failed refresh therefore shows its
     own state (network, 503, 401, 403, unusable answer) and the old numbers are gone.
   - No polling: there is no interval timer anywhere (static scan). The only timer is the 5-minute background one.
2. Background: mobile/lib/background.ts `BackgroundGuard`, used in App.tsx through AppState.
   - Any state other than active draws an opaque cover over the whole app, sign-in screen included. The cover shows only the word LYNX
     and has a screen-reader label.
   - Time away is counted from leaving active, through inactive and background.
   - At 5 minutes a timer drops the data in memory. If the platform never ran the timer, the drop still happens on return, before any
     reload. Return after a drop loads the current tab again. Return within 5 minutes keeps the data and clears the timer.
   - What the platform does not guarantee (written in DEVICE_CHECK.md section 6 and in App.tsx):
     - iOS takes its snapshot on becoming inactive, and React Native draws the cover asynchronously, so a very fast switch may catch a
       frame before the cover.
     - Android cannot block the recents thumbnail or screenshots without FLAG_SECURE (a native module, out of scope).
     - JavaScript timers may not run in the background, so the drop may happen only on return.
3. Late answers are discarded: after sign-out (dispose, called before the token is deleted, and again on unmount), after a tab change
   (a new request supersedes the old one), after a background drop, and when a newer request exists. A fetcher that throws becomes the
   network state.
4. Accessibility:
   - Each screen has a heading (the tab name).
   - Tabs expose `selected`; the content area exposes `busy` and says "<tab> is loading".
   - Errors are announced: the message card and the sign-in error use accessibilityLiveRegion "assertive" plus
     AccessibilityInfo.announceForAccessibility, so iOS announces them too. The stale banner and the notice are "polite".
   - Buttons, tabs and inputs are at least 48 dp (minHeight 48, minWidth 48).
   - Text is never cut off: the static scan refuses numberOfLines, ellipsizeMode, allowFontScaling={false}, maxFontSizeMultiplier,
     adjustsFontSizeToFit, and any fixed height or width in the styles.
5. iOS bundle: `npm run export:ios` (through run-expo.mjs, so telemetry is off), output in dist-ios/.
6. mobile/DEVICE_CHECK.md covers install, sign in, paste, each tier (Lite, Pro, Max), each error state, refresh, background, large text
   (200%), screen reader and sign-out. It uses invented values only (lynx.example.org, *-EXAMPLE-0000).

## Passing check
- `npx tsc --noEmit`: clean.
- `npm test` (node --test): 181 passed, 0 failed. That is 22 new logic tests (refresh 13, background 9) and 8 new static-scan tests;
  the APP-3 and tester-app3 tests are unchanged and pass.
- Android bundle (`npm run export:android`, LEAD approved, 7.8 GB free): 11 s, Hermes bundle 1,537,626 bytes, dist/ 1.5 MB.
- iOS bundle (`npm run export:ios`, run after the Android one): 9 s, Hermes bundle 1,532,688 bytes, dist-ios/ 1.5 MB.
- tests/invariants (pre-commit hook, both commits): 841 passed.

## Mutation proofs (on the committed tree; restored with git checkout; tree clean afterwards)
- Late answer shown after sign-out (dispose no longer discards it): "a late answer after sign-out is discarded" FAILS.
- Old data kept after a failed refresh (a failure shows the last good model): all 5 "a failed refresh (...) never keeps the old numbers"
  tests FAIL. My first try at this mutant used an undeclared field and failed the whole file to load, which does not count; it was
  redone as valid code and gave this result.
- Background drop removed (drop() does nothing): 3 background tests FAIL (the timer drop, the drop on return without the timer, and
  time counted across inactive and background).

## Test fixes in b8cc57f (made after the tests were committed; neither weakens a test)
- static-scan "touch targets": the RegExp came from a template string, where `\b` is a backspace character, so it never matched.
  It now uses String.raw.
- refresh.test: TypeScript narrowed `loader.state.model` to null through the getter after an earlier assert, so the line did not
  type-check. A cast to ScreenState fixes that; the runtime check is the same.

## Design notes
- A tab change while a request is running starts the new request at once and the old answer is discarded; it does not wait. "One at a
  time" is enforced for refresh. React Native's fetch has no abort here, so the superseded request still completes on the network, but
  its answer is never shown.
- During a refresh the old numbers are hidden (spinner), not shown greyed out, so they can never look current.

## Not checked
- No device or emulator run. Real screen-reader behaviour, 200% text, the app-switcher snapshot and background timer behaviour are left
  to DEVICE_CHECK.md.
- npm audit was not re-run: the dependencies are unchanged since APP-3.

## Round 1 (2026-12-08): head 9549293
Four commits on b8cc57f, each fix after its failing test:
- afe0b23 (tests) and 8d08929 (fix):
  - Item 2: on return after 5 minutes, drop() now runs before cover(false); the log is drop, uncover, reload. My own b8cc57f test
    "timer never ran" had encoded the wrong order and was corrected. A new test checks the order with and without the timer running.
  - Item 1: App.tsx applies AppState.currentState again right after the listener is attached (skipped when the state is "unknown"),
    so a change to "active" before attaching cannot leave the cover on. Static scan: the call comes after addEventListener.
- a1c6fc5 (tests) and 9549293 (fix):
  - Item 3 (LEAD's decision on TESTER's LOW): show() on the current tab while it is loading does nothing. Another tab may still be
    opened while busy: the old answer is discarded, not aborted (said in the lib/refresh.ts comment). The tabs are not disabled.
  - My test "an older answer arriving after a newer one" now gets its newer request from a tab switch.
  - DEVICE_CHECK.md: "First launch: content is visible without switching apps." (checked by the static scan) and a step for tabs
    while loading.
Results: tsc clean; npm test 184 passed, 0 failed; invariants pass (pre-commit). No new bundle.
TESTER's mobile/test/tester-app3b.test.ts (7ee6c4f), run against 9549293 and not committed: 13 passed, 1 failed. The failure is
"re-opening the same tab while busy supersedes...", which item 3 deliberately changes. Not edited; left to TESTER.
