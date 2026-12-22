# DEV-A handover (2026-12-16, owner pause)

Role: DEV-A. Worktree: C:\Users\chris\PycharmProjects\LYNX_V1-devA. Loop cron job 97dcffe0 CANCELLED (CronDelete confirmed). Nothing pushed. Tracked files clean; only untracked scratch (catboost_info/ etc.) remains. No job or fetch running.

## Branches and heads (all committed with the pre-commit hook)
- **row26c/incremental-rebuild 53f0696** (from main 1a0be4c, main 77fe21b merged in) - R26c IN PROGRESS, not READY.
- **app/snapshot-v2 1ceaad2** - P-EXPORT READY (main 77fe21b merged), NOT yet reviewed by TESTER.
- **kg/k1-tables 72330e3** - K1, VERIFIER and TESTER round 1 fixed, awaiting round-2 check. **kg/k3-features 67b17ac** - K3 READY.
- **row23/rate-limits 0dd3447** (R23-2b) and **row23/passkeys 20310cc** (R23-2c): both landed on main (537cd2f, 77fe21b); nothing left to do on them.
- llm/l2-eval 0c83502, llm/l3-qlora d2816f9: merged by LEAD.

## Done
K3, K1 fixes, L2/L3 merges, R23-2b, R23-2c, P-EXPORT (+ merge of main, create_app resolved, `trust_test_key` fixture in tests/conftest.py), R26c slice 1 (adjust_prices) and slice 2a (delivery).

## R26c state (reports\R26c-dev.md has details)
- Done: `data/incremental.py` (watermark `_built_through.json`, changed-symbols file, logged fallback); adjust_prices `--incremental --day --changed-file` (15 tests, mutants killed); delivery `--incremental` (17 tests, 21-row window, 90-day rule, stale-file rule, ratio column agrees to rtol 1e-12, all else bit-exact; mutants killed).
- Universe: no change planned (year files already skipped when present).
- NOT done: pledging, circuits, fno blocks; flows and breadth (market level); wiring in scripts/run_data_refresh_daily.py (pass `--incremental --day D --changed-file F`, write F from `ca_symbols(day)`); synthetic timing; final report update; no real-data check (LEAD's).

## Exact next step
On row26c/incremental-rebuild: read features/blocks/pledging.py, circuits.py, fno.py (per-symbol blocks, same pattern as delivery.py: LOOKBACK constant, `run_*_incremental`, watermark written by the full run, tests/test_R26c_<block>_incremental.py with synthetic tmp dirs, commit, then mutation proofs from the committed state via a temp driver). Then flows and breadth, then wire the daily script, time on synthetic data, update the report, report READY.

## Queued after R26c (briefs exist, NOT started; owner pause)
SEC-NAMES (tasks\SEC-NAMES.md; no fetch before owner resumes), P-ENROL, P-CHARTS. Also pending when relevant: TESTER re-check of P-EXPORT; K1 round 2.

## Blockers / open questions
- P-EXPORT open decision: which run and arm feed the snapshot (default arm a, run 0, all published rows + top 10 per horizon).
- Pre-existing, not mine: test_R26_tester.py order dependency; test_R26b_ca_scan.py flaky under load.
- Optional L1 VERIFIER minors not done (compute dtype float16 vs bf16; old scripts/verify_llm_vram.py unsloth name).
