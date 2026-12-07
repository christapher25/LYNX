APPROVED
Task: R20-4
Role: VERIFIER
Branch: row20/unexplained-moves-report
Head SHA: f6deaac
Result: APPROVED
Date: 2026-11-10

No BLOCKING findings. Full diff read (main...f6deaac: scripts/report_unexplained_moves.py, tests/test_report_unexplained_moves.py). Tests re-run in LYNX_V1-verify: 14 passed in 1.1 s (synthetic tmp_path data only). I did NOT re-run the script on real data (LEAD does that); the preliminary numbers in the dev report are therefore unverified by me.

## Findings
1. MINOR (brief "Sources"): the brief said to import `load_symbol_actions`; the script re-implements its filter (adjustment_factor notna, same three columns, sorted by ex_date) in `_pre_refresh_actions` (scripts/report_unexplained_moves.py, end of that function). Needed because rows must be dropped before filtering, and the logic is identical today, but it can drift. Fix: none required; optionally add a test that compares `_pre_refresh_actions(sym, [], dir)` with `load_symbol_actions` on a fixture.
2. MINOR (brief B, "never approximate"): removal matches the first row with the same (ex_date, action_type). If a symbol had two same-type actions on one ex_date and only one was logged as NEW, the one removed may not be the appended one. Effect on counts is nil for factor-bearing rows with equal factors; could differ if the factors differ. Fix: also match on the logged factor, or note the limitation.
3. MINOR (brief F): `--out` defaults to logs/ via config.LOG_DIR as briefed, and the parent dir is created (mkdir) before writing; fine, but the CSV is written with `out.with_suffix(".csv")` so an `--out` without a .md suffix would still work. No action.

## Checks that passed
- a. Behaviour maps to the brief: A (current list + total), B (pre-refresh total, current <= cutoff, differing symbols with counts), C (after cutoff, strictly > cutoff), D (bracket and any, >=2013 and >=2016, top-20 tables with bracketing dates and ranks), E (AASTHA all/>=2013/>=2016/M1). Extras (--adjusted-dir, --actions-dir, --m1-candidates; the validate_adjustment cross-check) are declared in the dev report and are harmless; the cross-check strengthens the "identical to adjust_prices" requirement.
- b. Missing/untestable: nothing missing. Failure paths exit 1 (logged row not in file, symbol without file, removed != logged total, duplicate candidate key, definition drift).
- c. No pre-registered value changed: MAX_UNEXPLAINED_MOVE is imported (0.20), not copied; strict > confirmed in unexplained_moves.
- d. Data rules: pre-refresh state uses only DATE <= cutoff prices; rank NaN stays NaN and compares False (`NaN <= 200`); no zero-fill; bracket uses last decision date <= move date (searchsorted side="right") and first decision date > move date; no smoothed/future data issues (it is a diagnostic, not a model input).
- e. Conventions: Loguru, no print(); paths via config/adjust_prices constants; writes only --out and its CSV; no deletion; one symbol at a time (memory); no new dependency.
- f. Tests assert behaviour: T1 uses an exactly representable 0.25 band so M1 (>=) is caught; T2 shows pre 1 / current 0 and the symbol listed; T3 asserts exit 1 and no output file; T5 variants cover rank 150, 250 both sides, NaN, pre-2013, before-first-decision; T6 2019-vs-2012; T7 absent/present; T8 snapshots mtimes and asserts only out + csv are new. Mutations M1-M4 are described with a failing test each, consistent with the test bodies I read.
- g. No hand calculation requested.
