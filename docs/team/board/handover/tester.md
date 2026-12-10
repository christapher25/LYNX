# TESTER handover (2026-12-10)

Loop stopped (no cron job is scheduled in this session). Worktree `C:\Users\chris\PycharmProjects\LYNX_V1-test` is on branch `tester/R23-2a3` at **b05c73c**. Tracked tree clean (only untracked caches, the `data` junctions and `.env`; never `git add -A`). Nothing uncommitted. Nothing pushed. All my work is on `tester/*` branches.

## Done (this stretch, 2026-12-09 to 12-10): every head LEAD sent has a verdict in reports\
| Task | Verdict | Head | Tester branch (last commit) |
|---|---|---|---|
| R24-5 rehearsal clock | APPROVED | 3940227 | tester/R24-5 0cd15e9 |
| R23-1b user store | APPROVED | bb0b680 | tester/R23-1b e8fb347 |
| R26 daily refresh (6 rounds) | APPROVED | 47199e8 | tester/R26r6 0eece74 |
| R26b CA scan deadline | CHANGES 52e0f07 (real trickle not cut), then APPROVED 44cdadb; merged eeb7969 | 44cdadb | tester/R26b2 c8abe2f |
| R27-P0 PRISM pre-registration | APPROVED (after 3 wording fixes) | 347ae1a | no tests (document); report only |
| R23-2a unified scrubber | CHANGES 866c4be (order-dependent test), APPROVED round 3; merged 2b6e73b | 6e709e4 | tester/R23-2a3 b05c73c |
| R27-L0 labelling tool | CHANGES e387767 (output guard hole, warm-up), APPROVED round 2; merged 267b19c | 13e6d1f | tester/R27-L0r2 27fbf5b |

Reports: `reports\R24-5-test.md`, `R23-1b-test.md`, `R26-test.md`, `R26b-test.md`, `R27-P0-test.md`, `R23-2a-test.md`, `R27-L0-test.md`.

## In progress
Nothing.

## Open residuals (all LOW or INFO, pinned as KNOWN_GAP tests or strict xfails; none blocking)
- R27-L0: Ctrl+C during the 0.5 s retry pause of a locked save loses the item typed (`persist` should write the rescue file on KeyboardInterrupt too). Strict xfail in tests/test_R27-L0_tester.py.
- R23-2a scrubber: PGP private key block, AWS SigV4 signature, a PEM body over 8,000 characters; `sys.exit(<object>)`, direct stderr prints, `warnings.warn` and `__del__` errors are not scrubbed; a few over-redactions (`--token-file=`, `apikey_rotation_days=`, `sort -u a:b`). Recorded by LEAD in reports\R23-2a-sec.md.
- R23-2a key custody: the stamp reads the whole key-store file on every encrypt (3 ms at 10k users, 28 ms at 100k); a stat-first hybrid would keep it O(1).
- R26: `Sub Division` spellings with Unicode hyphens and buyback with a Unicode hyphen still do not match (pinned).
- R26b: a 404 is retried three times (harmless).
- R27-P0: needs the owner's approval before P1 (DEV-B is waiting).

## Exact next step (when restarted)
1. Read `board\BOARD.md` and the newest `reports\*-dev.md`. LEAD said next is **R23-2b (rate limits, DEV-A)**; brief in `tasks\R23-2.md` (part 2b). Wait for LEAD's message with the head SHA.
2. In `LYNX_V1-test`: `git switch --detach <SHA>` then `git checkout -b tester/R23-2b`. Check free RAM (ctypes GlobalMemoryStatusEx) is at least 3.5 GB before the invariants or a commit (the pre-commit hook runs the invariants, about 3 minutes: commit in the background and poll `git log`).
3. Run the task tests, add `tests/test_R23-2b_tester.py`, prove each test with a mutant in a scratch copy (`git archive <SHA> | tar -x`, copy my test file in, subtract the baseline failures, never use `-x`), run 3 passes, write `reports\R23-2b-test.md` (starts with APPROVED or CHANGES at the exact head), message LEAD.

## Standing rules I keep following
Stage by explicit path only. No `git add -A` / `git add .`. No real-data runs and no writes into `data/` unless LEAD asks for a read-only check. Push nothing. No `rm -rf` (denied; use a fresh scratch folder name). Do not run `tests/test_R23-1b_postgres.py` and keep `LYNX_PG_INTEGRATION` unset. Skip the real `ci_equivalent` unless LEAD asks. Temp-repo git calls clear `GIT_*`. Targeted tests only while a data job (data_refresh, data_refresh_daily, 20:30-23:00) runs. Databases: read passwords only through config/.env, never print them. Do not touch the owner's game "Car Parking 2".
Scratch runners that use `/c/...` paths inside a bash heredoc python fail on Windows: write the script with the Write tool and pass Windows-style paths.
