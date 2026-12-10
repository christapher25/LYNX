APPROVED

Task: APP-3b
Role: TESTER
Branch: app/mobile-2 (tested at 9549293, Round 1)
Head SHA: 9549293
Tester branch SHA: 420ccb9 (tester/APP-3b: 7ee6c4f on b8cc57f, a merge of 9549293 (4eb3ca2, no rebase), then 420ccb9; mobile/test/tester-app3b.test.ts only, staged by explicit path)
Result: APPROVED
Date: 2026-12-08

## Round 1: the b8cc57f findings
1. Drop before uncover: FIXED.
   - lib/background.ts now drops before cover(false).
   - My test "exactly 5 minutes drops it" (expected order: drop, uncover, reload) passes. It failed at b8cc57f.
   - Mutant x5, which puts the b8cc57f order back, is killed.
2. Cover stuck at launch: FIXED.
   - App.tsx applies AppState.currentState again after attaching the listener.
   - DEVICE_CHECK.md has the first-launch step.
   - Pinned by a new static order test; mutant x4, which removes the re-apply, is killed.
3. LOW, a second request while busy: settled by LEAD's decision.
   - Pressing the current tab while it loads sends nothing.
   - Another tab still supersedes; the old answer is discarded, not aborted.
   - My test is updated to this decision. Mutants x1 (the current tab sends again), x2 (every tab refused while busy) and x3 (the current tab refused even when idle) are killed.

## Findings
None blocking.
1. Info. If AppState.currentState is still "unknown" when the listener is attached, nothing is re-applied, and the app relies on the first change event. That is React Native's own contract; the DEVICE_CHECK first-launch step covers it on a device.

## Commands and results at 9549293 with the merged tester file
- `npm test` (node --test): `tests 201, pass 201, fail 0`.
- `npx tsc --noEmit`: clean.
- Invariants, pre-commit hook on 420ccb9: `841 passed`.
- No Expo bundle (LEAD).

## Tests (mobile/test/tester-app3b.test.ts, 17) and the mutants they kill
The mutants ran on a scratch copy (`git archive 9549293 mobile tests/api/fixtures` plus my file). Each was killed by a named test, not by a load failure. After restoring the copy: `pass 17, fail 0`.

| mutant | change | killed by |
|---|---|---|
| w1 | rejection not caught | a rejected request becomes the network state; a late rejection after sign-out |
| w2 | sign-out does not discard | a late rejection after sign-out |
| w3 | show() sends after sign-out | after sign-out everything is inert |
| x1 | current tab while busy sends again | pressing the current tab while it loads sends nothing |
| x2 | any tab refused while busy | another tab while busy, then back: only the newest answer is shown |
| x3 | current tab refused even when idle | after a drop the current tab loads again (and 7 others) |
| x4 | launch re-apply removed | launch: the current AppState is applied after addEventListener |
| x5 | uncover before drop | exactly 5 minutes drops (order drop, uncover, reload) |
| w4 | second away state restarts the clock | inactive then background: one timer |
| w5 | drop only after MORE than 5 min | exactly 5 minutes drops |
| w6 | drop not deduplicated | timer fired and late return: one drop, one reload |
| w7 | refresh asks for summary | refresh of the current tab; guard and loader reload the current tab |
| w8 | dispose after the token delete | sign-out disposes before the token is deleted |
| w9 | guard ignores dispose | dispose while away |
| w10 | drop keeps the running request | guard and loader: the running request is discarded |

15 of 15 killed.

## LEAD's attack points (all hold at 9549293)
- Late answers and late rejections are discarded after sign-out, a tab change, a newer request (in any arrival order) and a background drop. Nothing is sent after sign-out.
- Old numbers never look current: they are cleared when a request starts, a failure replaces them, the loader never stays busy, and on return after 5 minutes they are dropped before the cover lifts.
- Two requests at once: Refresh and the current tab are refused while busy. Another tab supersedes, as LEAD decided.
- The 5-minute drop:
  - the boundary is exact;
  - one timer and one clock from inactive through background;
  - one drop and one reload;
  - a return reloads the current tab;
  - dispose is respected.
- APP-3 rules:
  - GET only, the secure store and the session are unchanged;
  - the disclaimer is on the summary, every signal card and every watchlist row;
  - the API order is unchanged;
  - the static scan passes.

## Flakiness
`node --test test/tester-app3b.test.ts` 3 times: `pass 17, fail 0` each time.

## For LEAD
Merge tester/APP-3b (420ccb9) together with the task.
