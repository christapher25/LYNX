# R24-2 security review (LEAD)

Head SHA: 76d73b9 (tests first fb5dcdb; base 47f2391)
Result: CLEAR (2 INFO).

## Checked
- **The real log cannot be touched.**
  - `prepare_folder` resolves the base and the subfolder, and refuses when either equals the real `config.FORWARD_LOG_DIR`, is inside it, or contains it.
  - It refuses a base that holds `chain.jsonl` and a subfolder that already exists, and it writes nothing when it refuses.
  - Every step gets `--root <sub>`. The provider is built as `M4Provider(<sub>/work)`, because its own default would be inside the real log.
  - No argument names the real root, and no file is deleted.
- **The guard stays on.** `run_step` calls `rfl.main(argv, clock=..., provider=...)` without a `guard` argument, so main's default real CodeGuard applies. A mutant passing `guard=None` is killed. No flag turns the guard off.
- **The clocks.** A fixed IST clock is used only for `go-live` (08:00 on the first session of the first decision week) and for each `decide` (T 20:00 IST). Everything else uses the real clock, so `mature` sees today's data. The deadline logic itself is unchanged; a decide still writes MISSED if the clock is late (tested one minute before).
- **The weeks.** The first window of N consecutive week-ends in [2026-09-01, 2026-10-31] that crosses a weekday holiday. With the 2026 data, 2 October (Gandhi Jayanti, Friday) lies between Thursday 1 October and Monday 5 October. If no window crosses a holiday, the report says the requirement is not met.
- No subprocess, network, pickle or eval. Paths come from config.py. The report is written only inside the subfolder.
- `config.py` adds one line, `FORWARD_LOG_REHEARSAL_DIR` (data/processed/forward_log_rehearsal).

## INFO-1: fit-models writes M4's own content-keyed caches outside the rehearsal folder
`m4_training` keeps M4 and M1B content-keyed caches under their own data/processed folders, and the driver cannot reroute them. The real fit writes the same caches, and a content key cannot change a stored result. Accepted. LEAD lists those folders' new files after the run.

## INFO-2: operation
- The run goes through `run_job.py`. A job entry is needed, and the owner must commit it before the run, because CodeGuard refuses dirty tracked files under scripts/.
- The RAM gate is 3 GB, and LEAD watches the fit.
- Use `--check-determinism` on the first run. Compare the PREDICTION FINGERPRINT (not the file hash, which CatBoost makes non-reproducible; see round 2) with the real fit.

## Round 2 (73ebb10): CLEAR (1 INFO)
- **Determinism** is judged by predictions, not file bytes.
  - The probe is the first 200 rows of the training panel ordered by (decision_date, symbol), on the fit's own columns.
  - The fingerprint is the SHA-256 of the float64 predictions of every (h, run, seed), in that order, with nothing rounded. It is written on every run.
  - `--check-determinism` reports the max |diff| and identical YES/NO.
  - The manifest hash stays, labelled "integrity hash".
  - A probe or loader failure goes into the report, not into a crash.
- **Ctrl-C and any BaseException** write the report ("INTERRUPTED at step N") and then re-raise. A damaged chain prints "could not be read" in the weeks section, and the rest of the report is still written.
- The tester's two KNOWN_GAP tests and the hash-based determinism test were replaced by tests of the fixed behaviour in tests/test_R24-2_round2.py; a mutant per item is killed. No guard or folder-safety code changed. vanta/forward_log.py is unchanged.
- **INFO:** psutil's `peak_wset` is the process's peak since it started, so later rows show the peak so far, not that step's own peak. For the fit (the first step) it is exact. Relabel it "peak so far" in a later round; it does not block.
- **Real-data note:** the probe calls m4_training a second time, which reuses M4's content-keyed caches (already accepted as INFO-1).
