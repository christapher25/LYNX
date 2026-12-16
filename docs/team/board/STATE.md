# STATE (LEAD keeps this current)
2026-12-15 evening, LEAD. Documents done and committed: 08e01dd, d7094de, b3f5970, c752031 (all approvals in OWNER AF). URGENT for the owner: AE (NSE moved to www.nseindia.in). Go-live risk flag 1 needs a decision by Mon 21 Dec. Owner labels the 500 by Fri 12-18; LEAD then commits the fixed-seed 300/100/100 split before any model sees a label. DEV-A: R26d, then L1-K3 (after AF approval), then R23-2b and R23-2c. DEV-B: R27-P1. TESTER: R26d review first, then T1-T3.
2026-12-15 13:45, LEAD. OWNER RESUME. Team: LEAD, DEV-A, DEV-B, TESTER. main 8663f5e (34 ahead of origin, not pushed; the owner pushes). No job running.
Raw data to 2026-12-11; processed to 2026-12-10. The weekly refresh 20261213_220001 failed at corporate actions after 4 h (DNS/SSL failures from 23:06). Its job state is a stale "running" (wrapper lost; the real outcome was exit 124).

Next three steps:
1. DEV-A: R26d (CA circuit breaker, no cross-host redirects, a session per worker, an exit file that settles lost job states). TESTER: tests and security review. LEAD merges, then settles data_refresh.json.
2. DONE 2026-12-15 23:42: refresh run 20261215_224000 succeeded, history guard passed, data to 2026-12-15. Item Z DONE 2026-12-16 (daily 20:30 + retry 22:30 registered). PENDING: verify first scheduled run (2026-12-16 20:30) and report it in the 2026-12-17 morning report.
3. DEV-B on R27-P1 in parallel. DEV-A then R23-2b (WIP 32fb10a), then R23-2c. R26c goes to the first free developer.

Blocked: nothing. OWNER AD answered: only nseindia.com, no rotation. DEADLINE: R26d merged by Sun 2026-12-20 18:00, else LEAD tells the owner to disable that Sunday run.

## Previous state (2026-12-07)
2026-12-07 22:30, LEAD. TEAM RESTARTED (lean mode). No job running. R20-12, R21-3 to R21-6, APP-1 and APP-2 merged (main 5f5aca9, invariants 841); DEV-A on APP-3. data_refresh waits only for the owner's answer on data_refresh --start (OWNER.md item A).


## Product track (owner 2026-12-16)
Order: P-EXPORT -> R23-2b -> R23-2c -> web charts -> mobile device test -> deployment; idle developer takes them from the PRISM smoke run on; start by 2027-01-05 at the latest. Handover file: LYNX-team/PRODUCT_TRACK_HANDOVER.md. Brief written: tasks/P-EXPORT.md (real signing key = owner step, commands in READY).
