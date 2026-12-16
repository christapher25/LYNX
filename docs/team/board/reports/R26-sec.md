# R26 security review (LEAD)

Head SHA: 23f3801 (row26/daily-refresh; tests first in 9462b82)
Result: **CHANGES** (1 MEDIUM, 1 LOW, 2 INFO)

## Good
- The daily path reuses rdr.STEPS, downstream_commands, _run_downstream (checkpoint, guard always re-run) and the manifest checks; nothing is copied. The weekly behaviour is unchanged apart from the shared lock and the state file, and its tests pass unchanged.
- A missing file for a session fails as "not yet published", whatever the manifest says. A year without a usable list refuses with exit 2; it never guesses.
- Lock: O_EXCL with the owner's pid; a heartbeat touch at every step; a stale lock is broken only when its owner is dead or the lock is untouched beyond the step timeout, and the break is logged. Release removes only our own pid's lock.
- Notice:
  - it is inserted under the first line, with a marker pair, and written atomically;
  - "resolved" is appended inside the block and nothing is removed;
  - log lines are scrubbed: URL credentials, secret query values, and the values of sensitive env variables, which config's load_dotenv puts into os.environ;
  - no default path, and the fallback is logs/.
- Tests redirect the lock, state and checkpoint to temp folders (conftest plus the CHECKPOINT_PATH patch), so no test writes the real data/processed.
- The command line passes the day and the symbols as argv lists; no shell.

## MEDIUM 1: an unexpected exception writes no notice and leaves in_progress set
- **Where:** `_run_daily` catches only KeyboardInterrupt, `fl.Refused`, child exit codes and timeouts.
- **Failure:** any other exception (a corrupt announcement parquet in `ca_symbols`, an OSError in `_has_file` or in the state write, a KeyError in rdr) escapes main. The traceback goes to the log, but:
  - OWNER.md gets no notice, against the owner's requirement;
  - `last_failure` is not written;
  - `in_progress` stays set.
- **Fix:** in main, `except Exception` → `logger.exception(...)`, then `_fail(day, <the in_progress step or 'crash'>, 1, tail, final)`. The notice holds only the scrubbed tail lines, never the raw traceback text.
- **Test:** `ca_symbols` raises, and the notice and `last_failure` are written. Mutant: no catch.

## LOW 2: the daily and weekly runs share one checkpoint file
- **Where:** both use `CHECKPOINT_PATH` with different keys.
- **Failure:** a weekly run that fails on Sunday and is then followed by Monday's daily run loses its checkpoint, so its rerun redoes every downstream step. That costs time only, never correctness.
- **Fix:** the daily run uses its own file, `data_refresh_daily_checkpoint.json`, through a path argument to `_read_checkpoint`/`_write_checkpoint` (or a key-indexed map in one file).
- **Test:** a weekly checkpoint survives a daily run.

## INFO 3: a lost update in OWNER.md is possible
LEAD also rewrites OWNER.md, read-modify-write. A notice landing in the same second as a LEAD edit could be lost, or could undo the edit. Accepted. LEAD re-reads OWNER.md immediately before every edit, and the notice is also in the state file and the log.

## INFO 4: the subject list is for the owner
The proposed CA_CATEGORIES:
- Dividend, Record Date, Revised Record date, Bonus, Stock split, Rights Issue, Demerger, Scheme of Arrangement, Amalgamation/Merger;
- buybacks excluded;
- no text filter.

They go to the owner with the rest of the report. Dividend rows only cost refresh time if adjust_prices ignores dividends; they cannot cause harm.

## Security round 2, head 56a4639: CLEAR
- MEDIUM 1 is fixed. main catches any other exception and logs the type plus a scrubbed message cut to 300 characters, with no traceback text. Then `_fail` writes the notice and `last_failure` and clears `in_progress`; the lock is released in `finally`. Tested with a raise in `ca_symbols` and an OSError in `_has_file`.
- LOW 2 is fixed. The daily run has its own checkpoint, `data_refresh_daily_checkpoint.json`, in the state folder. The weekly default is unchanged. Tested: a weekly checkpoint survives a daily run.
- Also added: scrub now redacts a bare `token=` / `password=` style key=value anywhere in a line.
- Residual, accepted: if `_fail` itself cannot write the state file (disk error) inside the crash handler, that error propagates. The log still has the crash line.
- Merge waits for the owner's two answers (OWNER item Y: the ten ingesters, and CA_CATEGORIES).

## Security round 3, head 4aca03b (based on tester/R26 1384e33): CLEAR
- scrub covers more shapes:
  - an empty URL user (the shape of config.REDIS_URL);
  - user:pw@host;
  - Bearer and Basic tokens;
  - name=value and JSON pairs whose name contains a secret word;
  - plus the R23-1c personal-data scrubber when the API package imports. On an ImportError it falls back to the standalone rules, as in CI with base.txt only.
  - The env-value pass is kept.
- A non-UTF-8 OWNER.md is never rewritten. The notice goes to logs/; last_failure keeps the real step; resolve skips the file.
- CATEGORY is stripped; TICKER matches CA file names case-insensitively, and the file's own spelling is passed on.
- The notice-write failure now logs only the exception type.

## Correction to round 3 (LEAD): TESTER found a ReDoS that I missed
- Round 3's "CLEAR" missed that `_NAMED_SECRET` (and `_BARE_CRED`) are quadratic: an unbounded `[\w.-]*` name prefix is retried at every start position. TESTER measured scrub("a"*5000) at ~2 s and extrapolates ~35 s at 20k characters.
- It runs on the failure path with the lock held, so a long unbroken word in a child's output stalls the notice, and the 22:30 retry exits "already running".
- Lesson: I did not time the new regexes against hostile input, although R23-1c's review did exactly that. From now on every new regex on a log or input path gets a 100k-character hostile timing check in my review.
- Round 4 asked of DEV-A:
  - bound the prefixes with a lookbehind;
  - cap each line at 2000 characters before the regexes run;
  - a 100k-character timing test under 50 ms;
  - catch Exception around the API scrubber import;
  - Bearer/Basic only on a token-like value of 16 or more characters;
  - resolve the day's block in both files.

## Security round 4, head 2d7dc50 (based on tester/R26r3 0b81172): CLEAR
- My own hostile timing check (scratchpad r26_timing.py, 14 shapes of 100k characters):
  - shapes: a*, a-a-, a.a., tokentoken, a:a:, a Bearer run, a URL run, x=token=, password= repeated, an open quote, a@a@, "token " repeated, mixed, secret_ repeated;
  - **worst 25.0 ms** (a*), most under 2 ms; limit 50 ms;
  - every output is capped at about 2005 characters.
- Controls: redis://:pw@host, PGPASSWORD= and "Authorization: Bearer <32 chars>" are redacted; "basic checks passed" stays readable.
- The API scrubber import and the call are in `except Exception`. resolve_notice resolves both files.
- DEV-A's surviving mutant (an unbounded prefix with the cap still on) is equivalent: the 2000-character cap alone bounds the work. Both defences are kept.

## Correction to round 4 (LEAD): two leaks TESTER found that I missed
- Cut before scrub: the 2000-character cap I asked for in round 4 runs BEFORE the patterns, so a secret straddling the cut loses its keyword or shape, and its first part leaks. This is exactly the R23-1c lesson (scrub with context, then cut). I asked for "cap first" myself, so the cause is my instruction.
- A NUL placeholder in the Bearer/Basic set-aside: a literal \x00N\x00 in the input breaks the restore, and the new `except Exception` then returns the line without the personal scrub. That is fail-open.
- Round 5 asked of DEV-A:
  - a 100k work bound that drops the partial run;
  - scrub the whole line;
  - cut at 2000 and drop the partial run;
  - escape \x00, with no in-band placeholders;
  - fail closed with "[line withheld: scrub failed]".
- Lesson, added to my review checklist: every scrubber change is checked for (a) hostile timing, (b) secrets straddling every cut point, and (c) fail-closed on internal error.

## Security round 5, head 66fb3e1 (based on tester/R26r4 d67b9be): CLEAR
My three-part scrubber checklist, scratchpad r26_probe5.py:
- (a) **Timing**, 19 hostile shapes of about 100k characters, 3 runs each.
  - Two shapes come near the limit: "basic " words (27-50 ms, varying with machine load) and "a-" plus a trailing "://x@" (19-44 ms). All other shapes are under 13 ms.
  - Both scale linearly: 12.5k, 25k, 50k, 100k and 400k characters give about 8, 7, 14, 27 and 29 ms. The flat top is the 100k work bound.
  - So there is no quadratic, and the work is bounded. My single 58 ms first sample was taken under load. Accepted: the 50 ms figure is an engineering target, and the hazard was a hang, which is gone.
- (b) **Straddle**, 502 lines: env value, URL credential, email, Bearer, client_secret= and redis://:pw@, swept across every offset at the 2000 cut and the 100000 bound. **0 leaks.**
- (c) **Fail-closed**: a fault injected into the named-secret pass returns "[line withheld: scrub failed]". The NUL line gives `\x005\x00 [REDACTED]`. An ordinary log line, including "basic checks passed", is unchanged.

## TESTER APPROVED 66fb3e1 (tester/R26r5 1742c39); residual accepted (LEAD)
- LOW (TESTER, older than this round): a URL credential survives when a word character is glued onto the scheme (`at_postgresql://u:pw@h`), or when the scheme is over 32 characters. Values in the environment are still caught by the env rule. Carried to R23-2, where the two scrubbers are unified: use the lookbehind `(?<![A-Za-z0-9+.-])` instead of `\b`.
- Scratch merge of tester/R26r5 onto main bc49dfd: ci_equivalent PASS (881 passed, 8 skipped, 889 collected; min 875; 9 allowance entries); tree 9340c66.
- **Merge is held for the owner's answers to OWNER item Y** (the ten ingesters; CA_CATEGORIES).
