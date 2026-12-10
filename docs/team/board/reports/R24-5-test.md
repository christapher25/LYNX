APPROVED at 3940227 (R24-5); no CHANGES. Two INFOs, pinned.

# R24-5 test and verify report (TESTER, 2026-12-10)
Head **3940227** on row24/rehearsal-clock. Tester branch **tester/R24-5** (that head plus tests/test_R24-5_tester.py), nothing pushed. Fakes only; no data/ access.

## What I checked
1. **Clock on a session, holiday, weekend, before the first session.** All as the brief says: on a session gives that session; holiday (Monday 09-14, Friday 10-02) and weekend give the session before; before the first session gives 1900-01-01, which decide refuses as "stale input". Late in the day (23:59) and just after midnight on a Saturday (00:01) use the calendar date. An empty calendar gives the sentinel without a crash. The result is a normalized, tz-naive Timestamp.
2. **No clock, no view.** Spy on every step: the view goes to go-live and decide only; fit-models, calibrate, mature-calibration, mature, recheck, interim and verify-chain get the raw provider. Every decide step sees exactly its own T (all four weeks, including the holiday-crossing one).
3. **Files-only calendar (my addition).** The view calls `sessions()` with no `upto`, so it uses the days of the price files, not the holiday-list extension. With files ending 09-02 and a clock on 09-04, the view says 09-02, so decide still refuses a missing file as stale. Had it used `sessions(upto=...)` it would have called a holiday-list day a price date and masked the stale check.
4. **Guard text unchanged.** `vanta/forward_log.py` and `scripts/run_forward_log.py` are untouched in the diff (`git diff main...3940227 --stat`). The guard line, the "prices after T" message and its order before "stale input" are pinned; `last_price_date` appears only twice in forward_log.py (the guard and a docstring), so nothing new compares with the disk end.
5. **DEV-A's survey.** I grepped the repo: `last_price_date` and `_market_last_date` are used only in decide's guard and in `M4Provider`. mature and recheck compare the log clock with each week's due date, not with the disk. `inputs_fresh` only checks the adjusted folder has files. I agree nothing else needs the view.
6. The view overrides only `last_price_date`; the other methods delegate. It holds no state and does not alter the provider.

## INFO (pinned as KNOWN_GAP tests)
- The view takes `before[-1]` of the calendar, which assumes sorted sessions. `M4Provider`'s are sorted; an unsorted fake would give the last listed day.
- `ClockView.__getattr__` has no guard on `_provider`, so `copy.copy(view)` recurses forever. Nothing copies or pickles it (steps run in-process).
- A real limit, as DEV-A said: the e2e tests show decide passes the guard and stops at "no models for 2026", not that decide completes. The first real run will show the rest.

## Suites (3 passes)
tests/test_R24-5_tester.py (10) + test_R24-5_rehearsal_clock.py (14) + test_R24-2_rehearsal.py: 38 passed, 1 skipped, each pass.

## Mutants (scratch copy of 3940227 + my file)
- View uses `sessions(upto=clock+14d)`: killed (my files-only test).
- View returns the real disk end: killed (5 of mine fail).
- `<` instead of `<=`: killed (3 fail).
- View handed to steps without a clock: killed by DEV-A's spy test (not by mine; the scratch copy has no commit, so DEV-A's two e2e tests also fail there, which is noise).

## Verdict
APPROVED at 3940227.
