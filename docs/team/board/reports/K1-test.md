Task: K1
Role: TESTER
Branch: tester/K1-r1 (from kg/k1-tables 72330e3)
Head SHA: 72330e3 (round 1). Tester branch SHA: bf1918b (72330e3 + tests/test_K1_tester.py, 49 tests, defect marks removed), nothing pushed. Replaces tester/K1 (1eb6a34).
Date: 2026-12-16
Result: APPROVED

APPROVED at 72330e3: all five round-0 findings are fixed and verified; the 7 strict xfails XPASSed and I removed their marks. No new findings.

## Round-0 findings, status
1-2. Dates: only strict YYYY-MM-DD is read; 03/04/2026, 04.03.2026, 01-02-2026, times, timezones, 20261220, 2026/12/20, 2026-1-5, 2026-02-30 skip the row with a reason, in verified_on, valid_from and valid_to; empty valid_from/valid_to still allowed. FIXED.
3. Same-ISIN pair makes no edge, and does not hide a real edge to a third company. FIXED.
4. A window listed twice is one span; distinct spans of one symbol stay. FIXED.
5. Either target file existing stops the job (FileExistsError) before the other is written. FIXED.
Also fixed: empty filled_by skipped; bad --as-of or missing --names file exits 2 and writes nothing.

## Still open for LEAD (decision, not a defect)
O-2 reading: a stated valid_from before verified_on is used as stated (DEV's reading, pinned by test_a_stated_start_before_the_verification_is_used_as_stated_info). Literal reading of KG_DESIGN 6.5 would be start = max(valid_from, verified_on). Confirm before real rows are loaded; if changed, that one test must change with it.

## INFO
Names stay empty without --names; long-gap windows give None between spans; real-data entity build and first real promoter rows are LEAD's.

## Commands and results
- python -m pytest tests/test_K1_tester.py tests/test_kg_tables.py tests/invariants/test_kg_tables_invariants.py -q: 95 passed in 8.79s.
- My file three times: 49 passed each. Pre-commit invariants passed on my commit. Nothing under data\.

## Mutants (scratch, restored, tree clean)
Lenient dates killed (2026-1-5 case; strptime alone still rejects the other formats); same-ISIN allowed killed (3 tests); duplicate-check on the second file only... n/a; target check on entities only killed (3 tests). Target check on edges only survives, and is equivalent: an existing entities file is refused by write_entities itself before anything else is written.

## For LEAD
Merge tester/K1-r1 with the task (not tester/K1). Next in my queue: K2b (7827afc), K3 (67b17ac), R27-P2 re-issue (3ad239d).
