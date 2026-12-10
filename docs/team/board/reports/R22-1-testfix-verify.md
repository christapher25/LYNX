APPROVED

Task: R22-1 test fix
Role: TESTER (verifier checks, lean mode)
Branch: row22/m4-inputs-testfix (checked detached at 6f1a16f)
Head SHA: 6f1a16f
Result: APPROVED
Date: 2026-12-08

## Findings
1. LOW (see R22-1-testfix-test.md): a missing feature file now skips the real-data check rather than failing it. LEAD should confirm the run reports passed, not skipped.

## Checks that passed
a. It matches the request: the real-data check uses fixed names. Three are F&O names with pledging and band data; 20MICRONS is a banded name outside F&O. It also asserts that fno_oi's age is >= 1, which is lag 1, published after 19:00.
b. No assertion was removed or weakened, and two were added (fno_oi age, F&O values for the F&O names). The comment explains why the old alphabetical choice was wrong: the first names alphabetically have no F&O, so check_inputs rightly refused them.
c. Pre-registration: nothing outside the test file changed. No M3 file, no M4_PREREG.md and no paper-log file.
d. Data rules: the test only reads data (2024-H1, every 5th session, 4 names), and it reads nothing unless LYNX_R22_REAL=1.
e. Conventions: one file, in an allowed path. No dependency and no secrets.

- At 6f1a16f: 39 passed, 1 skipped (the R22-1 test files). Real-data run: LEAD.
