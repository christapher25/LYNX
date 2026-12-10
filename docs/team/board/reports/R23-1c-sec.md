# R23-1c security review (LEAD)

Head SHA: b820497 (row23/scrub-edges; code 8740a6f plus item 4)
Result: CHANGES (1 MEDIUM, 1 LOW). Items 1 and 2 are good. The timing is good.

## Method
- The branch scrubber (and its register) were copied into the scratchpad and driven directly.
- Four keyed secrets were swept across EVERY offset at each of the three cut points: the message cap (8000), the head edge (4000) and the tail edge (len - 4000). The secrets:
  - a Bearer token whose base64 contains '/' and '=';
  - `password=` with '/' and '=' in the value;
  - an email;
  - a URL with user:pass@.
- Padding always ends in whitespace, so a test artifact (a keyword glued to the padding) cannot cause a word-boundary miss.
- Drivers: scratchpad `r231c/probe.py` and `probe2.py`.

## MEDIUM: the tail edge leaks the rest of a keyed secret
- **Symptom:** when the tail start falls inside `Bearer <token>` or `password=<value>`, part of the secret is logged. Leaking offsets:
  - Bearer: 24 of 54;
  - password=: 17 of 41.
- **Cause:** `_tail` scans forward to the first separator. `/` and `=` are separators and occur INSIDE base64 tokens and values, so the kept tail starts mid-secret. Its keyword (`Bearer`, `password=`) is now outside the kept text, so no pattern matches the rest.
  - The head side does not have this problem: its keyword comes first and stays with the kept prefix, where the pattern still redacts it.
- **First attempt, not enough:** cutting only at whitespace still leaks when the start falls inside the keyword itself (`Bea|rer <token>`). 7 offsets leaked.
- **Fix (verified on a patched copy: 0 leaks over the full sweep, 100k hostile inputs under 2 ms):**
  1. Scrub WITH context, then cut. `window = _scrub(text[max(len(head), start - _CUT_BACK):])`.
  2. Keep the last EXC_HALF characters of the scrubbed window.
  3. If that cut lands mid-run (the character before it is not whitespace), drop the leading non-whitespace run and put `[REDACTED]` in its place.
  4. The TRUNCATED count stays approximate after redaction. Write it as the number of original characters between the head and `start`.
- The keyword and its value are then scrubbed together before any cut is made.
- Tests: the full offset sweep at all three cut points, for Bearer (base64 with / and =), Basic, `password=`, `secret:`, an email, a JWT and a quoted email. Assert that none of the secret's characters (a distinctive marker inside it) appears.
- Mutant: the old forward-to-separator `_tail`.

## LOW: the token-hash guard allows committable paths under data/
- `.gitignore` ignores under data/ only:
  - `/data/**/*token_hashes*`;
  - `/data/raw/*`;
  - `/data/processed/`;
  - `/data/constituents/`.
- `git check-ignore` shows the gap: `data/x/foo.json` is TRACKABLE but passes the guard; `data/x/token_hashes.json`, `data/api_tokens.json` and `data/processed/a.json` are ignored.
- The brief's wording "under data/" was LEAD's imprecision.
- **Fix:** a path inside the repository is allowed only when one of these holds:
  - it is under `data/processed/` or `data/raw/`;
  - it is under `data/` and its file name contains `token_hashes`.
- Tests:
  - the existing cases;
  - `data/x/foo.json` is refused;
  - every ALLOWED sample is confirmed by `git check-ignore` (a test-only subprocess), so the guard and .gitignore cannot drift apart.
- Mutant: "under data/" only.

## Good
- Item 1 (a long local part): no L remains. The lookbehind keeps the scan linear.
- Item 2 (no fragment at the cut): `alice` does not appear; it is redacted at the message cap and at the head edge across all offsets.
- Item 3: the head and tail are each about 4000 characters, and the final line survives.
- Hostile 100k inputs: 0.7 to 0.8 ms per scrub plus scrub_exception.
- Item 4: resolve() handles `..` and symlinks. normcase handles Windows case. The error names the variable only.
- A path outside the repository is allowed. A worktree's linked data/ resolves outside the worktree, so it is allowed there.

## Noted, not a finding of this task
`?token=<value>` in a URL query is not a scrubbed shape, even without any cut. Raise it with R23-2, when the scrubber is installed and the API's real log shapes are known.

## Added from TESTER's interim findings (same round)
- LOW: a quoted KV value cut inside its quotes leaks the later words. Fix: scrub with lookahead context, then cut at the head and at the message cap (mirroring the tail). The KV patterns also accept an unterminated quoted value to the end of the input (fails closed).
- Test gap: `_patch` using scrub instead of scrub_exception survives. Add an end-to-end loguru exception test.

## Security round head 0a06b98: CLEAR
- My sweeps were re-run against 0a06b98 (scratchpad r231c/probe.py, probe2.py, probe3.py). Every offset at all three cut points, for:
  - Bearer with base64 containing / and =; Basic; `password=` with / and =; `password="multi word"`; `secret: 'a b c'`;
  - a quoted email, a JWT, and `Authorization: Bearer`.
  - Result: **0 leaks**. Uncut controls are all redacted.
- Hostile 100k inputs take 2.8 to 4.9 ms (the rehearsal job was starting on the same CPU). The limit is 50 ms.
- The guard allows only data/processed/, data/raw/, or data/ with a token_hashes name. These match .gitignore (core.ignorecase covers the normcased name). The error names the variable only.
- DEV-A's residual INFO is accepted: a quoted value opening more than 300 characters before the tail edge can leave its later words. Accepted because the uncut text redacts it whole, and the case needs a quoted value longer than 300 characters straddling a 4000-char edge.
- Nit: one blank line was removed before `_api_allowed_origins` (PEP 8). Not blocking.

## TESTER APPROVED 0a06b98: residuals accepted (LEAD)
- LOW (TESTER): a quoted value longer than 300 characters, with the tail starting deep inside it, leaks words (the context is 300 characters). This is the same residual as DEV-A's INFO, accepted for now. Revisit in R23-2 with the API's real log shapes: wider context, or an open quote at the window start treated as a secret.
- INFO (TESTER): the guard accepts `data/raw/DATA_NOTES.md`, the one TRACKED file under data/raw/. A tracked file is not protected by .gitignore. Pointing the token-hash path at an existing repo document is a deliberate misconfiguration, not an accident path. R23-2 (when the API writes the file) should also refuse a path git tracks.
- INFO (TESTER): the TRUNCATED count is approximate after redaction. Cosmetic.
