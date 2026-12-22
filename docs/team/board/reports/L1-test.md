Task: L1
Role: TESTER
Branch: tester/L1-r2 (from llm/l1-harness 13ff0d9)
Head SHA: 13ff0d9 (round 2). Tester branch SHA: b33b74b (13ff0d9 + tests/test_L1_tester.py, 67 tests), nothing pushed. Supersedes tester/L1-r1 (69a3edc, for 9fd2632) and tester/L1.
Date: 2026-12-16
Result: APPROVED

APPROVED at 13ff0d9: F5, the last open finding, is fixed and verified on the real-backend path; the four round-1 fixes still hold; every mutant on the changed code is killed. Not exercised, by design: the real model (LEAD's first run).

## Round-1 finding, status
F5 LOW (resume model check skipped on the real-backend path): FIXED. `--resume` now builds the backend first (injected, fake or the one from config) and then compares id, revision and adapter hash with run.json's model. Verified through a stand-in real backend: a different revision, a different model id and a different adapter hash each give exit 3 and leave events.jsonl byte-for-byte as it was; the same model resumes and finishes (exit 0, more events); `--resume --dry-run` on a run of a real model is refused; if the real backend cannot be built, nothing is written. My xfail turned into a pass; the mark is removed.
Everything fixed in round 1 (whitespace-split names masked, duplicate ids refused, prompt-level secret check, symbol-master hash on resume) still passes.

## Findings
None new.
INFO (unchanged): masking matches whitespace gaps only (a zero-width space or a hyphen inside the company name still reaches the prompt); the model is loaded before the mismatch is detected, so a wrong-model resume pays the load time and VRAM before refusing; span minimum length, scrubber refusal rate on real text, the O(n^2) checkpoint rewrite and the unverified real token count are as before.

## Commands and results (detached at 13ff0d9, then my branch)
- python -m pytest tests/test_llm_harness.py tests/invariants/test_llm_boundaries.py tests/test_L1_tester.py -q: 146 passed in 2.29s.
- My file three runs: 67 passed each time (under 2 s).
- Pre-commit hook on my commit passed the invariant suite.
- Nothing written under data\ or logs\jobs\; labels never opened; no model, no network.

## Mutants killed (scratch edits, restored by git checkout, tree clean)
Model comparison removed (4 tests); adapter hash ignored (3 tests); revision ignored (3 tests). Round-1 mutants (literal-space masking, whole-text secret check, duplicates allowed, master hash unchecked, prompt-level scrub removed) remain killed.

## For LEAD
- L1 (13ff0d9) can merge with tester/L1-r2 (b33b74b), then L2 (6e5bfbe, approved) with tester/L2-r1, then L3 (547cbf5, approved) with tester/L3-r1. DEV-A could not rebase L2 and L3 onto the fixed L1 (permission layer); they only add new files, L3 one config.py line, and L1's `labels_` scan passes with L3 after its rename.
- Open items elsewhere are LOW pins: L2 F5/F6, L3 F6, K2 F2, plus yours (real runs).
