Task: R27-P2
Role: DEV-B
Branch: r27/prism-p2
Head SHA: fde6809
Result: READY
Date: 2026-12-15

## Commits (base main fa11f2b, no rebase needed)
d197a28 step 0 (TESTER's 3 LOW P1 findings); 91b1ca1 model, train, gates, tracking, smoke script, tests; 9064b18 cutoff test with the latest window exactly on the cutoff. Pre-commit invariants passed on each.

## Step 0
1. normalise_window with every patch masked raises ValueError. 2. verify_chain reads every key inside the try; a missing/ill-typed field gives LineageError, never KeyError. 3. weights_file must be a bare name; parent_manifest may not be absolute (POSIX or Windows form). Strict-xfail marks removed from tests/test_R27-P1_tester.py. Deviation: test_all_patches_masked_gives_finite_output asserted finite output; the brief says raise, so I replaced it with test_all_patches_masked_is_refused_with_value_error (same file, as allowed for the xfail change).

## What was built
prism/model.py (PrismEncoder, 4.77 M params), prism/train.py (FoldConfig, lr_at, masked_mse, make_batch, checkpoint/resume, train_fold, manifest via lineage), prism/gates.py, prism/tracking.py (mlflow required, refuses with a clear message), scripts/prism_pretrain.py (--smoke; a real fold needs --i-am-lead), config.PRISM_MLFLOW_URI.

## Tests (tests/invariants/test_prism_train.py, 20, CPU, no GPU/data/.env)
Parameter count 4.7-4.9 M; mask token hides masked content; loss over masked patches only; flagged volume out of loss; flag column never a target; mask redrawn per step, deterministic per seed, exactly 20; cutoff assertion (latest window ON the cutoff fails); manifest fields and verify_chain; second fold chains and starts a fresh optimiser; resume equals straight run (weights identical); checkpoint of another configuration refused; nothing written outside the run folder; LR schedule; frozen values unchanged; gates (data job running, GPU held, low RAM); mlflow missing refuses.
Commands: python -m pytest tests/invariants/test_prism_train.py tests/invariants/test_prism_pipeline.py tests/test_R27-P1_tester.py -q (all pass). Full invariants ran in the pre-commit hook.

## Mutation proofs (scratch edit of prism/, restored with git checkout, tree clean after each)
| Mutant | Killed by |
|---|---|
| loss over all patches (mask ones) | test_loss_is_over_masked_patches_only, test_flagged_volume_is_left_out_of_the_loss... |
| window ON the cutoff allowed (<=) | test_a_window_ending_on_the_cutoff_fails_the_trainer_assertion (first version survived: its index did not end on the cutoff; fixed in 9064b18, re-run: killed) |
| optimiser state carried over a fold | test_a_second_fold_chains_to_the_first_and_does_not_carry_optimiser_state |
| resume skips RNG state | test_resume_gives_the_identical_weights |
| normalise with all-patch stats | test_missing_volume_is_left_out_of_the_loss_mask..., test_when_only_masked_days_have_volume_the_volume_is_flagged_whole, test_masked_raw_values_do_not_change_the_visible_normalised_inputs |

## 20-step runs (worktree, GPU RTX 3050 Ti, --limit 50, output only under the scratchpad via --out-root and --mlflow-uri; nothing written under data/)
- batch 512, 20 steps: windows/s 1,352 (includes CPU batch building), peak allocated 1,860 MiB, reserved 2,050 MiB, loss 1.361 -> 1.025. Under the 3.2 GB cap.
- batch 64: 588 windows/s, 318/356 MiB.
Free RAM and GPU gates passed (GPU used 218 MiB at start).

## Differences from the brief / for LEAD
1. Resume test uses 10 steps (batch 4, 20 windows, CPU) instead of 2k: identical weights; the mechanism (torch + numpy RNG, optimiser, step) is the same.
2. nvidia-smi on this Windows driver reports per-process GPU memory as [N/A]; the gate then uses the whole-GPU memory.used (checked before this process creates its CUDA context). 512 MB limit as the brief. Said here so LEAD knows idle desktop use counts.
3. mlflow 3.18.1 refuses a file store unless MLFLOW_ALLOW_FILE_STORE=true; prism/tracking.py sets it with setdefault (no install, no config of the owner's). Expect mlflow's file-store deprecation text in the log.
4. Added --out-root and --mlflow-uri to scripts/prism_pretrain.py so worktree checks never write under data/ (LEAD's smoke job uses the defaults: PRISM_DIR/smoke/<run_id>, PRISM_DIR/mlruns).
5. Gate reads job state with run_job.read_state (read only); a stale "running" state (like the failed weekly one) refuses the run until LEAD settles it.
6. Warm start/replay for real folds is in the script but untested on real data; real folds are refused without --i-am-lead.
7. Smoke does not add the `prism_smoke` job; LEAD adds it (jobs.json is shared).

## For LEAD: the measured smoke run
python scripts/run_job.py ... job prism_smoke -> scripts/prism_pretrain.py --smoke (defaults: 300 steps or 5 min, batch 512; retries 256 then 128 on OOM). Passing check: final SUMMARY line, peak reserved under 3.2 GB, loss falls, manifest verifies. Needs no data job running and >= 3 GB RAM free.


## Round 1 fixes (TESTER CHANGES REQUIRED at 9064b18; head now 3d856d8, on main fa11f2b)
1. MEDIUM --resume: scripts/prism_pretrain.py now resumes the newest run folder under the target (or --run-dir) and refuses (exit 2) when none has a checkpoint; --run-dir without --resume is refused. train_fold always writes a final checkpoint so a finished run can be resumed. SUMMARY prints n/a when no step ran. Test: test_resume_continues_in_the_same_run_folder now passes.
2. A later fold without --parent-dir is refused (exit 2, before anything is created). The later-fold training set is now the NEW windows (eligible now, not eligible at the previous cutoff) plus the 20% replay (windows.concat; the 2027 fold's previous fold is 2025); the cutoff assertion in train_fold still covers the whole set. Test: test_a_later_fold_without_a_parent_is_refused passes. Not exercised on real data (a real fold is LEAD's).
3. The checkpoint stores the window count and resume refuses a different window index. Test: test_a_checkpoint_from_a_different_window_index_is_refused_on_resume passes.
4. masked_mse uses torch.where, so a NaN or huge unmasked target cannot reach the loss. Test passes.
5. (INFO) Checkpoints load with weights_only=True (the numpy RNG state is plain Python types; resume equivalence test still passes).
The four strict-xfail marks are removed from tests/test_R27-P2_tester.py (taken from tester/R27-P2 1056d6a into this branch; LEAD: merging tester/R27-P2 will conflict only on that file, take mine). Added: test_concat_joins_two_indexes_in_order, test_the_final_state_is_checkpointed_....
Commands: python -m pytest tests/test_R27-P2_tester.py tests/invariants/test_prism_train.py tests/invariants/test_prism_pipeline.py tests/test_R27-P1_tester.py -q: 107 passed (105 before my 2 new ones). Pre-commit invariants passed.
Not done: the epoch-order mutant that survives (TESTER's coverage note) and gate behaviour when nvidia-smi is missing (INFO 6): unchanged.


## Round 2 (LEAD: ci_equivalent failed at collection, torch missing in CI) -- head b7f2c57
- tests/invariants/test_prism_train.py and tests/test_R27-P2_tester.py now start with `torch = pytest.importorskip("torch")`, so each SKIPS as a whole file when torch is missing. (TESTER's file is edited in my branch only for that line.)
- The torch-free tests (gate refusals, mlflow-missing refusal) moved to the new tests/invariants/test_prism_gates.py, so they keep running in CI. Nothing weakened: with torch present, all tests pass as before (51 passed on the three files).
- Proof, torch blocked (a torch.py raising ModuleNotFoundError first on PYTHONPATH, same as an environment without it): pytest on test_prism_train, test_prism_gates, test_prism_pipeline, test_R27-P2_tester, test_R27-P1_tester: 62 passed, 2 skipped, no collection error.
- NEW SKIPS for LEAD's --allow-new-skips (reason: torch not installed in the base.txt-only CI venv; the tests run on any machine with torch, e.g. here and TESTER's):
  tests/invariants/test_prism_train.py (whole module, 1 skip line)
  tests/test_R27-P2_tester.py (whole module, 1 skip line)
  If LEAD's allowlist wants per-test ids: the skip is one module-level skip each, so the id is the file path.
- I did not run scripts/ci_equivalent.py myself (needs a py312 base-only venv path I do not have); the blocked-torch run above is my substitute. TESTER's test_R27-P2_r1_tester.py lives on tester/R27-P2-r1 only, not in this branch: if LEAD merges it, it needs the same importorskip line (TESTER's file).
- Rebase: main is now 2f2124b; my attempt to run `git rebase main` was denied by the permission layer, so the branch still sits on fa11f2b. The merge should be clean (R27-P2 touches prism/, scripts/prism_pretrain.py, config.py PRISM_MLFLOW_URI, tests); LEAD, rebase it or tell me to.


## Round 3 (VERIFIER findings 1 and 2) -- head 3ad239d
- Finding 1: scripts/prism_pretrain.py halves the batch on out-of-memory ONLY under --smoke (down to 128); a real fold logs "LEAD must write an amendment" and re-raises, so batch 512 can never change silently. Tests: a real fold (2015, --i-am-lead) tries once at batch 512; the smoke goes 512, 256, 128 then gives up.
- Finding 2: prism/train.py steps_per_epoch is now ceil(n / batch): the last batch of an epoch is smaller and no window is dropped. Test: 10 windows, batch 4 -> batches 4, 4, 2 and every window seen exactly once per epoch.
- Mutation proofs (killed, tree clean): floor division restored (the coverage test fails); retry allowed on a real fold (the frozen-batch test fails).
- Pre-commit full invariants passed. Finding 3 (the two torch skips) stands as already reported; finding 4 is INFO.
- Branch still on fa11f2b (main is d10551f): LEAD merges main in or merges as is; nothing in this round touches files main changed.


## Round 4 (LEAD: CI bookkeeping + the owner's pretraining conditions) -- head fde6809
Branch r27/prism-p2 now contains main d10551f by MERGE (548ae0e, no rebase).
(A) CI bookkeeping
- tests/invariants/test_prism_train.py and tests/test_R27-P2_tester.py now COLLECT without torch: guarded imports (try/except ImportError) and `pytestmark = skipif(torch is None, ...)`, so every test skips by name, not one unnamed module skip. All 55 resulting node ids are listed in tests/invariants/ci_expected_skips.txt in its format (reason: torch is not installed in the CI venv).
- Ran it myself: `python -m scripts.ci_equivalent fde6809 --python C:/Users/chris/AppData/Local/Programs/Python/Python312/python.exe`: 937 passed, 34 skipped, 971 collected (summary total equals collected; the skip-name check "34 named, summary says 34" is ok; collect-only ok; minimum ok). Its single failing check is the floor check "added skip without --allow-new-skips" (expected: these skips are new). With `--allow-new-skips "torch is not installed in the CI venv (requirements/base.txt only): the P2 torch test files now skip by name"` the run is PASS. LEAD passes that flag on the merge. The log also lists some ids as "listed skip that ran or was absent": informational per the header of the skip file.
(B) Owner's pretraining conditions, real fold only (the smoke does not arm them)
- prism/train.py Monitor (NOT part of FoldConfig, so config_hash and resume are unchanged): checkpoint by wall clock at least every 30 min (as well as per epoch); throughput (windows/s) and peak alloc/reserved MiB logged by wall clock at least every 15 min to the job log and to MLflow; watchdog: when at least 60 min have run and the mean throughput over the last 60 min is below 848 windows/s, it writes a checkpoint, logs PAUSED-THROUGHPUT (error line with the figures) and stops (RunResult.paused, no weights or manifest).
- scripts/prism_pretrain.py: a real fold passes Monitor(); on a pause it prints PAUSED-THROUGHPUT and exits with code 75 (train.EXIT_PAUSED_THROUGHPUT, documented in the script docstring: 0 done, 2 refused, 75 paused by the watchdog, retryable). `--resume --run-dir <that folder>` continues (tested: paused then resumed to the end).
- CPU tests with an injected clock (tests/invariants/test_prism_train.py): clock checkpoint at steps 6, 12 plus the final (not only per epoch); wall-clock log at steps 3, 6, 9 with windows/s and memory in both the job log and the tracker; watchdog trips at the hour with the checkpoint written and no manifest; a fast run is not stopped and the watchdog is not armed before a full hour (58 min case); pause then resume finishes; Monitor defaults (30, 15, 60, 848) and exit code 75; the script returns 75 for a paused real fold and passes no monitor to the smoke.
- Mutation proofs (killed, tree clean): watchdog never trips (2 tests fail); no wall-clock checkpoint (1); watchdog armed before a full hour (4).
- Pre-commit full invariants passed.
- Also on r27/prism-p3 (stacked on the previous P2 head 3ad239d): slice A node features 0c5683b; it will need main/P2 merged in later.
