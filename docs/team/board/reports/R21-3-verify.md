APPROVED

Task: R21-3
Role: TESTER (verifier checks, lean mode)
Branch: row21/apply-reparse (checked detached at f04da58)
Head SHA: f04da58
Result: APPROVED
Date: 2026-12-07

## Findings
1. MINOR. scripts/apply_corp_action_reparse.py:148 (load_approved) accepts any non-empty `symbol`; the apply step opens `actions_dir / f"{symbol}.parquet"`, so a hand-edited `symbol: "../OUT"` can reach a file outside the actions dir. Same as TESTER finding 1 (R21-3-test.md), pinned by the strict xfail on tester/R21-3 (6aa210b). Fix: refuse `Path(symbol).name != symbol` in load_approved (exit 2). The real file is machine-built by build-approved from stored file names, so not blocking.
2. MINOR. scripts/apply_corp_action_reparse.py:185-190 (_check_written): for a stored null-typed column any written type passes, and `_same` treats "0.5" as 0.5, so the in-code check would not catch values written as strings (the tests do). Same as TESTER finding 2. Fix: for null-typed stored columns require float for the numeric FIELDS and string for action_type/parse_confidence.
3. MINOR (scope note). scripts/apply_corp_action_correction.py:99-105: the brief allowed touching this file only to make a helper importable; the change adds an optional `verify` callback to `_write_table_atomic`. Default None keeps the old behaviour (R20-3 tests green: 92 passed incl. test_apply_corp_action_correction.py) and LEAD accepted it on 2026-11-16 14:45, so it is in scope by that answer.

## Checks that passed
a. Every behaviour maps to the brief. build-approved: sha256 check (exit 2, nothing written), selection on `check_combined == "consistent"` and `--expect-count`, exactly one stored row by (ex_date, raw_subject), stored factor vs `old_factor` and re-parsed factor vs `new_factor` via `_same` (12-place rounding, null equals null), old/new over adjustment_factor + PARSED_FIELDS, held entries with exactly the six brief keys, `approved_by` fixed text, `history_cutoff` = HISTORY_CUTOFF = "2026-09-29" (propose_corp_action_reparse.py:37), sorted output, indent 1, UTF-8. apply: validation (malformed / duplicate / in both lists → exit 2, no summary), old→new, new → already_applied, anything else fails only that symbol (exit 1 at the end), stored Arrow schema via `_typed_table`, atomic write via `_write_table_atomic`, re-read-and-compare before the replace, dry run outside data/, summary JSON with per-symbol status, counts and the approved sha256, Loguru. Additions (summary `dry_run`, `by_kind`, `kinds`; dry-run temp-dir cleanup tolerance) are stated in the dev report and change no result.
b. Nothing missing: every tests-first case is present (25 dev tests + TESTER's), and all five mutation proofs (a)-(e) were shown to fail tests.
c. No pre-registered value involved. The 297/44 split and the proposal sha256 are the owner's decision A, used as given.
d. Data rules: missing values are JSON null and Arrow null, never 0 (`_jsonval`; float NaN → null in `_apply_symbol`); a `lose` sets the factor to null (tested). Only the listed fields of listed rows can change; every other column is compared with Arrow `equals` and type before the replace. No network.
e. Conventions: paths through config (CORPORATE_ACTIONS_DIR, LOG_DIR); Loguru only; no new dependency; nothing deleted; local I/O only, no retries (per brief); allowed paths only.
f. Tests read: they compare bytes, mtimes, Arrow types and every untouched cell, not only exit codes.
g. Hand check of the real numbers (from R21-3-dev.md and R21-3-test.md, two independent runs): 297 approved = 293 gain + 4 lose in 288 symbols; 44 held = 43 no_price + 1 inconsistent; 297 + 44 = 341 proposal entries. Dry run 288 applied / 0 failed, 0 files changed under data/raw/corporate_actions (3,132 files, mtime+size).
- Branch vs main: main's later commits (to e22a42e) do not touch these three files.
- `python -m pytest tests/test_apply_corp_action_reparse.py tests/test_propose_corp_action_reparse.py tests/test_apply_corp_action_correction.py -q` at f04da58 → `92 passed in 3.70s`. Invariant suite at this SHA: 825 passed (R21-3-test.md).
