APPROVED (the HIGH is fixed; remaining items are INFO and go-live preconditions)

# R24-1 test report, round 4 (TESTER, 2026-12-10)
Head **f5a682a** on row24/forward-log (round 4: tests 0701412, code f5a682a). Replaces the round 2 and 3 report.
Tester branch **tester/R24-1 at 1113243** (merge of f5a682a), nothing pushed. Synthetic data and tmp dirs only; no real data; the real trainer was not run. Free RAM 6.4 GB.

## Suites at the head
| Suite | Result |
|---|---|
| test_R24-1_tester (mine), forward_log, cli, code_guard, round2, round3, round4, single files, 3 passes | all passed every pass: 76 / 41 / 16 / 15 / 21 / 6 / 19 |
| tests/invariants (pre-commit on 1113243) | 841 passed |

## The HIGH, rerun with the real code path
- **Round 3's finding:** the real calendar is the days of the bhavcopy files on disk, so it never holds the next session before the deadline.
- **Round 4's fix:** `M4Provider.sessions(upto)` adds, after the newest file, every weekday through `upto` that is not in that year's committed list, plus its special sessions; decide asks for T + 14 days; a missing, malformed or unfilled list refuses.
- **My rerun:** a tmp bhavcopy folder through Friday 2027-01-08, read with the real `trading_sessions` (patched into `M4Provider` only to point at the tmp folder), plus a filled tmp holiday list (the real `config.nse_holidays_path` patched the same way):
  - decide on Sunday 2027-01-10 writes the decision for 2027-01-08 (`test_the_real_provider_calendar_with_a_filled_list_lets_decide_run_on_the_weekend_and_before_monday_9`);
  - the files-only calendar still ends on Friday (unchanged, needed for every data step).
- **With the committed 2027 template** (source "TO FILL", no holidays): decide refuses with "TO FILL", writes nothing, and writes no MISSED block, on Sunday and also after the deadline (Tuesday 09:30). `go-live` through the same `sessions(upto=...)` path refuses the same way.

## Round 3's LOWs
- **Pending decision before the next decide:** FIXED (`require_clean` settles first). My test now moves the first week's file back to pending/, runs the next decide, and finds the file promoted and the chain clean with no warnings.
- **Go-live ceiling:** FIXED. 61 days ahead (and 2072) refused with nothing written; exactly 60 days ahead allowed.

## What I attacked (76 tests in my file)
Holiday list: TO FILL in two spellings, a blank source, a year that differs from the file's name, an invalid date, a holiday outside the year, a special session outside the year, `holidays` as a string, a `None` entry, a missing file, a non-object file, broken JSON (all refused); a listed holiday moves the next session and the deadline (decide on time at Tuesday 08:59:59); a special Saturday session becomes the week's last session; no list is read when the files already reach `upto`; a data-file day is never overridden by a list. Everything from rounds 1 to 3 still passes.

## Mutants (scratch copy of f5a682a plus my file; each fails a named test)
| Mutant | Killed by |
|---|---|
| q1 listed holidays still count as sessions | the listed-holiday test |
| q2 special sessions dropped | the same test |
| q3 TO FILL accepted | the template test and the malformed-list cases (4 fail) |
| q4 pending area not settled first | the pending-settled test |
| q5 go-live ceiling off | the 60-day test |
| q6 a date outside the list's year accepted | the malformed-list cases (2 fail) |
| q7 the extension loads only its first year | the year-crossing test |
After the restore: 76 passed. Earlier mutants (y1 to y8, z1 to z7) are in the earlier rounds and their tests still pass.

## Notes for go-live (INFO, no code change asked)
1. **The 2027 list is a template; decide and go-live refuse until it is filled** from NSE's official circular (source, holidays, special sessions). A wrong entry cannot be detected by the code: a holiday missing from the list sets the deadline a day early and the resulting MISSED block is permanent (`test_INFO_a_holiday_missing_from_the_list...`). Fill it from the circular and have a second person check it against the NSE page.
2. **Other years' lists are needed too.** The extension reaches T + 14 days: from 2027-12-18 on decide needs `nse_holidays_2028.json`, and a go-live recorded in December 2026 while the files end in December 2026 needs `nse_holidays_2026.json` (not committed). Both fail closed (`test_INFO_the_last_decision_weeks_of_a_year...`). Record go-live once the files reach 2027-01-01, or add the 2026 list.
3. From round 1 and unchanged: CodeGuard watches all of scripts/ (commit the job list before the first scheduled run); a rollback to a block at or after the last committed head is undetectable by design; a clock set back lets a late block in.

## Not verified
M4Provider's data side and m4_training on real data, and whether `outcomes()` gives the same rows as M4's builder: a mechanics rehearsal at go time.
