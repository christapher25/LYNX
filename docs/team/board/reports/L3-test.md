Task: L3
Role: TESTER
Branch: tester/L3-r1 (from llm/l3-qlora 547cbf5, stacked on the OLD L2 and L1)
Head SHA: 547cbf5 (round 1). Tester branch SHA: 61ad3a6 (547cbf5 + tests/test_L3_tester.py, 33 tests), nothing pushed. Supersedes tester/L3 (feca7c0, for 0466c43).
Date: 2026-12-16
Result: APPROVED

APPROVED at 547cbf5: all five round-0 findings are fixed and verified, including the merge failure with L1's scan, and every mutant on the changed code is killed. One LOW gap (duplicate ids in the ITEMS file) is pinned as a strict xfail; it does not touch the test-set wall or the pre-registered values. Not exercised, by design: the real 4-bit model, VRAM and hours (LEAD's first run).

## Round-0 findings, status
1. MEDIUM seed 0 on the real path: FIXED. `torch.manual_seed(cfg.seed)` now runs in `add_lora` and again at the start of `train`. Two fresh runs give the same adapter whatever random numbers ran before (end to end through the job, and directly through `train` with draws between the LoRA setup and the loop); a resume still loads its saved RNG state (kill at step 1, 3 and 5 all reproduce the uninterrupted adapter SHA, round 0 tests).
2. MEDIUM merge (L1's `labels_` scan): FIXED by renaming the parameter. I ran test_llm_harness, test_llm_eval, test_llm_train and my file together: no failure. A test pins that no llm/*.py contains `labels_`.
3. LOW duplicate label ids: FIXED (refused).
4. LOW run.json lacked the base model: FIXED. run.json records {id, revision}; `--resume` refuses a different model and a run.json without the field (old folders are refused, not guessed).
5. LOW zero cap: FIXED. `--max-steps` and `--checkpoint-every` of 0 or less are refused by the CLI (exit 2, nothing created) and `train` itself raises on a non-positive cap.
The old strict xfails all turned into passes at this head; their marks are removed.

## New finding (LOW)
F6. LOW, llm/train_qlora.py `load_labelled`: the new duplicate check covers the labels file only; a duplicate item_id in the ITEMS file is resolved silently by "last row wins" (a dict comprehension), so which announcement text a label trains on depends on row order. Fix: refuse a duplicate item_id in the items file too. Test: test_a_duplicate_item_id_in_the_items_file_is_refused (xfail strict).

## INFO (carried, unchanged)
- VRAM trigger uses allocated GiB only (not reserved or the CUDA context); resumed seconds-per-step covers the resumed part only; a clean file in a directory named `test` is accepted (the row check is the wall); AdamW weight decay and grad clip 1.0 are not in the prereg (LEAD/owner).
- `--resume` compares model id and revision, not the adapter or quantisation settings.
- L3 sits on the old L1 (1cf40c3) and old L2 (b5d8db6); it adds only new files plus one config.py line. Merge order L1 (after its F5), L2, L3.

## Commands and results (detached at 547cbf5, then my branch)
- python -m pytest tests/test_llm_harness.py tests/test_llm_eval.py tests/test_llm_train.py tests/test_L3_tester.py -q: 147 passed, 1 xfailed, 35 warnings in 58.37s.
- My file three runs: 32 passed, 1 xfailed each time (about 37 s, CPU, tiny random Qwen3).
- Pre-commit hook on my commit passed the invariant suite.
- Nothing written under data\; data/labeling never opened; no download; no GPU; MLflow in tmp_path.

## Mutants killed (scratch edits, restored by git checkout, tree clean)
No seed in add_lora (mine); no seed in train (mine, after it first survived); duplicate labels allowed (mine); resume model comparison removed (mine); CLI cap guard removed (mine); train cap guard removed (mine). Round-0 mutants (test split allowed, loss on prompt tokens, scheduler or optimiser state not restored, gold-span-in-cut-off check, short last group averaged over 16, epoch order, grad clip) remain killed.

## For LEAD
- Merge L3 (547cbf5) and tester/L3-r1 (61ad3a6); it replaces tester/L3. F6 can go to DEV-A in a later task; its xfail mark turns into a failure when fixed.
- Yours: the first real run (batch 1 at seq 512, VRAM, hours), the pinned model revision, the optimiser question, the real assignment file format.
- Open elsewhere: L1 F5 (resume model check on the real-backend path) still blocks L1's approval; L2 is approved at 6e5bfbe.
