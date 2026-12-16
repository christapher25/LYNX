Task: R24-6
Role: DEV-A
Branch: row24/fit-from-holiday-list (from main 73f7aa4)
Head SHA: 06fe7e3
Result: READY
Date: 2026-12-15

R26d is also READY (round 3, 4ec82c4) and waiting for review; I started R24-6 from a clean tree while it waits.

## What changed
- scripts/run_forward_log.py `m4_training`: if the bhavcopy sessions reach year Y (`sessions[-1] >= first`, the test is unchanged) the code path is exactly as before (source "bhavcopy"). Otherwise `boundaries_from_holiday_list(sessions, Y)`: `fl.extend_calendar(sessions, Y-01-31, config.nse_holidays_path)` (the function `decide` uses; a missing, TO FILL, malformed or wrong-year list is Refused by it and the message names the list file), and ONLY the first Y session of the extension is used, as the year boundary in `starts`. The two earlier boundaries (Y-5, Y-1) always come from the bhavcopy sessions; bhavcopy ending before Y-1 is Refused.
- The purge counts its embargo in the extended calendar (it must contain test_start, else `purge_training_rows` raises). Because the extension only adds sessions after the last bhavcopy session, the sessions before the boundary are the same as in the files-reach-Y case, so the purge cutoff is identical (the equivalence test proves it). Fold test_end is `max(sessions[-1], starts[2])`; unchanged when the files reach Y.
- `assert_before_boundary`: in the list case the training panel must hold no decision date at or after the boundary (Refused otherwise); true by construction.
- vanta/forward_log.py `ModelStore.fit(..., provenance=None)`: the manifest gets `year_boundary_source` ("bhavcopy" | "holiday_list") and `year_boundary_list_sha256` (None for bhavcopy). `main` passes `trainer.provenance`; a test-injected trainer has none, so existing manifests are byte-for-byte as before.

## Tests (tests/test_R24-6_fit_from_holiday_list.py, 15)
Synthetic M4 tables (fake candidates, labels, features, impact) and a deterministic fake trainer that writes a digest of its training rows and fold dates; run through `rfl.main fit-models`.
(a) files-reach-Y vs list: all 50 model files identical, so identical predictions; manifests equal except `year_boundary_source` and the list hash (which equals the list file's SHA-256); the training panels and cols are identical; the bhavcopy path needs no list at all.
(b) missing, TO FILL, malformed, wrong-year and empty-source lists: exit 2, the message names nse_holidays_2027, no model folder.
(c) 1 Jan a holiday -> first session 4 Jan; no holiday -> 1 Jan (Fri); a Saturday special session can be the first session.
(d) the panel's newest date is before the boundary (and before the validation year); the assertion refuses a panel that reaches it; test_start enters the fold as the list date and is in the purge calendar.
(e) R24-1..R24-5 test files (all 16 listed) unchanged: 342 passed, 1 skipped together with the new file. Pre-commit invariants 888 passed, 1 skipped.
Mutants (restored, tree clean): first weekday instead of the list -> 6 tests; skip the list check -> 9; boundary minus one session -> 5; source not recorded -> 2.

## Points to know
1. "Identical predictions by the R24-2 determinism probe": there is no CatBoost fit in this test (a real fit needs the real data). Equality is shown on the fit inputs (training rows, fold dates, embargo, seeds) through a deterministic stand-in trainer; with identical inputs a deterministic fit gives identical models. LEAD may want the real equivalence checked once, by a tiny real fit at the first chance.
2. The rehearsal's own up-front check (scripts/rehearse_forward_log.py, R24-4) still refuses a model year the calendar does not reach; it is outside this brief's allowed paths and unchanged (its tests pass). After this merge it is stricter than fit-models needs.
3. The pre-existing test test_R24-4_tester.py::test_it_agrees_with_m4_training_on_the_same_boundary pins the source text `sessions[-1] >= first` in m4_training; I kept that test literally true (the branch stays in m4_training).
4. If the holiday list of year Y-1 is unusable and the bhavcopy ends before Dec 31 of Y-1, extend_calendar needs that list too (it refuses and names it), as `decide` does.
5. No real fit was run, nothing under data/ or the real model folder was touched.
