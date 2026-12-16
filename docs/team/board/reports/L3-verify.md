APPROVED
Task: L3 (QLoRA pipeline, synthetic smoke)
Role: VERIFIER
Branch: llm/l3-qlora (stacked on L2 b5d8db6 = OLD L2, and old L1 1cf40c3)
Head SHA: 547cbf5
Result: APPROVED
Date: 2026-12-16

No BLOCKING findings. Merge note for LEAD: the branch carries L2 round 0 (b5d8db6), not 6e5bfbe. Merge L1, then L2 (6e5bfbe), then L3 as a 3-way merge (L3 does not touch evaluate.py); after merging, confirm llm/evaluate.py equals the 6e5bfbe version (a plain diff of L3 against 6e5bfbe shows it "reverting" evaluate.py, tests/test_llm_eval.py and scripts/llm_evaluate.py, which is only the stacking).

## Findings
1. MINOR (llm/train_qlora.py:313): AdamW is built with torch defaults (weight_decay 0.01, betas, eps) and grad-clip 1.0 at :354; none is in PREREG O-3. DEV disclosed optimiser and clip (item 3) but not the weight decay. LEAD should record optimiser, weight decay and clip as an O-3 clarification (section 9) before the real run, since they change the result.
2. MINOR (PREREG section 1 tune use (a), train_qlora.py:363-365, scripts/llm_train.py:145): "training reduced the loss" is shown by first_train_loss vs final tune_loss, which are different sets. A tune-loss measurement before step 1 would make the sanity check comparable.
3. MINOR (:345): the last step of each epoch uses a short group (n mod 16), so its effective batch is not 16. Standard, but "effective batch 16" is not exact on that step; note it in the run record.
4. MINOR (:84-95, :217-228, untested, pragma no cover): the real path (NF4 load, HFTokenizer chat template with enable_thinking=False, eos_id as the answer terminator) has never run. Confirm at LEAD's first run that the chat-template prompt and the eos token match L1's extraction prompt, otherwise training and extraction see different shapes.
5. MINOR (:139): the items file is read in full, including test-assigned item texts, then filtered. Labels (the protected part, PREREG section 2) are refused, so this is within the brief, but the unlabelled test texts are loaded in memory.
6. MINOR (scripts/llm_train.py:67-112, CLAUDE.md "Loguru not print()"): CLI refusals use print to stderr; the run log uses loguru. Acceptable for a CLI.

## Checks that passed
- a. Behaviours map to L3.md items 1-7 and PREREG O-1/O-3/O-3a/section 8; the invented ones (AdamW, clip, drop-and-count of examples whose span is cut, test-name refusal heuristics, assignment format) are disclosed by DEV (finding 1 is the undisclosed part).
- b. Everything asked is present: frozen TrainConfig (:33-55) equals O-3 (r 8, alpha 16, dropout 0.05, 7 projections, lr 2e-4, cosine, warm-up 3%, 3 epochs, 1x16, 512, checkpointing, seed 0, thinking off); no CLI flag for any value (llm_train.py:55-65); test paths and rows refused (:105-145, whole file refused); loss -100 on prompt (:203); atomic checkpoint with adapter, optimiser, scheduler, torch/cuda RNG, step (:337-340); loguru log + MLflow params/metrics; resource triggers recorded, never switch the model (:381-389); manifest has adapter SHA-256, base model + revision, assignment/labels/items hashes, code commit, config hash; gates as L1.
- c. Pre-registered values unchanged; test-row refusal in place; nothing tuned on results.
- d. No future data; truncation at the end with the span required inside the shown text (:158-178, O-3a); epoch order from its own seeded RNG so resume sees the same order (:252-255); seed 0 before LoRA init (:234) and at train start (:309).
- e. Paths via config (LLM_OUTPUT_DIR, LLM_MLFLOW_URI, config.py:259 only that line added); loguru for the log; a new run folder never overwrites (llm_train.py:122); nothing deleted; no download (real_model local_files_only, refuses while LLM_MODEL_REVISION is None).
- f. Tests read: values pinned against the prereg text (test at line 97), mutants for r 16, seq 1024, prompt loss, test-readable, no RNG state all killed (DEV), TESTER round 1 fixes (seed, duplicates, model check on resume, non-positive caps, L1-scan substring) are in code and tested.
- Ran: pytest tests/test_llm_train.py -> 33 passed (RAM free 6.0 GB).
- g. Hand calculation: steps_per_epoch = ceil(n/16); e.g. 20 synthetic train items -> 2 steps/epoch, 6 total; warm-up ceil(0.03*6)=1 step. Matches the schedule test.

## Re-check at the merged head d2816f9 (llm/l2-eval merged into llm/l3-qlora), 2026-12-16
APPROVED at d2816f9 as well: L3's own files (llm/train_qlora.py, scripts/llm_train.py, tests/test_llm_train.py) are unchanged from 547cbf5; the only difference is llm/evaluate.py now at the approved L2 round-1 version (6e5bfbe, as my merge note asked). pytest tests/test_llm_eval.py tests/test_llm_train.py tests/test_llm_harness.py tests/invariants/test_llm_boundaries.py -> 134 passed. Findings 1-6 above stand.
