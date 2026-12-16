# R25-5 security review (LEAD)

Head SHA: fe4fe95 (row25/ci-floor, from main 21884d2)
Result: CLEAR with 1 LOW (fixed in a tiny follow-up commit before TESTER's review).

- **The floor:**
  - passed > 0;
  - passed + skipped + xfailed + xpassed + failed + errors == collected;
  - collected >= `tests/invariants/ci_min_collected.txt` (875). A lowered minimum is logged against the base.
- **The summary line** is the last line that matches pytest's summary pattern, so trailing stderr cannot zero the counts.
- **The base:** a merge commit with no `--base` is diffed against its first parent (validated as 40-hex, and `^2` must exist); otherwise the merge base with `--base` or main. `git show` uses only a validated 40-hex base. A MAY-SKIP loosening is logged.
- **LEAD real run of the script at fe4fe95** (scratch clone, its `main` at 21884d2): PASS, 867 passed, 8 skipped. Allowance list unchanged since merge base 21884d2; minimum collected 875 (no base file); floor check ok; collect-only 875. The minimum of 875 equals the real collected count.

## LOW-1: `--base` is passed to `git merge-base` without an option guard
A value starting with "-" would be read as an option. Only LEAD runs this, so the risk is low. Fix: refuse a leading "-" with exit 2, and add `--end-of-options`.

## Guard (1e70671) and merge
The guard refuses a leading "-" before any git call, and merge-base gets --end-of-options: CLEAR. TESTER APPROVED (f6d3350). MERGED 1ac657a. On the scratch merge the log used the first parent 21884d2: allowance unchanged, minimum 875, floor ok.
