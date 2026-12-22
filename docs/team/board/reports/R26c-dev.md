Task: R26c (incremental daily rebuild)
Role: DEV-A
Branch: row26c/incremental-rebuild (from main 1a0be4c)
Head SHA: 53f0696 (slices 1 and 2a committed; hook passed; main 77fe21b merged in)
Result: IN PROGRESS (not READY)
Date: 2026-12-16

## PLANNING (design agreed with the code I read)
- Contract (`data/incremental.py`): per-step watermark `<out dir>/_built_through.json` (written by every full rebuild and by every incremental run); an incremental run proves watermark == previous session (or == D: a rerun) and otherwise runs FULL for everything, logging "a gap" / "no watermark". Changed symbols come from the daily job's corporate-action step through a JSON file for the day (`--changed-file`). Every full-path decision is logged with its reason (`log_fallback`). A rerun never appends D twice.
- Slice 1 (done): `adjust_prices --incremental --day D --changed-file F`. Unchanged symbol: append D's row (ADJ = raw, flag False; no action can touch D). Changed symbol, an action that became reached on D, or a failed precondition (no file, other columns, file not ending at the previous session): full recompute from the raw columns the adjusted file already keeps (they are the bhavcopy rows), so no archive scan; only a symbol with no usable file reads the archive (one pass, only those symbols). Weekly `main()` is unchanged apart from writing the watermark.
- Slice 2 (next): delivery, pledging, circuits, fno blocks (lookback per block, same contract), then flows and breadth (market level), then wiring in `scripts/run_data_refresh_daily.py` (pass `--incremental --day --changed-file` for each step; the changed file is written from `ca_symbols(day)`), then synthetic timing.
- Universe: `data/build_universe.py` already skips year files that exist, and a year's file depends only on data before 1 Jan of that year, so on a normal day nothing is rebuilt; its 0.3 min is the panel load. I plan NO change there (will show with a test: a rebuild through D-1 and through D give identical files for D's year).
- History guard: unchanged.

## Slice 1 results
- `python -m pytest tests/test_R26c_adjust_incremental.py` -> 15 passed (equivalence is byte-exact: assert_frame_equal(check_exact=True) of every symbol's file against the module's own full rebuild). Cases: ordinary day; split ex on D (full path, found by itself); changed symbol with a newly filed past action; no D row for a symbol (untouched, never zero); first day after a holiday gap; symbol entering on D; symbol that left; rerun idempotent; watermark gap; no watermark; damaged file.
- Pre-commit invariants: 938 passed, 1 skipped.
- Mutants (restored; all killed): changed symbols not recomputed, watermark ignored (fallback off), D appended twice, newly reached action not detected, missing D row zero-filled; "file does not end at previous session" killed only as a pair (two layers).
- Nothing run on real data. No timing yet (needs the remaining blocks).

## Slice 2a: delivery (53f0696)
- `features.blocks.delivery --incremental --day D --changed-file F`. Per symbol: D's row from the last 21 rows of the adjusted panel (LOOKBACK_ROWS = 20: shift(20) and the trailing-20 window) and the raw delivery files of that window only, appended to the existing feature file. FULL path (existing pipeline code, one `load_delivery()` for all such symbols): changed symbols, no or damaged feature file (columns, or not ending where the panel does before D), a window that starts more than 90 days back, and EVERYTHING when the watermark is not the previous session, or when a window file holds rows of another date (the stale re-served file rule: dated by rows, so the window is proven clean first). No D row in a symbol's panel: untouched. The full `run_delivery_pipeline` writes the watermark.
- Tests: tests/test_R26c_delivery_incremental.py, 17 passed (7 window-edge days incl. the 20/21/22-row boundaries, missing and quarantined observations stay NaN, split on D, no panel row today, holiday gap, rerun, watermark gap or none, stale file, damaged file, long window, CLI). Pre-commit invariants: 980 passed, 1 skipped.
- **Float tolerance stated (the brief asks per column):** every column is bit-exact EXCEPT `delivery_qty_ratio_20d`, which agrees to a relative 1e-12 with identical NaN positions: pandas' rolling mean keeps a streaming sum, so its last bit depends on the rows before the window, and a 21-row slice cannot reproduce that. Rows are computed fresh from their own window, so the difference never accumulates over days.
- Mutants (all killed): lookback one row short 10 tests; changed symbol not recomputed 1; watermark ignored 1; D appended twice 1; stale-file check off 1; missing observation zero-filled 1; 90-day rule off 1.
- Next: pledging, circuits, fno, then flows and breadth, the daily-job wiring, timing. Then SEC-NAMES (LEAD's order), then P-ENROL, P-CHARTS.
