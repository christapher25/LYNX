APPROVED at 43e5bab (R25-3), with one LOW (no floor on passed tests) and two INFO

# R25-3 test and verify report (TESTER, 2026-12-10)
Head **43e5bab** on row25/ci-skips (tests first bee1800, base 22db431). Tester branch **tester/R25-3** (on 43e5bab). Fake runners only; nothing cloned or installed. Allowed paths respected: scripts/ci_equivalent.py and tests (the two matching strict-xfail markers of my R25-1 file were removed, nothing else changed there).

## Suites (single files; 3 passes of mine plus DEV-A's)
tests/test_R25-3_tester.py (13) and tests/test_R25-3_ci_skips.py: 23 passed, 1 xfailed (my pinned LOW) every pass. tests/invariants run by the pre-commit hook on my commit.

## Items
1. **Distinct ids, exact count from the final line: met.** Skipped ids are a set; the count is read from the last non-empty line only; the run fails unless it equals the number of distinct named ids, in both directions. My R25-1 LOW (a repeated line hiding a module-level skip) is closed: `3 distinct named + 4 counted` fails, `3 named + 2 counted` fails, `3 + 3` passes. A `test_x[3 skipped rows]` id or a `note: 99 skipped` line earlier in the output can no longer move the count (my R25-1 INFO is closed).
2. **Allowance diff: met.** The log gets `allowance list: N entries` and added / removed / unchanged against the merge base, "no allowance file at the merge base", or "merge base unavailable". A merge base that is not exactly 40 lowercase hex (error text, empty, `--upload-pack=x`, 39 characters, upper case) is never used and no `git show` call is made; the git calls are only `merge-base` and `show` with the validated hashes.

## Findings
1. **LOW, no floor on the passed count.** If every test except the listed skips is gone (a deleted folder, a `collect_ignore`, an `-k` in committed config), the run is `3 skipped`, exit 0, collect-only `3 tests collected`, every check passes and nothing was tested. Require passed > 0 and passed + skipped + xfailed + xpassed = collected, or a committed minimum of collected tests. Pinned as a strict xfail.
2. **INFO, a line after pytest's summary** (stdout and stderr are concatenated; a ResourceWarning or plugin message at exit) becomes the "final line": the count reads 0 and a run with listed skips fails. Safe but confusing; take the last line that looks like a summary. Pinned.
3. **INFO, the diff compares node ids only:** loosening a required skip to `MAY-SKIP`, or changing its reason, reads as "unchanged". Pinned. (LEAD's INFO-1, the diff being blind on merge commits in the scratch clone, stands; `--base` comes later.)

## Mutants (scratch copy of 43e5bab plus my file; each fails a named test)
No dedupe (1 fail), count read from the whole output (2), count may only exceed the ids (2), merge base not validated (4): all killed. DEV-A's four mutants are in R25-3-dev.md.

## Verdict
APPROVED at 43e5bab.
