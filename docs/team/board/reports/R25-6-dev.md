# R25-6 DEV-A report (ci_equivalent: the minimum cannot be lowered silently) - branch row25/ci-min (from main 1ac657a)
Tests first a1fb0e1 (tests/test_R25-6_ci_min.py, 16 tests), code in the next commit (SHA in the READY message).
1. Effective minimum = max(commit's ci_min_collected.txt, base's). A deleted file falls back to the base's value; collected below it FAILS even if the commit lowered or deleted its own file. No base value: the commit's value alone.
2. `--allow-lower-minimum "<reason>"`: a lowering fails without it; with a non-empty reason the log records old value, new value and reason, and the effective minimum becomes the commit's own value (so collecting fewer than that still fails). Empty or blank reason is not a reason.
3. `--allow-new-skips "<reason>"`: an entry ADDED to the allowance list, or LOOSENED to MAY-SKIP, compared with the base, FAILS without it ("added skip without --allow-new-skips: <id>" / "loosened skip ..."); with a reason the log records it. Removed or unchanged entries need nothing. If the base has no allowance file (or no base can be resolved) nothing can be held against anything: logged as before, no failure.
4. Fake summary: tests that a fake `=== N passed in 1s ===` printed mid-run is overridden by the real final line (both a passing and a failing case).
Mutants, all killed: effective = commit value only (2 tests); lowering needs no flag (5); empty reason accepted (2); added skips not gated (2); loosened not gated (1); first instead of last summary line (1).
Older tests: none changed. 178 tests pass across the six ci files.
Usage note: LEAD only uses the flags, and only with the owner's or TESTER's agreement on removed tests/skips.
