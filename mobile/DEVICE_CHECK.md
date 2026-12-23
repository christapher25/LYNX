# LYNX mobile: device checklist

A short list for checking the app on a real phone later. Nothing here has been run on a device or emulator yet.
All values below are invented examples: use the real address and tokens you were given, never these.

Example address: `https://lynx.example.org` · example tokens: `lite-EXAMPLE-0000`, `pro-EXAMPLE-0000`, `max-EXAMPLE-0000`.

## 1. Install
- [ ] Install the development or release build on Android and on iOS.
- [ ] Android: Settings > Apps > LYNX > Permissions lists no permission (INTERNET is not shown there).
- [ ] The app opens on the sign-in screen, which says LYNX is informational only, not investment advice, and never places trades.
- [ ] First launch: content is visible without switching apps.

## 2. Sign in
- [ ] Release build: an address beginning with plain http (not https) is refused; `https://lynx.example.org`-style addresses are accepted.
- [ ] A wrong token shows "That access token was not accepted." and the token field is empty again.
- [ ] Paste: long-press the token field and paste a copied token. Paste must work; the token is shown as dots.
- [ ] Close and reopen the app: you are still signed in (the token is in the device's secure storage).

## 3. Each tier (one sign-in per token)
- [ ] Lite: Summary shows the counts; Signals and Watchlist show "Not in your plan" (403) with no data.
- [ ] Pro: Summary and Signals show data; Watchlist shows "Not in your plan".
- [ ] Max: all three tabs show data.
- [ ] Every signal card, watchlist row and the summary show the full disclaimer.
- [ ] The order of rows is the order the API sent; nothing is sorted or hidden.

## 4. Each error state
- [ ] 401 (token revoked on the server): the error is shown and "Sign in again" opens the sign-in screen.
- [ ] 403: "Not in your plan" and no numbers.
- [ ] 503 (no valid snapshot, or auth not configured): its own text, with the detail.
- [ ] Network (flight mode): the network message; no old numbers stay on screen.
- [ ] Unusable answer (a proxy returning HTML): the "could not read" message.
- [ ] Stale snapshot: the stale banner with the decision date.
- [ ] Zero published: the "none published" text.

## 5. Refresh
- [ ] Pull down on each tab: the spinner shows and the numbers are loaded again.
- [ ] The Refresh button does the same, and is greyed out while a request runs (one request at a time).
- [ ] Pressing the tab that is already loading does nothing; pressing another tab opens it, and the first tab's answer is not shown.
- [ ] Refresh in flight mode: the network message replaces the old numbers.
- [ ] Nothing reloads on its own while the app is open (no polling).

## 6. App in the background
- [ ] Open the app switcher: the LYNX card shows only the word LYNX, no signals and no token.
- [ ] Back within 5 minutes: the same numbers are still there.
- [ ] Away for more than 5 minutes: on return the numbers are loaded again.
- [ ] Not guaranteed by the platform, so check and note what you see:
  - iOS takes its snapshot when the app becomes inactive. The cover is drawn by React Native, so a very fast switch may still catch a
    frame before the cover is drawn.
  - Android: the app cannot block screenshots or the recents thumbnail without a native module (FLAG_SECURE), which is out of scope.
    The thumbnail may show the last frame drawn before the cover.
  - JavaScript timers may not run while the app is in the background, so the 5-minute drop may happen only on return. It always
    happens before new data is shown.

## 7. Large text and screen reader
- [ ] Large text: set the system font size to the largest (200%) and check that no text is cut off on any screen, and that the buttons
  and tabs stay at least 48 dp and can still be tapped.
- [ ] Screen reader (TalkBack / VoiceOver): screen titles are read as headings, the selected tab is announced as selected, "loading" is
  announced while busy, and every error is read out as soon as it appears.

## 8. Sign out
- [ ] Sign out returns to the sign-in screen; reopening the app does not sign you in again.
- [ ] Sign out while a tab is still loading: no data appears afterwards.

## APP-4: detail, Settings and the look (not yet seen on any device)
- [ ] Watchlist rows say "Published" or "Not published" in words; an unpublished row says why it has no entry or exit rule.
- [ ] Tap a card or row: Details opens with only that row's facts and the full disclaimer; there is no chart and no calculated number.
- [ ] Details closes with "Close details" and with the Android back button, and the list is where you left it.
- [ ] With a screen reader: focus moves to the heading when Details opens and back to the same row when it closes (the platform may not honour this).
- [ ] With a screen reader: each card is one sentence; loading, empty and error states are spoken; each screen has one heading.
- [ ] Put the app away for 5 minutes with Details open: on return Details is closed and the data is loaded again.
- [ ] A stale snapshot: the banner is first on every data screen and on Details.
- [ ] Send many requests: "Too many requests", with the wait in seconds when the server sends one.
- [ ] Settings with a static token: "Your plan is not reported for this kind of sign-in.", and you stay signed in.
- [ ] Settings with a passkey account (when the app can sign in that way): the Account tier.
- [ ] Settings shows the app version and the disclaimer the API last sent; before any data it says none was received.
- [ ] Light and dark, and text at 200%: every label readable, the greyed Refresh button too, nothing cut off, the tabs wrap.
