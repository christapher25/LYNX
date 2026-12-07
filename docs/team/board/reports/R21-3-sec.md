Task: R21-3
Role: LEAD (security review, lean mode by the owner's order of 2026-11-16)
Branch: row21/apply-reparse
Head SHA: f04da58
Result: CLEAR
Date: 2026-11-16

Reviewed: git diff d894e5c..f04da58 (scripts/apply_corp_action_reparse.py new; `verify` hook in scripts/apply_corp_action_correction.py; tests).
- No network, no subprocess, no eval/exec, no secrets, no new dependency. Paths come from config (CORPORATE_ACTIONS_DIR, LOG_DIR) or CLI arguments. Writes: the approved file (`--out`), the summary, and (apply without --dry-run) only `<actions_dir>/<symbol>.parquet` through the existing atomic writer, after an in-code before/after check. Dry run writes only to a system temp dir.
- The proposal is pinned by sha256 and the count; the old-value check stops an apply against data that is not what was approved.
LOW 1 (logged, not blocking; TESTER finding 1): `symbol` from the approved file is used in a path without a basename check, so a HAND-EDITED file with `../X` could rewrite a Parquet outside the actions dir. The real file is machine-built from stored symbols, committed, and its sha256 is recorded in the summary. Fix in follow-up R21-3b (refuse a symbol that is not a plain file stem; un-mark the tester's xfail).
LOW 2 (logged; TESTER finding 2): the in-code check compares null-typed columns loosely (a string "0.5" equals 0.5). Tests catch the regression; tighten in R21-3b.
No MEDIUM or HIGH finding.
