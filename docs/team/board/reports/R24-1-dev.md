# R24-1 DEV-A report: forward paper log of the frozen M4 model (built, NOT run)

Branch row24/forward-log from main 3dee60f. Head 24445e5. Tests first: 328cfc8 (core), 862cd1e (drivers and CLI). Spec: docs/vanta/FORWARD_PREREG.md.
Nothing was run on real data. The diff against main touches only the five files below: no data/ path, no M4 file, no old paper_log file.

## Files
- `vanta/forward_log.py` (new): the log, the model store, the calibration folder, decide, mature, recheck, calibrate, interim, judge-as-refusal.
- `scripts/run_forward_log.py` (new): the CLI and the real data side (`M4Provider`, `m4_training`), built on M4's own code by import.
- `config.py`: two new paths only, `FORWARD_LOG_DIR` (data/processed/forward_log) and `FORWARD_LOG_HEAD_FILE` (docs/vanta/forward_log_head.txt).
- `tests/test_R24-1_forward_log.py` (42 tests), `tests/test_R24-1_cli.py` (16 tests): 58 pass. The pre-commit invariant suite passes (841).

## What it does, against the brief's items
1. **Reuse M4:** `M4_FEATURES` is `m4_inputs.M4_FEATURES` itself; the tuned values are `m4.B1_M4_PARAMS_BY_HORIZON[20|60]`; runs and seeds are `m4.RUNS` and `m4.run_seeds`; the three arms and the ungated top 10 come from `m2.run_m2_arms`. A test pins all of this. M4 code is imported, never edited.
2. **fit-models --year Y:** 2 horizons x 5 runs x 5 seeds = 50 files plus a manifest (SHA-256 each), written to a temporary folder and renamed. No `--force` exists (argparse rejects it). An existing year is refused. An input empty over the training panel is refused and leaves no folder. The real trainer (`m4_training`) builds M4's fold for test year Y (train Y-5 to Y-2, purged and embargoed, validation year out of the fit).
3. **calibrate:** scores the 2026 weeks with the 2027 models into `forward_log/calibration/` (its own folder), manifest hash recorded before any decision, never rebuilt. `mature-calibration` appends outcomes once matured and never revises. The Calibration class has no FDR, return or publication method (test), and the module imports none of the verdict functions (source-scan test).
4. **decide:** refuses (writes nothing) on a closed week, stale or empty input, prices after T on disk, a model or calibration hash failure, a missing universe file, or missing year models. After 09:00:00 IST of the next session the week is written as MISSED and `LateRefused` is raised (CLI exit 3). The deadline is computed in IST, not the machine's zone (tested with a UTC clock). A week counts only if all five runs at both horizons are present. The decision file has no outcome column (refused by name).
5. **The log:** `chain.jsonl` plus immutable `files/`. Each block holds the time (IST), git commit, model hash, calibration hash, previous block hash and its own hash. `verify-chain` checks every link, every hash, missing and unlisted files, and with `--head` that the committed head names a block. `write-head` writes the latest hash to the committed head file. There is no delete, rewrite, update or fill-late method (test).
6. **mature:** writes an outcome only once matured, never twice, never for a MISSED week. `recheck` puts a later data difference in a separate corrections list.
7. **interim:** built from block metadata only, it never opens an outcome file. Test with poisoned outcome files: output unchanged. Headed "Interim, not a verdict", counts only.
8. **judge:** only refuses. Under 52 matured counted weeks it says how many; at 52 it says the verdict report is a later task.
9. Paths from config.py; loguru; no new dependency. The app does not read this log.

## Mutants (each kills a named test)
| mutant | killed by |
|---|---|
| accept a late block | test_a_decision_at_0900_01_ist_is_refused_and_the_week_is_missed, test_the_deadline_is_09_in_ist_not_in_the_machines_zone |
| allow an outcome rewrite | test_an_outcome_cannot_be_rewritten_and_a_correction_goes_elsewhere |
| skip the previous-hash check | SURVIVED the first test set; test_a_block_with_a_forged_previous_hash_is_detected_even_if_its_own_hash_is_recomputed was added and kills it |
| let interim read an outcome value | test_interim_is_counts_only_headed_not_a_verdict_and_ignores_outcome_values |
| drop the prices-after-T refusal | test_decide_refuses_when_prices_after_T_are_on_disk |

## Corrections to my own tests, disclosed (none weakens a control)
- An incomplete week counts for NEITHER horizon (plan section 4), so `judge(20)` with one incomplete week also reports 51. My first test expected 52 for h = 20.
- Judge's refusal with no matured outcomes says "0 of 52" (my CLI test expected 1). One late-gate test compared NaN rows.
- `test_mature_calibration...` and `test_the_log_s_own_weeks_reach_the_gate...` were added after the code, not before.

## NOT verified (read before the go)
- `M4Provider` and `m4_training` call M4's candidate, label, input and regime builders. They were never run on real data; only the log logic around them was tested, against fakes. Items for a mechanics rehearsal at go time:
  - `inputs_fresh` is thin: it checks only that the adjusted panel exists. Per-block staleness relies on M4's MAX_AGE_SESSIONS rule and on an all-empty block making features() refuse.
  - `next_session` falls back to the next business day when the calendar does not yet hold it (holidays unknown).
  - `m4_training` needs the session calendar to reach the first session of the year (for the purge); it refuses with a message if not.
  - `outcomes` returns None until every label end is a session on disk. It builds candidates per decision date through M4's builder; check it gives the same rows M4 would.
- The provider's caches go to forward_log/work, not data/processed/m4. `m4_training` reads M4's own caches (a key mismatch would rebuild them under data/processed/m4).
- `interim` shows publications as published rows summed over the five runs and run-weeks with a publication. No rate is computed.

## Estimate for a real `fit-models --year 2027` (from logs/run_m4.log, read-only)
M4 scored a run (10 folds x 5 CatBoost models) in 1.0 min at h = 20 and 1.4 to 1.5 min at h = 60 with the input tables already cached: about 1.2 s and 1.7 s per model. 50 models is about 1.5 min of fitting, plus loading the cached tables. A cold rebuild of candidates, labels and inputs is not in those logs. RAM was not logged by M4, so I cannot estimate it; LEAD to measure on the first real run.

## Proposed job entries (LEAD edits the job list; the owner commits it. I did not read or touch the job file.)
- Weekly, after the Friday session's 19:00 IST nightly run and the data refresh: `python -m scripts.run_forward_log decide --date <last session of the week>`. Run it again on the next session before 09:00 IST as the retry; the log records MISSED itself if the deadline passes.
- Daily after the refresh: `mature`, then `mature-calibration` until the calibration weeks have all matured.
- Weekly: `verify-chain --head docs/vanta/forward_log_head.txt`, then `write-head` (the owner commits the head file after a push).
- One-off, on the owner's go: `fit-models --year 2027`, then `calibrate --to <last week before go-live>`.
- The date argument needs a small wrapper that picks "the last session of the week". It is not in the CLI yet because that rule needs the real calendar.

## Round 2 (TESTER findings 1-5) - head be80629 on row24/forward-log (tests first 48566e2, 21 failing)
- **1 (MEDIUM)** decide refuses, writing nothing, unless T is a calendar session, the last session of its ISO week (holiday-shortened weeks end on their real last session), and on or after the recorded go-live date. New: `ForwardLog.record_go_live/go_live` (a "golive" block, set once), CLI `go-live --date`, `decide --auto` (newest completed week via `last_completed_week_session`) or `--date`; interim prints the go-live date. A MISSED block can now only follow a valid week.
- **2 (MEDIUM)** `decide` takes the next session from `provider.sessions()` (`next_session_of`); a calendar without one refuses and writes nothing. `M4Provider.next_session` (the guess) is removed.
- **3 (LOW)** Data files are written to `pending/`, the chain line is appended, then they move to `files/`. The next write completes a listed pending file (hash checked) or moves an unlisted one to `abandoned/<IST date>/` (never deleted). `verify_chain_report()` returns (problems, warnings); pending and abandoned files are warnings, a pending file with a wrong hash is a problem; the CLI prints warnings and exits 0.
- **4 (LOW)** Calibration index lines carry `prev_hash` and `line_hash` (plus the batch file hash); `verify` catches a dropped line, an unlisted batch and an edited batch with its line (the next line no longer links). Each decision block records `calibration_outcomes_head`; `verify_chain(calibration=...)` (and the CLI's verify-chain) flags a head that is no longer in the index, which also covers an edit of the newest line.
- **5 (LOW)** recheck compares with the last value listed (stored outcome if none), so a flip back is listed.
- **Mutants (one or more per finding, all killed):** no week-end check (2 tests), no go-live floor (1), next_session_of guessing (1), deadline from T+1 business day (2), promote before the chain line (4), leftovers deleted not set aside (1), index prev_hash unchecked (1), anchor unchecked (2), recheck also against the first value (2). Restored: 78 pass (round2 21, core 41, cli 16).
- **Disclosed changes to my own tests:** the shared world records a go-live and its provider has no `next_session`; older tests compare blocks without the go-live block; one expectation of mine in the week-picker test (12-31) was wrong (Friday 2027-01-01 ends that ISO week).
- Not changed: a crash between a calibration batch file and its index line still fails closed (batch "not in the index"). Order for go time: `go-live --date` once before the first decide.
