APPROVED at 56a4639 (R26 daily data update); no CHANGES. 2 LOW and 4 INFO, all pinned.

# R26 test and verify report (TESTER, 2026-12-10)
Head **56a4639** on row26/daily-refresh. Tester branch **tester/R26** (that head plus tests/test_R26_tester.py, 90 tests), nothing pushed. Temp folders and fakes only: no real data/processed, no real OWNER.md, no ingest, no subprocess.

## What I tried to break, and the result
- **The day.** A committed special Saturday session runs; a plain weekend and a holiday skip with exit 0; the first day of a year without a list is refused (exit 2, nothing runs) even though the year before has one; a garbage list and a "TO FILL" list refuse. A refused day is never recorded as complete; a holiday is.
- **The late file.** For each of the nine dated ingesters, both "no file, manifest says `holiday`" (a 404) and "manifest says `empty`" fail with "not yet published", and the notice says "will retry at 22:30". nsdl_fpi keeps its monthly/lag rule (a warning, by the brief). The 22:30 retry with `--final-attempt` reruns only the failed step (earlier ones are checkpointed), succeeds, adds one "resolved 22:30" and a third run says "already complete" and runs nothing. A `failed` manifest record fails even with a file present. A failure changes no file that existed before.
- **Atomic writes.** A kill (an exception from `os.replace`) leaves the old file intact and the temp file complete; the next write replaces it and consumes the temp. A failure while writing the notice leaves OWNER.md byte for byte as it was.
- **Resume.** A failed downstream step: the rerun skips every ingester and every completed downstream step, starts at the failed one and ends with the guard. With the state file lost and everything checkpointed, only the guard runs. A checkpoint of another day is ignored. A weekly checkpoint file is byte-identical after a daily run. A corrupt, empty or wrong-shaped state or checkpoint file never crashes the run.
- **The OWNER.md notice.** For LF, CRLF, no trailing newline, a file with only a first line (LF and CRLF), a BOM and non-ASCII text: the first line is unchanged, the block sits directly under it, every other line is kept, no bare LF enters a CRLF file, and "resolved" is added once inside the block with nothing removed. Two failures of one day stack, and a success resolves the newest block only. A success for another day resolves nothing. An unset or missing owner file writes `logs/data_refresh_daily_FAILED.md` and leaves OWNER.md alone. At most five log lines appear. Secrets: URL credentials, `token=`, `password=`, `apikey=`, and the value of any sensitive environment variable (POSTGRES_PASSWORD, NEO4J_PASSWORD, `LYNX_*`) are removed, also from a failing step's output and from a crash message.
- **The lock.** A live owner inside the timeout: exit 0 and the lock is kept (also one 2 h minus 60 s old). A dead pid, a live pid older than 3 h and an old unreadable lock are broken and the run proceeds; a fresh unreadable lock (under 5 s) is respected. The lock is released after success, failure and a crash. `release` never removes a lock another process took. A second acquire in the same process is refused.
- **ca_symbols.** All nine categories match, case-insensitively. Buyback, other categories and a NaN category do not. The published-date filter is by calendar day at both edges (00:00:00 and 23:59:59 in, the neighbours out) and also filters a range chunk wider than the day. A symbol without a corporate-actions file is reported and not passed; blank and missing tickers are dropped; `M&M` and `BAJAJ-AUTO` work; results are distinct and sorted. No chunk or an empty chunk gives nothing. The command is one argv list: `--refresh-from D --symbols INFY TCS`. A chunk without the CATEGORY column is a failure with a notice, not a silent skip.
- **Command lines.** Nine ingesters get `--start D --end D`; fii_dii gets none; nsdl_fpi its month start; none gets `--weekends`.
- **Weekly unchanged.** The existing weekly test files (`test_run_data_refresh.py`, `test_audit_corp_action_refresh.py`) are untouched by the diff (only `tests/conftest.py` and DEV-A's new file were added to tests/) and pass.

## Findings (none blocks)
- **LOW 1: `scrub` misses secrets that are not in the environment and not in its short list of names.** `client_secret=x`, `AWS_SECRET_ACCESS_KEY=x`, `PGPASSWORD=x` (the name must follow a separator), `Authorization: Bearer x`, a JSON `"password": "x"`, `user:x@host` and, importantly, `redis://:x@host` (an EMPTY user name, the exact shape of `config.REDIS_URL`) are left in the notice. In practice the environment-value rule catches values that really are in the environment (REDIS_PASSWORD, POSTGRES_PASSWORD...), so a leak needs a child printing a secret the daily run does not hold. Cheap fix: allow an empty user in the URL pattern and allow any `[A-Za-z_]*` prefix before the key names. Pinned.
- **LOW 2: a non-UTF-8 OWNER.md turns a failure into a crash and loses the real step.** `write_notice` decodes strictly; `_fail` catches OSError only. The step failure's own notice raises; the crash handler then tries again and raises the same error out of `main` (the lock is released; the state file says step `crash` instead of the real step). Fix: `errors="surrogateescape"` or fall back to logs/. Pinned.
- **INFO 3: a lock whose pid is not a number** (`{"pid": "x"}`) makes `pid_alive` raise a TypeError out of `acquire`. Only a hand edit can write one. A lock with a `null` pid is broken at once (valid JSON, no owner). Pinned.
- **INFO 4: a range chunk that already covers D is taken as present** (announcements): no child run, so announcements published after the earlier chunk wait for the weekly scan. DEV-A's report says the same; pinned.
- **INFO 5: the category match is exact apart from case:** a padded ` Dividend ` is missed, and a lower-case ticker does not match its corporate-actions file (it is reported as "no file", left to the weekly scan). Pinned.
- **INFO 6: `empty` and a missing file are redundant checks** (DEV-A said so). I confirm: with the `empty` check removed, my missing-file tests still fail the step.

## Suites (3 passes)
test_R26_tester (90) + test_R26_daily_refresh (36) + test_run_data_refresh + test_audit_corp_action_refresh: 306 passed, each pass. Invariants ran in the pre-commit hook of my commit (4.1 GB free).

## Mutants (scratch copy of 56a4639 + my file; each killed by a named test)
notice replaces the file; CRLF lost; resolve any day; stale lock ignored; shared checkpoint; scrub without environment values; case-sensitive category; no published-date filter; tail of 50 lines; fii_dii given a range; `--weekends` added; lock never released. Holiday list ignored and already-complete check removed: killed by DEV-A's tests (mine are not aimed at them). `empty` accepted: killed (redundantly) by the missing-file check, as DEV-A noted.

## Not tested
No real ingest, no real wall time (LEAD measures it), no Windows task. The real downstream steps run in full (as DEV-A says); only fakes here.

## Verdict
APPROVED at 56a4639. LOW 1 and LOW 2 are worth a small follow-up; neither blocks the merge.


---
# Round 3 (head 4aca03b, TESTER, 2026-12-10): CHANGES REQUIRED (one item); the rest is fixed
Tester branch **tester/R26r3** (4aca03b plus my round-3 tests). Replaces the verdict above for 4aca03b.

## Fixed, confirmed
- **LOW 1 (scrub shapes):** `client_secret=`, `AWS_SECRET_ACCESS_KEY=`, `PGPASSWORD=`, `db_password=`, a Bearer header, JSON `"password"`, `user:pw@host` and `redis://:pw@host` are all cleaned from the text itself (my pins are now real tests). Idempotent. With `api.privacy.scrubber` importing, emails, payment ids and card numbers go too; with it blocked (`ImportError`) the standalone rules still run.
- **LOW 2 (non-UTF-8 OWNER.md):** cp1252, UTF-16 and "valid except the last line" owner files stay byte-identical through failure, final attempt and success; the notice goes to `logs/data_refresh_daily_FAILED.md` with the real step; "resolved" is added there. A corrupt fallback file does not crash the run.
- **INFO 5:** ` Dividend `, tabs and NBSP in CATEGORY match; ticker case and spaces dedupe to the corporate-actions file's own spelling; NaN, None and number categories never match.
- Ordinary lines stay readable (exit codes, URLs with a plain query, dates, paths, `KeyError`, host and port, "Read timed out", `M&M`).

## CHANGES REQUIRED: the new `_NAMED_SECRET` regex is quadratic
`scrub("a" * 5000)` takes about 2 s (1000 chars 0.08 s, 2000 0.32 s, 4000 1.4 s; 20000 would be about 35 s); runs of `a-a-a-`, `a.a.a.` and `tokentoken...` are as slow or worse. The cause is the name prefix `[\w.-]*` in front of the secret word, retried at every start position. The old scrub was linear and the API scrubber is (0.003 s for the same line).
**Why it matters:** the notice runs `scrub` on the last five log lines INSIDE the daily run, with the lock held. A child that prints one long unbroken word (a hex or base64 dump, a long id, a minified blob) hangs the failure path; the 22:30 retry then sees a live lock and exits 0 "already running", so nothing is retried and no notice appears until someone kills the process. (Round 5 of R23-1c asked for linear time on the same grounds.)
**Fix:** bound the prefix, e.g. `[\w.-]{0,64}` (and keep `(?<![\w.-])` or an equivalent so it cannot restart inside a longer word), or find the secret word first and look back a bounded distance; keep `_BARE_CRED`'s `[\w.-]+` bounded too (it was fast in my runs, but bound it anyway). Two strict xfail tests (`test_the_scrub_is_linear_enough_...`) flip to passing when this is fixed; remove the xfail then.

## INFO (pinned, safe direction)
- Over-redaction: `Basic`/`Bearer` take ANY next word ("basic checks passed" becomes "basic [REDACTED] passed"); a `tokens: 12` value is removed; the API scrubber's phone rule removes any 10-digit number (a byte count). Fail safe; the notice reads worse.
- An `api.privacy.scrubber` import that raises something other than `ImportError` (a broken dependency, a config error at import) escapes `scrub`, `_fail` and the crash handler: no notice, the exception leaves `main` (the lock is released). Catch `Exception` around the import.
- `resolve_notice` stops at the first file with an unresolved block of the day, so after the owner file is fixed an older block in `logs/` stays unresolved.

## Suites and mutants
tests/test_R26_tester.py: 122 passed, 2 xfailed (the linear-time pair). Mutants killed: case-sensitive ticker match; no UnicodeDecodeError guard; empty URL user not matched; API scrubber not called; category not stripped; name=value rule off.

## Verdict for 4aca03b
**CHANGES REQUIRED**: bound the `_NAMED_SECRET` name prefix so the scrub is linear. Everything else in the round is fixed and verified.


---
# Round 4 (head 2d7dc50, TESTER, 2026-12-10): CHANGES REQUIRED (2 leaks)
Tester branch **tester/R26r4** (2d7dc50 plus my round-4 tests). Replaces the round 3 verdict for 2d7dc50.

## Fixed, confirmed
- **Linear time:** 18 shapes of 100,000 characters (word runs, `a-`, `a.`, `token`, `token=`, `u:p@`, `://`, `bearer`, long Bearer value, long JSON value, quotes, `secret-`, `@`, emails, digits, spaces, mixed) take 0.017 s at the worst each; the strict xfails of round 3 pass.
- **`except Exception` around the API scrubber:** a scrubber import that raises `RuntimeError` leaves the standalone scrub, the notice is written, no crash.
- **Bearer/Basic:** "basic checks passed" and "Basic sanity: 12 ok" stay; a 16+ character token and a base64 Basic value are redacted. A 15-character token is left (INFO: the 16 boundary is by design).
- **resolve_notice:** "resolved" lands in both the owner file and the fallback after a fixed owner file, and once only when both targets are the same file.

## CHANGES REQUIRED
**1. A secret that straddles the 2000-character cut leaves its first part in the notice.** The cut comes first (`line[:2000] + "[cut]"`), then the patterns run on what is left, so a secret cut in the middle no longer matches its pattern:
- an environment secret value cut mid-way: `... EnvSecretValue1[cut]` (15 of 19 characters of POSTGRES_PASSWORD);
- a URL credential cut before the `@`: `postgresql://usr:Sup3rSe[cut]` (user and the start of the password);
- an email cut in the middle: `asha.rao@examp[cut]` (the API scrubber needs the whole address).
(Name=value and `client_secret=` at the edge were fine; a Bearer value was caught by the `Authorization:` rule.)
**Fix:** scrub first, then cut (the patterns are linear now, so a 100k line costs 20 ms), or cut at the last whitespace before the cap and drop the partial word. Scrubbing first is safest. Three strict xfail tests (`test_a_secret_straddling_the_line_cut_...`) pass once fixed.
**2. A literal NUL-digit-NUL in the log text switches off the personal scrub.** The Bearer/Basic placeholder is `\x00N\x00`. If the line already contains `\x005\x00`, the restore step looks up `held[5]`, raises `IndexError`, and the new `except Exception` returns the line WITHOUT the API scrubber: `scrub("\x005\x00 asha@example.com")` gives the email back. Child output that carries NUL bytes (a binary response body in an error line) can do this by accident. **Fix:** remove or escape `\x00` in the input first, or pick the placeholder from a character class the input cannot hold, or, on any failure, still run the API scrubber on the line. One strict xfail.

## Suites
tests/test_R26_tester.py: 151 passed, 4 xfailed (three straddle cases, one NUL); with DEV-A's file: 183 passed before my additions. Mutants for this round were not needed: the tests that fail on the leaks are the mutants (all four xfails flip when fixed).

## Verdict for 2d7dc50
**CHANGES REQUIRED**: (1) scrub before the cut, (2) make the placeholder restore unable to disable the personal scrub.


---
# Round 5 (head 66fb3e1, TESTER, 2026-12-10): APPROVED at 66fb3e1
Tester branch **tester/R26r5** (66fb3e1 plus my round-5 tests), nothing pushed.

## Confirmed
- **Both round-4 leaks are closed.** For eight secret kinds (environment value, URL credential, empty-user URL, email, Bearer token, `client_secret=`, card, payment id), at every offset from 1940 to 2008 and with both spaced and unbroken padding, no 7-character fragment of the secret is left, and the output never exceeds the cap plus `[cut]`. A passphrase with spaces that straddles the cut is removed whole (the partial-run rule cannot do that; only scrubbing first does, and the cut-before-scrub mutant is killed by this test).
- **NUL:** `\x005\x00 asha@example.com basic usage \x00` gives the escaped text, no NUL, the email removed, "basic usage" kept.
- **Fail closed:** an exception inside `_scrub_line`, an API scrubber that raises (it would echo the line), and non-string input (`None`, `123`) all return `[line withheld: scrub failed]`; the notice shows that text and not the secret.
- **Prefilters:** I compared `scrub` with the five patterns applied to every line unconditionally, on 80,000 random lines built from secret words (mixed case, the Kelvin sign, dotted capital I, long s), delimiters, quotes, tabs and NBSP: 0 differences. A parametrized set (16 shapes: `TOKEN=`, `Token:`, `X-API_KEY:`, `'secret':`, `"credential":`, `?auth=`, `&apikey=`, Kelvin-sign names, and so on) is cleaned. A 4,000-line version of the differential is in the suite.
- **Timing:** 13 shapes of 100,000 characters (including `basic ` repeated, `a-` plus `://x@` repeated, NULs, a 100k scheme) together under 3 s (11 ms for the worst alone).
- URL credentials in `postgres`, `POSTGRES`, `a+b.c-d`, `https`, `ftp`, empty-user and percent-encoded forms, and `dsn`-glued or parenthesised, are cleaned.

## LOW (pinned; not new in this round, not blocking)
A URL credential is left when a word character glues onto the scheme (`at_postgresql://u:pw@h`, because `_` is a word character and the URL rule needs a word boundary; the old pattern had the same start) or when the scheme is over 32 characters. A value that is in the environment is still removed by the environment rule. A cheap fix, if wanted: start the scheme with `(?<![A-Za-z0-9+.-])` instead of `\b`.

## Suites and mutants
tests/test_R26_tester.py + DEV-A's file: 246 passed, 3 passes, then 208 in mine alone. Mutants killed: scrub after the cut (the spaced-passphrase test), fail-open, Bearer prefilter without `basic`, secret-word prefilter cut short, partial run not dropped.

## Verdict
**APPROVED at 66fb3e1.** One LOW (glued scheme) left as an optional follow-up.


---
# Round 6: the owner's rule (head 47199e8, TESTER, 2026-12-10): APPROVED at 47199e8
Tester branch **tester/R26r6** (47199e8 plus my tests), nothing pushed. Only `git diff 1742c39 47199e8` re-checked.

## Confirmed
- **The 12 terms are exactly the owner's** (a test pins the list). Each term triggers from CATEGORY alone and from TEXT alone, as a whole phrase, in upper, title and mixed case, inside a sentence and glued inside a longer word (substring, as ruled): 12 terms x 2 fields x 5 shapes.
- **"Dividend" alone no longer triggers** (a dividend row with a record date in its text does).
- **Buyback veto:** `buyback`, `Buy-Back`, `BUY BACK`, `Buy  Back`, tab-separated, "Public Announcement - Buyback of Shares", "Closure of Buy Back", in CATEGORY or in TEXT, with the triggering term in either field: the row never triggers (28 combinations). A buyback row does not block another row of the same symbol.
- **Normalisation:** full-width `BONUS` matches (NFKC); runs of spaces, tabs, NBSP, EM SPACE and newlines collapse (`record    date`, `Rights<NBSP>Issue`); a full-width BUYBACK still vetoes; `recorddate` and `record-date` do not match.
- **Non-text values** (None, NaN, `pd.NA`, 0, 123, 1.5, True, bytes, list, dict, tuple, an object) count as empty in either field, never crash, and a text value in the other field still decides; per-cell NaN and None in a parquet chunk are ignored cell by cell.
- **Columns:** a chunk without TEXT works on CATEGORY; a chunk without CATEGORY (or without PUBLISHED_DATE) raises `KeyError`, which becomes a failed run (exit 1, notice, `failed step: corporate_actions`, `last_failure` set), never a silent skip.
- Text-only hits respect the published-day filter and the ticker rules (case, spaces, blank).
- **Speed:** 3,000 rows of about 12 KB text each: well under the 10 s bound.
- **My updated Dividend -> Record Date tests still test their purpose** (case-insensitive file match, ticker dedupe, date edges, the argv command, stray spaces in CATEGORY).

## INFO (pinned; matter only for coverage, the Sunday scan is the safety net)
- **Only the hyphen spelling `sub-division` matches.** `Sub Division`, `Subdivision`, and the Unicode hyphens (NFKC turns U+2011 into U+2010, not `-`) do not; a split announced that way triggers only if it also says `split` or `record date`. If the owner wants them, add `subdivision` and `sub division` to the terms (or map U+2010..U+2015 to `-` in `_norm`).
- **The same applies to the veto:** `buy\u2011back`, `buy\u2010back` or `buy\u2013back` is not recognised as a buyback, so such a row that also holds a term triggers.
- A dividend announcement that mentions a buyback anywhere in its text never triggers (the owner's rule); the Sunday scan covers it.

## Suites and mutants
tests/test_R26_tester.py + DEV-A's: 388 passed, 3 passes. Mutants, each killed by a named test: buyback checked only in TEXT; only in CATEGORY; TEXT ignored; CATEGORY ignored; "dividend" added to the terms; a term dropped; no NFKC; no whitespace collapse; a missing CATEGORY column silently accepted; non-text values turned into text.

## Verdict
**APPROVED at 47199e8.**
