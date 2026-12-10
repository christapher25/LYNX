# Handover: DEV-B (2026-12-10, stopped for the week on the owner's order)

Loop stopped (cron job 9fabeceb deleted). Worktree C:\Users\chris\PycharmProjects\LYNX_V1-devB has no uncommitted tracked or source files (only the linked data/ shows as untracked), on branch r27/labeling-guide at 13e6d1f. No WIP commit, no stash made by this session, nothing running.

## Done this session
| Task | State | Branch | Last commit |
|---|---|---|---|
| R27-L0 labeling guide, label/sample/agreement tools | merged into main 267b19c (TESTER APPROVED 13e6d1f); LEAD drew data/labeling/items.csv (500, 50 double) | r27/labeling-guide | 13e6d1f |
| R27-P0 PRISM pre-registration (document only) | sec CLEAR + TESTER APPROVED 347ae1a; NOT merged; waits for the owner (OWNER AB, decisions D1-D6) | r27/prism-prereg | 347ae1a |

Earlier DEV-B tasks (R20-*, R21-1) are merged; see BOARD.md.

## In progress
Nothing.

## Exact next step
- Update from LEAD (peer message, after the above): the owner approved R27-P0 with D1-D6 as proposed; D6 adds that the Yahoo US data is for local unlabelled pretraining only, never committed or redistributed, and A4 decides before any commercial release whether it stays. LEAD is merging P0 into main. Confirm on BOARD.md at restart.
- First task on restart: P1 (data pipeline plus leakage tests, no training). R26c (tasks/R26c.md) is queued for the first free developer.
- If the owner changes any of D1-D6: switch to r27/prism-prereg, edit docs/vanta/PRISM_PREREG.md, commit (the pre-commit hook runs tests/invariants), update reports\R27-P0-dev.md with the new head; reviews are needed again for a new head.

## Notes for whoever continues
- MLflow is approved for P2 only (pinned with dependencies, pip-audit clean, file store from config and git-ignored, UI on 127.0.0.1 only). Not installed.
- The guide's "(proposed)" items are approved; LEAD said they will update the markers on main.
- Accepted, pinned LOW from R27-L0: Ctrl+C during the 0.5 s locked-save retry loses that one item while the tool says finished items are saved (fix would be in persist() of tools/labeling/label.py).
- data/raw/* in the worktrees are junctions into the main checkout. Never write there.
- Before committing: 3.5 GB free and no python process over 500 MB; no heavy or GPU job while data_refresh or data_refresh_daily runs (daily from about 20:30).
