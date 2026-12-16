# STATE (LEAD keeps this current)
2026-12-07 22:30, LEAD. TEAM RESTARTED (lean mode). No job running. R20-12, R21-3 to R21-6, APP-1 and APP-2 merged (main 5f5aca9, invariants 841); DEV-A on APP-3. data_refresh waits only for the owner's answer on data_refresh --start (OWNER.md item A).
Raw data to 2026-12-04 (the Sunday scheduled task kept running); adjusted, universe, features still 2026-11-09. Row 21 not applied.

Next three steps: 1. run data_refresh. 2. apply row 21, rebuild, guard. 3. M3 data-corrected re-run and count, STOP.

## Previous state (2026-11-16)
2026-11-16 18:05, LEAD. TEAM STOPPED on the owner's STOP FOR TODAY. No job running; loops stopped; nothing pushed; nothing applied to data. Full handover: docs\team\HANDOVER.md, top section.
Nothing merged today (main d894e5c + handover commit). Waiting for review: R20-12, R21-3, R21-4 (verify report missing), R21-5 (test, verify, sec missing). Briefs written, not started: R20-11, APP-1.
data_refresh failed three times at the corporate-actions refresh (transient NSE timeouts); it waits for R20-12. Raw data to 2026-11-13; adjusted, universe, features to 2026-11-09.

Next three steps on restart:
1. TESTER verify reports (or the owner hands the verifier's checks to LEAD); merge R20-12; run data_refresh.
2. Merge R21-3, R21-4; build and commit the approved file; apply row 21; re-adjust; rebuild; guard; comparisons.
3. Merge R21-5; M3 data-corrected re-run and affected-trade count; STOP for the owner.
