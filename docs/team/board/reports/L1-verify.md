APPROVED
Task: L1 (LLM extraction harness, synthetic only)
Role: VERIFIER
Branch: llm/l1-harness (from main fa11f2b; main 2f2124b contains it as an ancestor chain, no rebase needed)
Head SHA: 13ff0d9
Result: APPROVED
Date: 2026-12-16

No BLOCKING findings. Merge order for LEAD: L1, then L2 (6e5bfbe), then L3 (547cbf5); each adds new files (L3 one config.py line).

## Findings
1. MINOR (llm/prompt.py:27-51, DEV item 1): templates A and C are DEV's compact wording; PREREG appendix says the three templates are "written in full before training". The exact text and the real-Qwen token counts (fake tokenizer: 3.5 chars/token, backend.py) must be pinned in the prereg (section 9 amendment) and re-measured before the first real run, or the truncation share and template choice are not pre-registered.
2. MINOR (llm/backend.py TransformersBackend, compute dtype fixed float16): L3 training uses bf16 where supported (O-3). Extraction and training would differ in compute dtype on a bf16 GPU. Align (same rule as L3) before the real run. Real backend is untested (pragma no cover).
3. MINOR (scripts/verify_llm_vram.py:14): still names the third-party "unsloth/Qwen3-4B-bnb-4bit"; config.LLM_MODEL_NAME now points at the official model (O-2). It is an old manual script, not on the extraction path; leave or retire with the owner's yes.
4. MINOR (llm/extract.py:47-55): the ticker and short name variants (>= 4 chars) are masked case-insensitively anywhere as whole words, so a ticker that is also a common word over-masks. This cannot leak a name, only lose context; note for the real-text run.
5. MINOR (scripts/llm_extract.py, CLAUDE.md "Loguru not print()"): refusals are printed to stderr; there is no loguru job log. Acceptable for a CLI, but L3 logs via loguru.
6. INFO: `--dry-run` skips the resource gates (no model loaded) and defaults to config.LLM_OUTPUT_DIR under data/processed/llm; fine for LEAD's runs, never to be run from a worktree (COMMON.md data rule).

## Checks that passed
- a. Everything maps to L1.md items 1-9 and PREREG sections 5, 6, appendix; invented items are disclosed (compact templates, ANSWER_TOKENS 64, scrubber refuses instead of scrubbing).
- b. Present: strict schema, extra=forbid, no repair (schema.py parse_output); masking [COMPANY]/[OTHER_n], word-bounded, longest first, whitespace-tolerant, map kept (masking.py); budget with end-only word-boundary truncation and flag (prompt.py:truncate_to_budget); delimiters with a delimiter-in-text refusal; span verbatim check then unmask, drop with reason (spans.py); usable_from via data/publication.py and a row validator (extract.py validate_row); resumable atomic per-item job, new folder per run, input hash/commit/config hash, resume refuses a changed input, symbol master or model; gates for jobs, RAM 3 GB, VRAM 3.2 GB; config four names. All seven PREREG section 5 tests exist.
- c. No pre-registered value changed; no result-dependent change.
- d. Leakage: prompt holds the masked text only (own name, ticker, ISIN masked; others numbered); span is read from what the model saw; a non-verbatim span drops the fact; usable_from uses the publication time and the 19:00 IST cutoff, never a date in the text; no future data.
- e. Paths via config; real backend refuses while LLM_MODEL_REVISION is None, local_files_only, no download; nothing deleted; no write under data/ from code or tests.
- f. Tests read and mutants (span check skipped, repair, unmasked prompt, mid-word truncation, usable_from from text, model not compared on resume) reported killed; TESTER rounds 1-2 findings are fixed in code.
- Ran: pytest tests/test_llm_harness.py tests/invariants/test_llm_boundaries.py -> 79 passed.
