APPROVED (round 4; the go-live preconditions are listed in R24-1-test.md)

# R24-1 verify, round 4 (TESTER, lean mode, 2026-12-10)
Head **f5a682a** on row24/forward-log, against tasks/R24-1.md, docs/vanta/FORWARD_PREREG.md (the plan wins), and my findings of rounds 1 to 3.

## Allowed paths
vanta/forward_log.py, scripts/run_forward_log.py, config.py (the two round-1 paths plus the `nse_holidays_path` helper), docs/vanta/nse_holidays_2027.json (the template), tests/**. The one new data file is a committed template, not data. No M4 file, no old paper_log, no data/ path, no job list. `nse_holidays_path` sits between two constant blocks in config.py (cosmetic).

## Items
1. Reuse M4: met. 2. fit-models: met on the log side (real trainer unrun). 3. calibrate: met (outcome batches chained and anchored). 
4. **decide: met.** It refuses, writing nothing, unless T is a calendar session, the last session of its ISO week and on or after the recorded go-live; the next session comes from the calendar made of the files plus the committed holiday list, never a guess; a missing, malformed or unfilled list refuses (also after the deadline, with no MISSED block). With the real calendar and a filled list a decision is written on the Sunday before the Monday deadline. The round 3 HIGH is closed.
5. The log: met (pending area; a decision left in pending/ is settled before the next read; leftovers kept in abandoned/). 6. mature: met. 7. interim: met. 8. judge: met. 9. config.py paths, loguru, no new dependency: met.
- Round 1 CodeGuard, round 3 go-live (set once, never backdated, a session, at most 60 days ahead): met.

## Leakage and rule check
No outcome value reaches decide's inputs for T beyond the gate's own `matured_at <= T` filter. No verdict figure. Nothing written outside the log root; the holiday list is only read.

## Verdict
APPROVED at f5a682a. Before the first decision the owner must fill the 2027 list (and the 2026 list if go-live is recorded in 2026, and the 2028 list before December 2027) from NSE's official circular; until then decide and go-live refuse, which is the intended fail-closed state.
