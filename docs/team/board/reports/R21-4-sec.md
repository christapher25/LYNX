Task: R21-4
Role: LEAD (security review, lean mode by the owner's order of 2026-11-16)
Branch: row21/guard-reparse
Head SHA: 483f315
Result: CLEAR
Date: 2026-11-16

Reviewed: git diff d894e5c..483f315 (scripts/history_guard.py, tests). Read-only tool: the diff adds no write, delete, network, subprocess, eval or secret. The new input file is parsed with json and validated (types, duplicates, cutoff equal to the snapshot's); the symbol must be a plain file name (no separators, no `.`/`..`) before it is joined to the actions directory. A malformed file fails the run with nothing verified (fails closed), and `--only` without corporate_actions fails closed too (tester mutant m2).
The admission rules can only widen what passes when the listed rows hold exactly the listed new values and restoring the old values reproduces the snapshot; the list is the committed, sha-pinned file.
INFO (TESTER 1, logged): rule 4 admits an AVG_TURNOVER-only change for any row of a universe year while an applied list is given; LEAD bounds it after the rebuild with a before/after comparison of the universe files (max relative difference, rows changed, symbols) and reports it to the owner.
INFO (TESTER 2): JSON booleans pass the value-type check; the file is machine-built.
No LOW, MEDIUM or HIGH finding.
