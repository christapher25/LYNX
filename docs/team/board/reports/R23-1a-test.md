APPROVED at ea18f9b (round 4), with three LOW (fragments and a lost traceback tail at the cap)

# R23-1a round 4: test and verify report (TESTER, 2026-12-10)
Head **ea18f9b** on row23/data-crypto (round 4: cap 0279ce2, token bounds ea18f9b; my tester/R23-1a already merged). Replaces the round 3 report. Tester branch **tester/R23-1a at the commit on top of ea18f9b** (the round 4 tests only), nothing pushed. Temp keys only.

## Suites (single files, 3 passes)
tests/test_R23_1a_tester.py (mine): 101 passed every pass (the 4 round 3 xfails now pass: they were the pass condition); test_R23_1a_privacy (26), round2 (17), round3 (67): all passed. tests/invariants run by the pre-commit hook on my commit.

## Round 3's MEDIUM, now
**FIXED.** `scrub` scrubs at most SCRUB_MAX = 8000 characters of each message, exception text or extra value, backs the cut up to a separator within 300 characters, drops the rest and writes `[TRUNCATED n chars]` (nothing unscrubbed is ever logged); the email, JWT, Basic and Bearer patterns are bounded. My four pinned inputs (20 000 `a...@`, `%40` x 8000, 20 000 digits, `@` + `a.` x 8000) now pass a 0.5 s budget, and the worst cases inside the cap measure 0.5 to 13 ms (`%40` x 2660: 13 ms; `a`x7990+`@`: 7 ms; 8000 digits: 8 ms; Bearer + 7990 characters: 0.5 ms). Checked in my tests: the cap counts characters (not bytes), exactly 8000 is untouched and one more is cut with the exact dropped count, a 7900-character Bearer token is redacted whole and a 20 000-character one leaves no token text, long extra values and long exception text are capped, nothing logged exceeds the cap plus the marker.

## New findings (all LOW, caused by the cap and the bounds)
1. **A local part longer than 64 characters keeps its first characters visible.** The bound `{1,64}` starts the match 64 characters before the `@`: `"L" * 100 + "@example.com"` logs 36 `L`s then `[REDACTED]`. (Invalid as an address, but logged as typed.)
2. **A cut inside a long unbroken string leaves a fragment of an address.** The cut backs up to a separator only within 300 characters; with none, it falls on the cap: `"x"*7985 + "alice.verylonglocalpart@example.com"` logs `alice.verylongl` then `[TRUNCATED]`: the `@` and the rest are dropped, so nothing matches and the fragment stays.
3. **A long traceback loses its last line.** Only the head is kept, so a traceback over 8000 characters (about 150 frames, or a deep recursion: 15 661 characters in my test) is cut before `ValueError: the real error`, the line that says what went wrong. Keeping the head and the tail (each scrubbed) and dropping the middle would keep both and still bound the cost.
All three are pinned as KNOWN_GAP tests (they assert today's behaviour). I would fix 3 before launch (it costs debugging); 1 and 2 are small leaks of a fragment of a value that is already unusual.

## Mutants
Not re-run this round (the bounds are checked by the timing tests, which fail on the quadratic version: round 3 showed 2 to 66 s). DEV-A reports its round 4 mutants in R23-1a-dev.md.
