APPROVED

Task: APP-3b
Role: TESTER (verifier checks, lean mode)
Branch: app/mobile-2 (checked at 9549293, Round 1)
Head SHA: 9549293
Result: APPROVED
Date: 2026-12-08

## Findings
None blocking. The three Round-1 items are fixed (see APP-3b-test.md). Info: a launch with the state "unknown" relies on React Native's first change event, which DEVICE_CHECK covers.

## Checks that passed
a. Item 1:
   - pull to refresh and a labelled button;
   - one request at a time: Refresh and the current tab are refused while busy, and another tab supersedes as LEAD decided, which is documented in refresh.ts and DEVICE_CHECK.md;
   - no polling;
   - a failed refresh shows its own state and never the old numbers.
b. Item 2:
   - the content is covered whenever the app is not active, including at launch (re-apply after the listener);
   - 5 minutes away drops the data before the cover lifts, then reloads;
   - the platform limits are stated plainly in DEVICE_CHECK.md and App.tsx.
c. Item 3: late answers are discarded (DEV-A's tests and TESTER's tests).
d. Item 4: headings, busy and selected states, announced errors, 48 dp targets, and the static scan of truncation props and fixed sizes.
e. Item 5: the iOS export script (DEV-A ran the bundle). Item 6: DEVICE_CHECK.md, with invented values only, now including first launch and the tab-while-loading step.
f. APP-3 rules 1–7:
   - no dependency change;
   - secure store only;
   - GET only;
   - API order and numbers as sent;
   - the disclaimer everywhere data is shown;
   - no trading control.
g. Allowed paths: mobile/** only in b8cc57f..9549293. No secrets.
h. Tests first: a1c6fc5 (tests) before 9549293 (code) for item 3. 8d08929 carries items 1 and 2 with their tests.

- At 9549293 with the TESTER file: npm test 201 of 201, tsc clean, invariants 841.
