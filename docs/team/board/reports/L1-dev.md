Task: L1 (LLM extraction harness)
Role: DEV-A
Branch: llm/l1-harness (from main fa11f2b; main is an ancestor, no rebase needed)
Head SHA: 13ff0d9 (round 2; round 1 was 9fd2632, round 0 1cf40c3)
Result: READY
Date: 2026-12-15

## Commands and results
- `python -m pytest tests/test_llm_harness.py tests/invariants/test_llm_boundaries.py -q` -> 68 passed.
- Pre-commit invariants ran on both commits: 921 passed, 1 skipped.

## Built
- `llm/`: schema (pydantic, extra=forbid, strict, off-schema refused, never repaired), masking ([COMPANY], [OTHER_n], word-bounded, longest first, map kept), prompt (templates A and C, delimiters, word-boundary truncation, 512 budget), spans (verbatim check, then unmask), extract, backend (fake, scripted, gullible, import-guarded Transformers), gates.
- `scripts/llm_extract.py`: atomic per-item checkpoint, new versioned folder per run (FileExistsError on a repeat), run.json with input hash, code commit, config hash and model. `--limit`, `--dry-run`, `--resume`.
- `config.py`: LLM_MODEL_NAME=Qwen/Qwen3-4B, LLM_MODEL_REVISION=None, LLM_WEIGHTS_DIR, LLM_OUTPUT_DIR only.
- Fixtures: `tests/fixtures/llm/` (synthetic, 5 announcements, 5 companies; no real subject lines).

## Tests added
All seven named tests are present: source_span_not_verbatim, output_off_schema_refused, invariant_to_company_name, prompt_contains_no_company_name, planted_instructions (fake and gullible backend), prompt_holds_no_secret_or_personal_data, no_llm_in_decision_path (tests/invariants). Also: usable_from never before publication, truncation on a word boundary and flagged, resume after a kill, second run never overwrites, gates refuse, job refuses writing nothing.

## Mutation proofs (all killed, files restored with git checkout)
- span check skipped: 1 test. repair instead of refuse: 2. unmasked prompt: 5. usable_from from a date in the text: 4.
- truncation mid-word: first SURVIVED; I tightened the test (cut must fall before whitespace in the original) and it is now killed.

## Differences from the brief / for LEAD
1. Token budget: template A with full one-line definitions was ~1330 chars and left no room under 512 tokens. Type lines are shortened (3-5 words). Templates A and C are my compact wording, not the final text the prereg says is "written in full before training". ANSWER_TOKENS=64. The fake tokenizer counts 3.5 chars a token; real Qwen counts are unverified (no download). LEAD should check the real count before the first real run.
2. Not run for real: TransformersBackend (needs pinned revision, weights, VRAM); the first real run is LEAD's. It refuses while LLM_MODEL_REVISION is None.
3. Gates use `scripts.run_job` load_jobs and refresh to find running jobs. The dry run skips the gates (no model loaded).
4. An announcement or output that the scrubber would change is refused, not scrubbed.
5. `git rebase main` was denied by the permission prompt; not needed since main is an ancestor.
6. Long job for LEAD: none.


## Round 1 fixes (TESTER CHANGES REQUIRED at 1cf40c3, L1-test.md) - head 9fd2632
1. MEDIUM masking: the pattern now joins a name's words with `[\s\u00a0]+` and looks matches up by whitespace-normalised key; the other-company prefilter normalises whitespace too. Wrapped, tabbed, double-spaced and no-break-space names are masked, and the span is unmasked to the original words (newline kept).
2. LOW resume: refuses when the backend (id, revision, adapter) differs from run.json's model, or the symbol master's SHA-256 (now recorded in run.json) changed.
3. LOW duplicate ids: `load_items` refuses them (exit 3, "duplicate ids"). NOTE for TESTER: your xfail test expects a ValueError out of `run()`; the job returns exit 3 like every other refusal, so that test needs `if rc == 3: return` before it reads the folder.
4. LOW long announcements: the whole-text secret check is gone; the secret check runs on the prompt (what the model sees) and on the model output. A 20,000-character benign announcement is truncated and flagged; a secret inside the shown part is still refused before any model call.
INFO items 5-8 unchanged (span minimum length is a prereg question; scrubber refusal rate on real text is unknown until LEAD's run).
Tests: 78 passed (10 new); with your file at 1cf40c3 the 7 strict-xfail cases XPASS (fixed), the duplicate-id one fails only as noted. Pre-commit invariants: 921 passed, 1 skipped.
Mutants (new, all killed): literal-space pattern 6 tests; duplicates allowed 1; model not compared 1; whole-text secret check back 1.
STACK: the permission prompt denied rebasing llm/l2-eval and llm/l3-qlora onto the fixed L1. They still sit on 1cf40c3. They only add new files (L3 also adds one config.py line), so merging L1 then L2 then L3 is conflict-free.


## Round 2 (TESTER F5, L1-test.md at 9fd2632) - head 13ff0d9
F5 fixed: `--resume` now builds the backend first (injected, fake, or the real one from config) and then compares its id, revision and adapter with run.json's model, so the real-backend path is checked too. New test `test_resume_on_the_real_backend_path_compares_the_model_too` (stand-in TransformersBackend with another model: exit 3, no events written). With the TESTER file at 9fd2632 the F5 xfail XPASSes (remove its DEFECT mark). Mutant (comparison removed): killed by 2 tests. Pre-commit invariants: 921 passed, 1 skipped; harness file 77 passed.
REBASE OF L2 AND L3: LEAD's board note asks me to rebase them onto the new L1. The permission prompt DENIED `git rebase llm/l1-harness` on llm/l2-eval, so I did not. Please either approve it for me, rebase them yourself, or merge in order L1, L2, L3 (they only add new files; L3 adds one config.py line; verified earlier that no conflicts are expected).
