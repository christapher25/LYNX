Task: R27-P2
Role: TESTER
Branch: tester/R27-P2-r3 (from r27/prism-p2 fde6809; contains the tester files of tester/R27-P2-r2)
Head SHA: fde6809 (round 4; covers rounds 3 and 4). Tester branch SHA: 5018426 (fde6809 + tests/test_R27-P2_r3_tester.py 8 tests, and my r1 and gates files re-added), nothing pushed.
Date: 2026-12-16
Result: APPROVED

APPROVED at fde6809: the epoch now covers every window, a real fold never lowers the batch, the torch test files collect without torch and skip by name, and the owner's wall-clock duties (30 min checkpoint, 15 min log, 60 min throughput watchdog, exit 75) behave as specified. No new findings.

## Findings
None.
INFO: (1) the watchdog uses time.monotonic; on Windows a machine that sleeps during a run counts the sleep as slow time, so after waking it may trip PAUSED-THROUGHPUT once. The run is checkpointed and --resume continues it (retryable), so this is a nuisance, not a loss; LEAD should expect exit 75 after the machine slept. (2) After a resume the watchdog needs a fresh full hour before it can judge again (pinned). (3) My earlier open items stand for LEAD: GPU smoke run, D1 reading for fold 2027, epoch-order seed coverage gap.

## Verified
- Watchdog: throughput well below the floor pauses, well above does not (floor +/- 1e-6 around the exact rate); it judges the LAST hour, not the whole run (a fast start cannot cover a slow last hour; mutant killed); a slow-but-above-floor run is never paused and finishes with a manifest; a pause leaves a checkpoint, no weights and no manifest; a run paused MID-epoch (step 36 of 10-step epochs) resumes to the byte-identical weights of an uninterrupted run; after the resume the watchdog does not fire at once.
- Wall clock: the log fires at steps 15, 30, 45 for one-minute steps (every 15 minutes, not per step); the Monitor defaults and exit code are 30, 15, 60, 848 and 75.
- Epoch coverage: 9 windows at batch 4 gives batches of 4, 4, 1 per epoch, 18 windows seen in two epochs, finite loss with a last batch of one window.
- CI bookkeeping: with torch blocked (my torch.py raising ModuleNotFoundError first on PYTHONPATH) the files collect without error: 23 passed, 64 skipped (skipped by name). With torch: python -m pytest tests/test_R27-P2_tester.py tests/test_R27-P2_r1_tester.py tests/test_R27-P2_gates_tester.py tests/invariants/test_prism_gates.py tests/invariants/test_prism_pipeline.py -q: 98 passed; my round-4 file: 8 passed (about 85 s on CPU, three runs).

## Commands and results
- Pre-commit invariants passed on my commit. Nothing under data\; CPU only, no GPU, no real fold.

## Mutants killed (scratch, restored, tree clean)
Watchdog whole-run mean (killed); floor made 2x looser (killed); comparison inverted (killed); log every step (killed); floor division instead of ceil for the epoch (killed). Survivor: floor comparison "<" vs "<=" at the exact floating-point rate (equivalent: the exact float cannot be hit by real clocks).

## For LEAD
Merge tester/R27-P2-r3 and skip r2, r1 and the original (it contains their files). P3 stacks on P2 and must merge main/P2 again (DEV-B's note). Still yours: GPU smoke run, the allow-new-skips flag with DEV's reason, the real fold.
