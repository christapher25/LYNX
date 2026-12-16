# TESTER handover, 2026-12-16 (owner pause)

Worktree: C:\Users\chris\PycharmProjects\LYNX_V1-test (detached checkouts and tester/* branches only). Nothing pushed, nothing merged. Scheduled loop (CronCreate ed9a47a1) CANCELLED. untracked catboost_info/ is not ours.

## Reviews done (row, head SHA reviewed, verdict, tester branch)
- R27-P2 round 4: fde6809, APPROVED, tester/R27-P2-r3 (supersedes r2, r1 and tester/R27-P2). Merge that one.
- L1 round 2: 13ff0d9, APPROVED, tester/L1-r2 b33b74b (merged by LEAD).
- L2: 6e5bfbe APPROVED, tester/L2-r1. L3: 547cbf5 APPROVED, tester/L3-r1. (L2/L3 merge re-check after DEV-A reports READY with main merged: not started.)
- K1 round 1: 72330e3, APPROVED, tester/K1-r1 bf1918b (open question for LEAD: O-2, a stated valid_from before verified_on).
- K2-edge-type: 65c7b30, APPROVED, tester/K2-edge-type b9b7437.
- K2b: 7827afc, APPROVED, tester/K2b c782465.
- R23-2b: 0dd3447, -test APPROVED and -sec CLEAR, tester/R23-2b 97a8230 (merged).
- R23-2c: 20310cc, -test APPROVED and -sec CLEAR, tester/R23-2c 1b39c06 (merged). Confirmed only the two KNOWN_GAP tests in tests/test_R23-1b_tester.py changed.
- N1 round 1: 06c4904, CHANGES REQUIRED (1 MEDIUM + 2 LOW superseding gaps, pinned strict xfail), tester/N1-r1 4e28193. Round 0 (f1ffb90) was CHANGES REQUIRED, tester/N1 609ae33 (superseded by r1).
- Older: R27-P1 APPROVED, R26d APPROVED/CLEAR, R24-6 APPROVED.

## In progress (parked)
- P-EXPORT at 1ceaad2 (app/snapshot-v2, main 77fe21b merged). Branch tester/P-EXPORT, tests/test_P-EXPORT_tester.py (30 tests: 28 pass, 2 strict xfail), run three times green. Committed on tester/P-EXPORT after the pause message (hook passed); an earlier attempt was killed by low memory.
  Done: your checks 1-5 verified by tests (default TEST-key refusal, fixture not autouse and not imported by api/, writer opens nothing under the log folder for writing, verify before validate with one 503, atomic write and old file kept).
  Not done: mutants (verify-first removed, TEST check removed, in-place write, writer opens log for write), the -test.md and -sec.md reports, the combined test count.
  Findings so far (both LOW, pinned xfail): F1 the published TEST public key is never rejected if copied into the production trusted file under another id (seed is public); F2 `published` column of strings is cast to True. INFO: a stale but validly signed snapshot can be replayed within 10 days; the writer does not verify the log's hash chain; the API re-reads and re-verifies the file per request.

## Queue in order
1. Finish P-EXPORT (mutants, then -test and -sec reports).
2. N1 round 2 (DEV-B fixes of F4-F6; remove my 3 xfail marks).
3. K3 at 67b17ac (not started).
4. L2/L3 merge re-checks when DEV-A reports READY with main merged.
5. R27-P3 (ecb0d4c) PLANNING only, not yet READY.

## Blockers / open questions
- Memory: the pre-commit hook (full invariants) needs a few GB; one commit was reaped at low RAM. Free RAM was 5.1 GB at stop. Do not run heavy jobs while crawls run.
- LEAD questions: K1 O-2 reading; N1 agreeing duplicate notices (collapse or conflict) and per-company supersession; R23 items: step-up for adding a passkey, absolute session lifetime, IPv6 /64 keying (R23-2b F1/F2 xfail still open), Settings refresh_ttl_s (R23-2c F1/F2).
- Real-data and GPU checks stay LEAD's: P2 smoke run and real fold, K1/K2b real entity and edge builds, N1 full crawl, Redis integration tests.
