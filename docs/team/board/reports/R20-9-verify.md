APPROVED
Task: R20-9
Role: VERIFIER
Branch: row20/data-refresh-chain
Head SHA: 972d89f
Result: APPROVED
Date: 2026-11-12

No BLOCKING findings. git diff main...972d89f = exactly the 2 allowed files (scripts/run_data_refresh.py, tests/test_run_data_refresh.py); the job allowlist and the pipelines are untouched. Tests re-run in LYNX_V1-verify: 124 passed in 2.7 s (children faked through the `_run_child` seam; I ran no child, no network, nothing written under data\). I checked that the flags the chain relies on exist (--no-resume and --list-orphans-only in features/blocks/delivery.py:345-346 and fno.py:349-354).

## Findings
1. MINOR (brief evidence / expected runtime): the dev's estimate for the corporate-actions refresh ("~3,100 symbols at 4 workers x 0.6 s, about 8-10 min") ignores R20-2(d): the process-wide limiter spaces request STARTS 0.6 s apart across all threads, so the workers no longer divide the time. data/raw/corporate_actions has 3,132 files; with one year chunk each that is 3,132 x 0.6 s = about 31 min (more if --start is in an earlier year, one extra chunk per symbol and year). The chain's total is therefore roughly 55-70 min after the ingesters, not 35-50. Still well inside max_hours 3 and the 2 h per-step timeout; LEAD should use the longer figure when scheduling.
2. MINOR (brief item 4, design limit): the checkpoint key is only (--start date, today). A same-day rerun re-enters the ingesters, which may add newly published files, but downstream steps already completed are skipped, so the rebuilt data would not include those files until the next day or --restart-downstream. Today's brief specifies exactly this key, so it is as briefed. Optional fix: add the newest on-disk date per source (already computed for the summary) to the key.
3. MINOR (brief item 2j): the guard line passes the owner-approved corrections and fills but never --exempt-dataset, so the weekly chain verifies features_breadth strictly; the one-time breadth exemption stays a manual flag on the single run it was granted for. This is the safe reading of the owner decision. Noted so LEAD does not expect the chain to bypass a breadth difference.
4. INFO: a failed checkpoint write only warns and the fixed .tmp name is overwritten by the next write (no unlink anywhere; the module's never-deletes test still passes). Reasonable.

## Checks that passed
- Item 1: without --downstream nothing changes (all 96 pre-existing tests untouched and green; T1 asserts no children without the flag).
- Item 2: after ALL ingester steps and their manifest checks, the chain is exactly a..j in the briefed order with the briefed arguments (corporate actions refresh with --refresh-from = the --start date, adjust_prices, build_universe, delivery, pledging, circuits, fno, flows, breadth, history_guard with --skip-db and both correction files); argument lists, same interpreter, cwd = repo root, never a shell. The four per-symbol blocks are built only by `_per_symbol_block`, which always adds --no-resume --list-orphans-only; T6 asserts it for each (4 parametrized) and M2 proves the test fails when it is removed.
- Item 3: first non-zero child stops the chain and the wrapper returns that code naming the step (124 on timeout via a kill timer); a guard failure logs "history guard FAILED: stop, do not use the rebuilt data until the owner decides". A failed ingester or manifest failure means no downstream (T2, M4).
- Item 4: checkpoint in PROCESSED_DATA_DIR/data_refresh_checkpoint.json, written with tmp + os.replace after each successful non-guard step; a different start, a new day or --restart-downstream restarts at (a); the guard always runs and is never recorded as completed (T4, T5, T9 incl. a failing os.replace leaving a valid file; M3).
- Item 5: --downstream with --only, and --restart-downstream without --downstream, are usage errors (exit 2, nothing runs).
- Item 6/7: orphan lines ("orphan symbol file(s) ... NOT deleted") are collected from child output and repeated in the summary with per-step status and seconds, total time, newest on disk per source and the guard's last line; the wrapper deletes nothing.
- Item 8: Loguru only, config paths (PROCESSED_DATA_DIR added to the config import), no new dependency.
- Mutation proofs M1-M5 map to tests I read (T3, T6/T1, T5, T2, T1 order).
- No pre-registered value, data or model touched. Not re-run: tests/invariants (825 at the author's pre-commit; TESTER).
