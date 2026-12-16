# R24-4 dev report (DEV-A)
Branch row24/rehearsal-year from main 562095f. Tests first (a22fe12), then the code (cd8dfbe).
- `preflight_problems(weeks, sessions, model_year)` runs in `main()` after the weeks are chosen and before `rehearse()`. It returns a reason for (a) any chosen decision week whose year differs from the model year, and (b) a session calendar whose last session is before Jan 1 of the model year. `main()` prints `refused: ...` to stderr (names the year and the cause), writes `rehearsal_report.md` with a step-0 row (`| 0 | preflight (model year) | 2 |`) and the reasons, and returns exit 2. No step runs.
- `--model-year` defaults to the year of the first chosen week; a week list that spans a year end is then refused by (a).
- Calendar source: `provider.sessions()`, which for the real provider is `run_m3.capped_sessions(None)` (the same object m4_training uses). I did not call run_m3 directly, so the fake provider in tests drives the check.
- Tests (tests/test_R24-4_rehearsal_year.py, 9): 2026 weeks with 2027 refused before fit-models, with the year and cause on stderr; step-0 row in the report; 2026 with 2026 proceeds; the default is the weeks' year; the calendar check on its own (weeks in 2027, calendar to 2026); check (a) on its own; weeks spanning a year end; the refusal writes nothing outside its own folder.
- Mutants (restored): (a) removed fails 2; (b) removed fails 2; default kept at 2027 fails 1.
- Disclosed changes to older tests: they relied on the 2027 default with 2026 weeks. tests/test_R24-2_rehearsal.py, test_R24-2_round2.py and test_R24-2_tester.py now use 2026 where they wrote 2027 models or looked for "2027 integrity hash". Nothing else changed in them.
- Process slip: I committed cd8dfbe with free RAM at 3.32 GB, under the 3.5 GB gate.
- Not exercised on real data (LEAD's run). The job list passes `--model-year 2026` explicitly, so it does not depend on the default.
