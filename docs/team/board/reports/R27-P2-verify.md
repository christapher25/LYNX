APPROVED
Task: R27-P2 (PRISM encoder, training loop, smoke)
Role: VERIFIER
Branch: r27/prism-p2 (round 2, on main fa11f2b)
Head SHA: b7f2c57
Result: APPROVED
Date: 2026-12-16

No BLOCKING findings. Finding 1 should be fixed before LEAD runs any real fold (not before merge or the smoke run).

## Findings
1. MINOR (scripts/prism_pretrain.py, OOM loop near `batch //= 2`): the halve-and-retry on out-of-memory applies to a REAL fold too, not only to --smoke. PRISM_PREREG section 5/1.2 freezes batch 512 and allows lowering only by an amendment, and the brief limits the retry to the smoke. The manifest does record the batch through config_hash, so it would be visible, but a real fold could silently train at 256 or 128. Fix: retry only when args.smoke; otherwise exit with the OOM and let LEAD write the amendment.
2. MINOR (prism/train.py steps_per_epoch = len(index)//batch): each epoch drops the remainder (< 512 windows, a different set each epoch because the order is reshuffled). Immaterial at millions of windows; "10 / 5 epochs" is then 10 / 5 passes minus a remainder. Note it in the manifest or use ceil.
3. MINOR (config/new skips): the two torch-dependent files now skip without torch (importorskip); LEAD passes --allow-new-skips with that reason (DEV flagged it).
4. INFO: first-fold batch/epoch/lr values are asserted by a frozen-values test; the real fold-2016+ path (new windows plus 20% replay, scripts/prism_pretrain.py) is not exercised on real data, as DEV states.

## Checks that passed
- a. Behaviour maps to the brief and PRISM_PREREG 1.2, 3, 5; invented: --out-root/--mlflow-uri/--skip-gates/--run-dir flags (disclosed, worktree safety).
- b. Present: model (6 pre-norm blocks, 8 heads, FF 1024, GELU, dropout 0.1, patch embed 30->256, 50 learned positions, one mask token, head 256->30; 4.77 M parameters asserted 4.7-4.9 M); loss on masked non-missing entries only, flag column never a target, torch.where so an unmasked NaN cannot reach the loss; AdamW (0.9, 0.95), wd 0.05, clip 1.0; peak LR 3e-4 first / 1e-4 later; 5% warm-up then cosine; batch 512; fp16 autocast with GradScaler; fresh exactly-20-of-50 mask per step; seed 0 for init, order, mask, replay; no early stopping; epochs 10 / 5; optimiser reset on warm start (weights only loaded); checkpoint weights+optimiser+scaler+RNG+step with config hash and window count, resume equals a straight run; N14 assertion window end strictly before the cutoff and manifest via prism.lineage; gates (data job, GPU > 0.5 GB, RAM < 3 GB); VRAM cap 3.2 GB; mlflow required with clear refusal; real fold refused without --i-am-lead; later fold needs --parent-dir; later-fold set = windows not eligible at the previous cutoff + 20% replay of those eligible then (windows.replay uniform without replacement, seed 0).
- c. No frozen value changed (constants BATCH, LRs, WARMUP_FRAC, WEIGHT_DECAY, BETAS, CLIP_NORM, epochs equal section 1.2); step-0 P1 LOW fixes done (all-masked ValueError, lineage fields to LineageError, bare weights_file, relative parent).
- d. Leakage: normalisation statistics from unmasked patches only (step 0 keeps that); replay and training windows end before the cutoff (assert at the top of train_fold covers the whole set including replay); no future data.
- e. Paths via config (PRISM_DIR, PRISM_MLFLOW_URI only config change); loguru in the loop; checkpoints loaded weights_only=True; nothing written outside the run folder (tested); nothing deleted. print() only for the CLI refusals and SUMMARY line.
- f. Tests read; mutants (all-patch loss, window on cutoff, carried optimiser, resume without RNG, all-patch stats) killed per DEV; TESTER r2 APPROVED.
- g. Hand calculation, lr_at (peak 3e-4, 100 steps, warm-up 5): step 0 = 6e-5, step 5 = 3e-4, step 52 = 3e-4 * 0.5 * (1 + cos(pi * 47/95)) = 1.525e-4, step 99 = 1.0e-7; code returned 6e-05, 0.0003, 0.0001525, 1e-07.
- Ran: pytest tests/invariants/test_prism_train.py test_prism_gates.py tests/test_R27-P2_tester.py tests/test_R27-P1_tester.py -> 76 passed (RAM free 5.8 GB, torch present).
