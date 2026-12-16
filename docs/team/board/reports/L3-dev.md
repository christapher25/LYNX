Task: L3 (QLoRA pipeline, synthetic smoke)
Role: DEV-A
Branch: llm/l3-qlora, STACKED on llm/l2-eval, which is stacked on llm/l1-harness (neither merged yet; merge L1, L2, then L3; each adds new files, config.py lines are separate)
Head SHA: 547cbf5 (round 1; was 0466c43)
Result: READY
Date: 2026-12-16

## Commands and results
- `python -m pytest tests/test_llm_train.py -q` -> 27 passed (~30 s, CPU, tiny random Qwen3, no download). Pre-commit invariants: 921 passed, 1 skipped.
- No `git rebase` run (stacked base, not main).

## Built
- `llm/train_qlora.py`: frozen `TrainConfig` = O-3 exactly (r 8, alpha 16, dropout 0.05, 7 projections, lr 2e-4 cosine, 3% warm-up, 3 epochs, micro-batch 1 x accum 16, seq 512, grad checkpointing, seed 0); data loaders that refuse test files and test rows; examples with loss only on the answer tokens, built with L1's prompt/length budget; training loop with atomic checkpoint (adapter, optimiser, scheduler, torch RNG, step, history); resource-trigger record.
- `scripts/llm_train.py`: no flag for any training value; `--smoke` (tiny model, CPU) may cap `--max-steps`/`--checkpoint-every`, both refused without `--smoke`; new folder per run; run.json, train.log (loguru), metrics.jsonl, checkpoint.pt, adapter/, manifest.json (adapter SHA-256, base model + revision, assignment/labels/items hashes, code commit, config hash, truncation stats, triggers); MLflow params + per-log metrics; L1's gates with this job's own names ignored.
- `config.py`: `LLM_MLFLOW_URI` only.

## Mutation proofs (all killed, restored with git checkout)
r 16: 2 tests; seq 1024: 3; loss on prompt tokens: 1; test-named file readable: 1; test row accepted: 2; resume without RNG state: 1.
Resume proof: killed after step 4, resumed, adapter tensors and SHA-256 identical to the uninterrupted run; a second test shows a wrong RNG restore changes the adapter.

## Differences / for LEAD
1. mlflow 3.18.1 refuses a file store unless MLFLOW_ALLOW_FILE_STORE=true; `scripts/llm_train.py` sets it with setdefault (same as DEV-B's prism/tracking.py). Expect mlflow's deprecation text.
2. Not run for real: `real_model` (4-bit NF4 load, chat template via `HFTokenizer`) is import-guarded and untested; it refuses while LLM_MODEL_REVISION is None. The first real run (batch 1 at 512 under 3.2 GB, hours per run) is LEAD's; the record shows `None` for the triggers on CPU, and a failed trigger is only reported.
3. Optimiser is torch AdamW with grad-clip 1.0 (the prereg names neither); an 8-bit paged optimiser might be needed for VRAM at the real run: that is a LEAD/owner question, not changed here.
4. Training examples whose gold span falls in the truncated part, or cuts a masked name, are dropped and counted in the manifest (spans must lie in the text the model saw).
5. Test refusal: a labels or items file named like a test file (`test` as a name part) or any label id the assignment marks `test` (or does not list) refuses the whole file. The assignment file format is `item_id,split` (train/tune/test); the real committed format may differ and then needs a one-line change.
6. Tune labels live in the same labels file as train (rows split by the assignment); tune rows feed only the tune loss.
7. Long job for LEAD: none now; the first real training run.


## Round 1 fixes (TESTER CHANGES REQUIRED at 0466c43, L3-test.md) - head 547cbf5
1. MEDIUM seed: `torch.manual_seed(cfg.seed)` now runs right before `get_peft_model` (add_lora) and at the start of `train` (a resume then loads its saved RNG state), so seed 0 is true on the real path.
2. LOW duplicate label ids are refused.
3. LOW run.json records the base model {id, revision}; `--resume` refuses a different one.
4. LOW `--max-steps` and `--checkpoint-every` must be positive (CLI refuses, `train` raises on max_steps <= 0); 0 is no longer "no cap".
5. MEDIUM (merge): train_qlora.py no longer contains the substring `labels_` (parameter renamed to `label_file`), so L1's scan passes with L1 and L3 together: 115 passed running test_llm_train + test_llm_harness + test_llm_eval together. A new test pins the absence.
Tests: llm train file 32 passed (5 new); with the TESTER file at 0466c43 all 4 strict-xfail cases XPASS (remove their DEFECT marks). Pre-commit invariants: 921 passed, 1 skipped.
Mutants (new, killed): no seed in add_lora 1; duplicate labels allowed 1; model not compared on resume 1. The "zero cap = no cap" mutant on stop_at alone is equivalent (the guard before it already refuses 0); guard removal is killed by the CLI and direct-call tests.
INFO items (max_memory_reserved vs allocated, resumed seconds-per-step, directory named test) are for LEAD's first real run; unchanged. Still stacked on the old L1/L2 (rebase denied).

## Merge (owner: merge, no rebase) - head d2816f9
llm/l3-qlora held the OLD L2 copy, so I merged `llm/l2-eval` (0c83502 = main d10551f + L2 round 1) into it instead of main alone: clean, no conflicts, main is an ancestor. Tests on the merged tree: test_llm_train + test_llm_eval + test_llm_harness + test_L1_tester + test_llm_boundaries = 201 passed. Merge order for LEAD: L2 (0c83502) first, then L3 (it contains L2).
