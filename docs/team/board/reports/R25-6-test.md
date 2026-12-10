APPROVED at 93eaabf (R25-6 with the fail-closed delta); no open findings

# R25-6 test and verify report, with the delta (TESTER, 2026-12-10)
Head **93eaabf** on row25/ci-min (e132037 plus the delta). Tester branch **tester/R25-6** (the delta tests on top of e132037's), nothing pushed. Fake runners only. Replaces the e132037 report.

## Suites (single files, 3 passes)
tests/test_R25-6_tester.py (22), tests/test_R25-6_ci_min.py (22), tests/test_R25-5_tester.py (26), test_R25-5_ci_floor (21), test_R25-3_tester (13), test_R25-3_ci_skips (11), test_R25-1_ci_equivalent (30), test_R25-1_tester (87): all passed. tests/invariants run by the pre-commit hook on my commit.

## The delta, confirmed
1. **Fails CLOSED on an unresolvable base: met.** My strict xfail (a commit that lowered the minimum to 100 and added a skip, with no resolvable base) is now a normal test and passes: exit 1 with "the base could not be resolved: the minimum and the skip list were not compared; pass --base <ref>".
2. **A deleted ci_min_collected.txt always fails, even with --allow-lower-minimum: met.** My INFO of the first round is closed. The message tells the committer to write a smaller number instead. The effective-minimum table row for "deleted, with a reason" now expects effective 875 and a failure.

## Shared FakeRunner (tests/test_R25-1_ci_equivalent.py): no older test lost its bite
The fake now resolves a base (`merge-base` gives a fixed sha) and answers `git show` with "path not found", i.e. a base with no committed files, so the older tests keep exercising the paths they were written for (no allowance file, no minimum). The one test that needs an unavailable base (R25-3's "merge base unavailable") has its own runner and now correctly expects exit 1 (renamed "...and now fails closed"). I checked the two delta behaviours by mutation against the whole group of ci test files: removing the fail-closed line fails 4 tests; allowing a deleted minimum with a reason fails 3. No older test passes without the delta's code.
**My own earlier pins:** two R25-5 tests of mine pinned the old behaviour (a lowered minimum "is logged but does not fail"; a deleted file "switches the floor off"). They had been passing only because I ran just the R25-6 files after e132037. They now assert the R25-6 behaviour (a lowered minimum fails without the flag; a deleted file fails with "was deleted") and pass.

## Mutants
Not fail-closed (4 fail) and deleted-allowed-with-a-reason (3 fail): killed. The e132037 mutants (7) stand.

## Verdict
APPROVED at 93eaabf. No open findings.
