# R25-3 security review (LEAD)

Head SHA: 43e5bab (tests first bee1800; base 22db431)
Result: CLEAR (1 INFO).

- Skipped ids are a set. The count comes from the final non-empty line only. The count must EQUAL the number of distinct named ids, in both directions, so a duplicate line can no longer hide an unnamed skip (TESTER's R25-1 LOW).
- `allowance_diff`: git calls run with the allowlisted env and a validated 40-hex sha. The merge base is checked against 40-hex before use. It only reads (`git show <base>:file`).
- Only the two matching strict-xfail markers were removed from the tester file; no other tester test changed.

## INFO-1: the allowance diff is blind in LEAD's merge procedure
LEAD runs ci_equivalent on the merge commit inside a scratch clone whose `main` IS that commit. `merge-base <sha> main` is then the sha itself, so the log always says "unchanged", even when the merged branch added skips.
Fix in a later round: when the commit is a merge, diff against its first parent (`<sha>^1`); or add `--base <ref>` (default main), which LEAD sets to the pre-merge main. Until then LEAD checks `git diff <pre-merge main> <merge> -- tests/invariants/ci_expected_skips.txt` by hand at each merge.
