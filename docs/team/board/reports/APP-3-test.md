APPROVED

Task: APP-3
Role: TESTER
Branch: app/mobile (tested at 4203340, Round 1; first pass on 75cb18b)
Head SHA: 4203340
Tester branch SHA: 6b36e5b (one commit on 4203340: mobile/test/tester-app3.test.ts only, staged by explicit path, `git diff --cached --name-only` checked)
Result: APPROVED
Date: 2026-12-08

## Findings
None.
- Info (stated by the dev, confirmed in the code): React Native's fetch follows redirects even with `redirect: "error"`. The client refuses to show any answer that has `redirected` set or a final URL other than the one requested, so a redirected answer never reaches a screen or the store. On some platforms the token itself may still reach a redirect target.
- Info: not run on any device or emulator. Screens, the secure store, the screen reader, large text, the merged manifest and allowBackup are checked by unit tests, the static scan and config review only. The dev report says the same.

## Commands and results (Node 25.4.0; mobile/ in LYNX_V1-test)
- `npm ci --ignore-scripts` → ok (EBADENGINE warnings only, as the dev reports).
- `npm audit`: 3 moderate, all on one path: minimatch (GHSA-g3hv-75wg-m249, GHSA-c859-jr93-m5j4) at node_modules/minimatch → @expo/fingerprint → expo. The only fix offered is a major downgrade of expo. This is build tooling, not in the app bundle. It matches the dev report, and no `audit fix --force` was run.
- `npx tsc --noEmit -p tsconfig.json` → exit 0, my test file included.
- `node --test "test/**/*.test.ts"`:

| head | result |
|---|---|
| 75cb18b | 132/132 |
| 4203340 | 133/133 |
| 4203340 with my file | 152/152 |

- No Android export by me: LEAD ruled DEV-A's 07:54 run enough (1.5 MB Hermes bundle, 602 modules).
- Invariants: pre-commit hook on 6b36e5b → `841 passed, 1914 warnings in 82.89s`, run at 07:58 with 4 GB free, after DEV-A's commit had finished, and before LEAD's 08:15 limit.
- Address probe (unit level): URL normalises uppercase host, :443, %7E, /a/../b, é, 127.1 and 0x7f.0.0.1 exactly as the client then compares the final URL, so no valid answer is wrongly refused. `http://[::1]`, `http://10.0.2.2.nip.io` and `http://localhost.` are refused.
- Code review: the tab race is guarded by a sequence counter, so an old answer is never shown under another tab. The 503 detail goes through own(). loadSession does not delete when the store cannot be read, but deletes an unusable or no-longer-allowed stored value. Sign-out reports a failed delete to the user.

## Tests added (mobile/test/tester-app3.test.ts, 19) and the mutant each killed
Mutants were applied to a scratch copy (git archive of 75cb18b; lib/ is identical in 4203340), run with `node --test`, and restored. The restored copy gives 19/19.
- m1 `redirected` flag ignored → client: an answer marked redirected is never shown; sign-in: a redirected answer stores nothing and its text has no token
- m2 final URL not compared → client: an answer from another URL is never shown, and a 403 from elsewhere is not "forbidden"
- m3 a blank final URL treated as foreign → client: an empty response URL is accepted (and the trim test)
- m4 an empty `?` or `#` allowed → address: user info, query and fragment refused even when empty
- m5 503 detail matched loosely → sign-in: only exactly "no valid snapshot" signs in
- m6 an unreadable store deletes the session → loadSession: a store that cannot be read returns null and does not delete
- m7 address length off by one → address: 512 characters accepted, 513 refused
- m8 token not trimmed → sign-in: surrounding spaces trimmed, inner spaces refused without a call
- m9 dev-only http check skipped → address: odd local spellings only in a development build; loadSession: a stored http session is deleted in a release build
- Also passing:
  - IPv6 loopback, look-alike hosts and other schemes are refused
  - a normalised base matches the guard
  - the request is GET with Bearer, no-store and redirect error
  - stored JSON with wrong types is deleted
  - an inherited 503 detail gives the generic text
  - numeric strings are not coerced
  - only 401 offers sign-in again
  - the disclaimer is passed through exactly
- The dev's mutation proofs (a1, a2, b, c, d, e) are in APP-3-dev.md. Round 1's static-scan test fails on 75cb18b (dev).

## Flakiness
`node --test "test/**/*.test.ts"` 3 times at 4203340 with my file: `pass 152, fail 0` each time.

## For LEAD
Merge tester/APP-3 (6b36e5b) with the task.
