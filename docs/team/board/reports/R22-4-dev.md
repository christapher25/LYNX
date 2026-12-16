# R22-4 dev report (DEV-A, 2026-12-09)
Branch row22/m4-mech-folds, from main 17bdbef. Head **3a72f63**: tests 396f722 first, then the fix 3a72f63.

## Fix
- In the mechanics branch of `run_m4._folds`, keep only the folds whose whole test year lies inside MECH_START..MECH_END. That leaves test years 2021 and 2022, trained on 2020 and 2021.
- The diff against main is 3 added lines in that branch. The real path, vanta/m4.py and m4_inputs.py are unchanged (`git diff --stat main -- vanta scripts` shows only scripts/run_m4.py, +3).

## Tests (tests/test_R22-4_m4_mech_folds.py)
The calendar is business days from 1994-11-03 to 2026-09-30, the real calendar's span. No data file is read.
- **Mechanics folds** (h = 5, 20, 60): the test years are exactly [2021, 2022], and every fold has training rows among the mechanics candidates. Both failed before the fix, when there were folds up to 2025.
- **Real path:** `_folds(mechanics=False)` equals `wf.make_folds` with 4/1/1 and the candidates' first year, and still runs past 2022. This passed before the fix and still passes.
- **Judged window:**
  - Scores start on 2021-01-01, and the first judged week is 52 weeks later, 2021-12-31. That gives 53 judged weeks, so a mechanics cell is not REFUSED for lack of a judged week.
  - Test correction: I first wrote that the first judged week falls in 2022. The rule gives 2021-12-31, and the test now asserts the rule itself.
- **Results:** R22-4 + R22-3: 75 passed. The failing run before the fix is the mutation proof: without the filter, 9 tests fail.

## Not verified here
The mechanics run end to end on real data; it writes under data/, so that run is LEAD's. The tests cover the folds and the judged-window rule that caused the crash.
