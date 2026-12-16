APPROVED at 73ebb10 (round 2); widening the probe (LOW) is a suggestion

# R24-2 verify, round 2 (TESTER, lean mode, 2026-12-10)
Head **73ebb10** on row24/rehearsal, against tasks/R24-2.md and my round 1 findings.

## Allowed paths
scripts/rehearse_forward_log.py, config.py (`FORWARD_LOG_REHEARSAL_DIR`), tests/**. vanta/forward_log.py, scripts/run_forward_log.py and scripts/jobs.json are untouched.

## Items
1. **Folder safety: met** (unchanged since round 1: any spelling, a junction, a path inside or containing the real log, a base with a chain, an existing subfolder).
2. **In-process `main(argv, clock, provider)` with the real guard and one `--root`: met.**
3. **Steps with exit code, wall time and RAM: met.** Peak RSS is sampled, with the OS peak working set (process peak so far) beside it; a failing, MISSED or crashing step stops the run; an interrupt now writes the report with `INTERRUPTED at step N` and re-raises (the interrupted step has no row: INFO).
4. **Report: met.** The weeks section is guarded against a damaged chain. The models section gives the manifest hash as an integrity hash and a prediction fingerprint (SHA-256 of the float64 predictions of every h, run and seed on a probe matrix); with `--check-determinism` it gives the max difference and `identical: YES/NO` between two fits. LOW: the probe is the first 200 rows of the earliest date only.
5. **No other writes: met**, with the disclosed exception of M4's own content-keyed caches in the fit step (the probe calls `m4_training` again, which reuses them).
- Tests first, mutants: met (DEV-A's 12 round 2 tests and six mutants; mine add four tests and four mutants).

## Verdict
APPROVED at 73ebb10.
