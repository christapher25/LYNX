# R25-6 security review (LEAD)

Head SHA: e132037 (row25/ci-min, from main 1ac657a; tests first a1fb0e1)
Result: CLEAR with 1 LOW (a small follow-up commit before TESTER's verdict).

- **Effective minimum** = max(commit, base); a lowered or deleted file no longer lowers it. `--allow-lower-minimum "<reason>"` (non-blank) logs the old value, the new value and the reason.
- **Added or loosened skips** against the base fail without a non-blank `--allow-new-skips "<reason>"`, which is logged. A base with no allowance file holds nothing against the commit (the list is being introduced).
- **A fake mid-run summary** is overridden by pytest's real final line.
- **LEAD real run of the script at e132037** (scratch clone, main = 1ac657a): PASS, 867 passed, 8 skipped; merge base 1ac657a; unchanged; minimum 875 (base 875); floor ok; collect 875.

## LOW-1: fails OPEN when the base cannot be resolved
With no resolvable base, the allowance check says "merge base unavailable" and holds nothing, and the minimum falls back to the commit's own value (a deleted file means no floor). A commit that deletes both files would then pass.
Fix: an unresolvable base FAILS (exit 1, "pass --base <ref>"). Test plus mutant.

## Delta (93eaabf): CLEAR
- An unresolvable base adds a floor failure ("pass --base <ref>"): fail closed.
- A missing ci_min_collected.txt at the commit fails even with --allow-lower-minimum ("write a smaller number, do not delete the file"). No file at either the commit or the base is still fine.
- Test change: the shared FakeRunner now resolves a base (40 c's) whose `git show` answers "not found". This equals the older tests' implicit assumption (nothing committed at the base), so no check is hidden. TESTER is to confirm.

TESTER APPROVED the delta (ac5270a). MERGED 816b9cc. The scratch-merge run of this script used the first parent ff78fd9: allowance unchanged, minimum 875 (base 875), floor ok, 879/8/887.
