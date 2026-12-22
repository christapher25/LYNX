Task: N1
Role: TESTER
Branch: tester/N1-r1 (from n1/constituents 06c4904)
Head SHA: 06c4904 (round 1). Tester branch SHA: 4e28193 (06c4904 + tests/test_N1_tester.py, 99 tests: 96 pass, 3 strict xfail), nothing pushed. Replaces tester/N1 (609ae33).
Date: 2026-12-16
Result: CHANGES REQUIRED

CHANGES REQUIRED at 06c4904, narrowly: the superseding rules work for the cases in the owner note and the three round-0 LOW findings are fixed (their xfails flipped, marks removed), but one MEDIUM and two LOW superseding gaps are pinned. They matter only once the crawl finds notices that conflict or name each other; fix before the real crawl is trusted.

## Round-0 findings, status
1 (superseding): IMPLEMENTED: chain A to B to C (only C applies), date-only amendment uses the later notice's date, conflicts listed and not applied, superseded rows never deleted, flags survive a parquet round trip (tested through write and read), reconstruction, verifier and base builder skip superseded and conflicted rows. 2 null ISIN: FIXED. 3 blank ISIN in an official list: FIXED. 4 unknown NIFTY heading: FIXED (raises, document listed as unparsed).

## Findings
1. MEDIUM, constituents/reconstruct.py (via supersede.py) (F6): when a conflicted ADD is withheld and a later notice REMOVES the same member, reconstruction raises "remove of a non-member" and verify_n1 crashes with it, instead of listing the failing dates as the owner note says. Fix: a remove whose matching add was withheld by a conflict is withheld too (or the verifier collects the error as failing dates). Test: test_a_conflicted_add_followed_by_a_removal_still_lets_the_verifier_list_the_dates (xfail strict).
2. LOW, constituents/supersede.py (F4): two notices that name EACH OTHER (a typo or parse slip) both become superseded: the change has no live row, silently, with no conflict reported. Fix: a reference cycle is a CONFLICT. Test: test_a_reference_cycle_is_reported_as_a_conflict_not_silently_dropped (xfail strict).
3. LOW, constituents/supersede.py (F5): an EARLIER notice naming a LATER one is accepted (the later notice is replaced by the earlier). The rule says a later notice supersedes. Fix: require announced_at of the naming notice >= the named one, else conflict. Test: test_a_notice_cannot_supersede_one_announced_after_it (xfail strict).

## INFO (pinned as passing tests)
- Supersession is per (index, ISIN, action): if B replaces A's removal of Yes Bank but adds a different company than A did, A's add stays live; only the count check shows it. Probably what the owner wants ("for that change"); say if not.
- A circular number is matched by suffix: the same number in two departments (NSE/FAOP/100, NSE/CML/100) would match both. Real ids may need the department in the reference.
- Two notices agreeing exactly on one change are listed as a conflict (conservative; DEV asked LEAD whether to collapse them). Order of input rows does not change the result; resolve is idempotent; a notice naming an unknown circular changes nothing and is reported; a notice cannot supersede itself.

## Commands and results
- python -m pytest tests/test_N1_tester.py and DEV's seven N1 files -q: 176 passed, 3 xfailed in 4.99s.
- My file three runs: 96 passed, 3 xfailed. Pre-commit invariants passed on my commit. No network, nothing under data\.

## Mutants killed (scratch, restored)
Superseded rows still applied (3 tests); conflicted rows still applied (2+); conflict test inverted to same-notice (3). Survivor: a notice may name itself (equivalent: the group needs two notices and the successor search already excludes itself). Round-0 mutants stay killed.

## For LEAD
Send finding 1 (and 2-3, small) to DEV-B; I re-review quickly. Decide: collapse agreeing duplicates or keep them as conflicts; whether supersession per company is right when a replacement names a different company. Merge tester/N1-r1 (not tester/N1).
