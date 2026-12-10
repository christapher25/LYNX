APPROVED at 0a06b98 (R23-1c), with one LOW and two INFO

# R23-1c test and verify report (TESTER, 2026-12-10)
Head **0a06b98** on row23/scrub-edges (round 5: scrub with 300 characters of context, then cut; token-hash guard narrowed to what .gitignore covers). Tester branch **tester/R23-1c** (0a06b98 merged with main; my tests are in the working tree, NOT yet committed: free RAM is 3.2 GB, under the 3.5 GB rule for the pre-commit hook), nothing pushed. Temp keys, fake runners; no real data.

## Suites (single files, 3 passes)
tests/test_R23-1c_tester.py (mine, 131 + 1 skipped: symlink), test_R23-1c_scrub_edges (68), test_R23-1c_cut_sweep (46), test_R23-1c_token_path (38), and my R23-1a (101), DEV-A's R23-1a privacy/round2/round3 (26/17/67), R23-0b tester (63) and safety2 (58): all passed every pass. All eight ci files passed (30, 87, 11, 13, 21, 26, 22, 22).

## My round 4 findings, now
1. **Local part over 64 characters: FIXED** (any length inside the cap, whole run; lookbehind keeps it linear; adversarial inputs under 0.5 s).
2. **Fragment at the cut: FIXED** (window scrub, then the trailing or leading unbroken run is replaced by [REDACTED]). Swept at five cut offsets.
3. **Lost traceback tail: FIXED** (head 4000 + tail 4000 scrubbed with context; the final line survives, also through a log record).
4. **Token-hash guard: met, and narrower than the brief** (see the decision below): the guard accepts exactly paths .gitignore ignores (under data/processed/, data/raw/, or data/ with token_hashes in the name). I checked every accepted sample against `git check-ignore`.
5. **My interim findings:** the quoted-value leak (`password="my very secret phrase"` cut inside the quotes) is FIXED (unterminated quotes redact to the end, plus context); the `_patch`-uses-`scrub` survivor is now killed by my end-to-end test.

## Test changes disclosed by DEV-A, checked
- Two round-4 tests of mine now count 1 dropped character and the head keeps its trailing space: **justified** (the cut now falls after whitespace instead of backing up to a separator; the count is still exact).
- data/a/b/c.json guard test replaced: **justified** by the narrower rule (replaced with the processed/raw/token_hashes cases, mine cover them).
- data/constituents/a.json dropped: **justified** (in a worktree data/ is a junction to the main checkout, so it resolves outside the repository and is allowed there; I dropped the same sample).

## My own offset sweep
Eleven secret shapes (Bearer with `/` `=` `+`, password=, JSON password/secret with double and single quotes, a 500-character quoted passphrase, plus-addressed email, card, phone, payment id, field=) at every offset of the cap, the exception head edge and the exception tail edge (about 11 x 3 x 50 cuts): no 5-character piece of any secret survives, except one case below.

## Findings
1. **LOW, a quoted value longer than 300 characters leaks words at the tail edge.** `_cut_tail` scrubs with 300 characters of context; a quoted multi-word value (a 500-character passphrase) whose opening quote is more than 300 characters before the tail start is seen without its quote, so the words after the cut survive (pinned, KNOWN_GAP; killed by a context-length mutant). Needs a 300+ character quoted passphrase AND a tail start inside it.
2. **INFO, the guard accepts the one tracked file under data/raw/** (data/raw/DATA_NOTES.md is re-included by .gitignore). Contrived. Pinned.
3. **INFO, the TRUNCATED count counts scrubbed characters** when a redaction shortens the window; cosmetic (DEV-A's own test checks the exact count in the ordinary case).
4. INFO, Windows-only: the guard compares a lower-cased path, .gitignore patterns are case-sensitive on Linux (`TOKEN_HASHES.json`); owner is on Windows.

## Mutants (scratch copy of 0a06b98 + my file, git init for check-ignore; each fails a named test)
No context (card cut, others), context 20 (json_password tail sweep), unterminated-quote redaction removed (cap sweep, long quoted), `_patch` head-only (my end-to-end test), tail fragment kept (my tail-run test, DEV-A's), head fragment kept (5), local-part bound 64 (4+), short tail (2), token_hashes-name rule dropped, raw dropped, all of data/ allowed: all killed.

## Not yet done
**ci_equivalent on 0a06b98** (heavy: a fresh venv and the invariant suite) and my commit wait for RAM >= 3.5 GB (currently 3.2 GB). The change touches no ci file, so the eight ci files above are the relevant check; the real run follows when memory allows.

## Verdict
APPROVED at 0a06b98. The LOW is for a later row (a 300+ character quoted passphrase; widen the context or treat an open quote at the window start as a secret).
