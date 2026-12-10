Task: R27-P0
Role: DEV-B
Branch: r27/prism-prereg
Head SHA: 347ae1a35fa965e80f9d425df0e08bf62b70afcb
Result: READY
Date: 2026-12-10

Deliverable: docs/vanta/PRISM_PREREG.md (only file changed; main still eeb7969, no rebase needed).

Commands and results:
- python -m pytest tests/invariants -q -x -p no:cacheprovider: 889 passed (83.89s); the commit's pre-commit run also 889 passed.
- Corpus counts: scratch scripts, read-only; commands pasted in section 2 of the document. Nothing written under data/ or SFP.
- GPU check: nvidia-smi (RTX 3050 Ti, 4096 MiB), torch 2.14.0+cu126 CUDA available. No training, no download.
Tests added / mutation proofs: none (document only). Long job for LEAD: none.

OWNER decisions needed (section 0 of the document):
D1 2027 fold uses the 2026-cutoff encoder (else the 2026 calibration weeks are seen in pretraining).
D2 leave out 2,390 EQ symbols with no adjusted file (corporate actions unknown).
D3 fixed list of 37 index series (v6 says about 40).
D4 A18 material loss: >2% worse held-out loss or rank IC lower by >0.005 (v6 gives none).
D5 PRISM's own forward log, separate from B1's; needs its own plan.
D6 US data is Yahoo via yfinance, mixed adjustment, personal-use terms.

Differences from the brief / for TESTER to check:
- Later-fold epochs frozen at 5 although v6 L861 sets the step budget from the loss curve (both written).
- The supervised head is NOT pre-registered (not on the owner's list); needs an amendment before any labelled run.
- Not verified: US dividend adjustment (inferred from price level); Yahoo terms (general knowledge, not checked online); all GPU time and memory figures are estimates.
- Kill criteria (section 4) are my proposal.
- SignalForge v6 says about 800 tickers/20 years; disk has 803/22 years.

## Round 2 (LEAD review of 47a8234)
- 1.2: mean and std now from unmasked patches only (v6 gives no pretraining normalisation rule to keep); P1 test added to section 6; kill-criterion baseline reworded to match.
- D1 (sections 0 and 3): what B1's 2027 models saw of 2026, the alternative, the trade-off; proposal still recommended.
- One difference from LEAD's wording: the document does not say D1 is stricter than B1. FORWARD_PREREG section 3 says no 2026 label or score goes into B1's 2027 models (2026 is a named validation year only; B1 has no early stopping), so D1 matches B1, and the "before 2027" alternative would be looser than B1.
- Commit's pre-commit run of tests/invariants passed.

## Round 3 (TESTER wording fixes via LEAD)
- Kill criterion 1: baseline (b) = nearest earlier unmasked patch, else nearest later; fixed evaluation mask (seed 0 + series name + window end date); applies to the warm-started encoder (from-scratch only if A18 moves headline folds to it).
- A18: rank IC runs only after the head's amendment; until then held-out loss alone.
- D4: stated as a judgement call.
- Gate constants now cite M4_PREREG section 4 and FORWARD_PREREG section 6 beside v6 L1329-1333.
- Index names: 236 exact, 231 ignoring case and spacing (my earlier figure used the latter); not names added since. Checked both ways: same 37 selected.
- Pre-commit tests/invariants passed.
