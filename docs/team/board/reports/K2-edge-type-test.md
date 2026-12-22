Task: K2-edge-type
Role: TESTER
Branch: tester/K2-edge-type (from kg/k2-edge-type 65c7b30)
Head SHA: 65c7b30. Tester branch SHA: b9b7437 (65c7b30 + 3 test groups appended to tests/test_K2_tester.py), nothing pushed.
Date: 2026-12-16
Result: APPROVED

APPROVED at 65c7b30: write_edges now validates edge_type exactly like version, before any folder is created. My F2 xfail passes with its mark removed by DEV (the removal touches only the mark; the test body is unchanged).

## Findings
None.

## Commands and results
- python -m pytest tests/test_K2_tester.py tests/invariants/test_kg_edges.py -q: 105 passed in 2.99s.
- test_K2_tester.py three runs: all passed each time.
- Pre-commit hook on my commit passed the invariant suite. Nothing written under data\.

## Tests added (appended to tests/test_K2_tester.py)
- 23 bad names of any shape (empty, dots, slashes, backslash, tab, newline, trailing newline, drive letter, absolute, non-ASCII, full-width, leading dash, shell characters, None, int, bytes, list), as edge_type and as version: each refused and nothing created.
- Five edge types in use or plausible are accepted and land in edges/<type>__v1.parquet.
- An existing version is still never overwritten; the same version for another type is a separate file.

## Mutants killed (scratch edits, restored, tree clean)
edge_type not validated (2 tests); isinstance check removed (None and 5 cases); ".." rule removed (a..b cases).

## For LEAD
Merge tester/K2-edge-type with the task. Next in my queue: K3 (67b17ac) and the K1 re-issue (72330e3).
