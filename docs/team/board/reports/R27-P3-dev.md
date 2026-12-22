Task: R27-P3 (supervised head and R-GAT; code, invariant tests and a synthetic smoke only)
Role: DEV-B
Branch: r27/prism-p3 (stacked on r27/prism-p2 fde6809 by merge; merge main/P2 again when P2 lands)
Head SHA: e6970a8
Result: PLANNING
Date: 2026-12-16

## Done
- Slice A (0c5683b): prism/head_features.py. z = mean of the frozen encoder's 50 unmasked output tokens for the window ENDING ON T (inclusive); no window (T not a row, < 250 rows, a gap above the gap rule, a NaN price) -> no z and the candidate is dropped, never zero-filled; imputation medians and missing flags from the training fold only (a column with no training value is an error); gain = y / (ATR%_20 x sqrt(h)), NaN where it cannot be computed; winsor p2/p98 from the training fold only. 10 tests. Mutants killed: median over a polluted column (3 tests), wider winsor percentile (1), zero-filled z (1), window ending at T+1 (2).
- Slice B1 (ecb0d4c): prism/head_train.py: ridge (alpha 10 fixed, unpenalised intercept, features as given, NaN refused) and the ListNet top-1 cross-entropy (temperature 1, NaN or mismatched lists refused). 5 tests. Mutants killed: intercept penalised (1), alpha 1 (1), raw-gain target (1), temperature 2 (2).
- CI naming: both P3 test files collect without torch and skip by name; the 25 skips are listed in tests/invariants/ci_expected_skips.txt (LEAD passes --allow-new-skips with the torch reason, as for P2).
- Slice B2 (e6970a8): prism/rgat.py, plain PyTorch only (a test checks the imports are torch only): RGATLayer (one weight and one attention vector pair per edge type, segment softmax over each node's incoming edges per head, self path, residual, layer norm, ELU, dropout 0.2), RGAT (2 layers, hidden 64, 4 heads), HeadModel (score = w.x + b + v.h; w, b from the ridge, v = 0 at step 0, so step-0 scores equal the ridge scores). The edge types are fixed at construction; an extra or a missing type raises, a type is never added or faked; three types run when index_comembership is absent. 11 tests. Mutants killed: softmax over all edges not per destination (7 tests), message to the source node (2), shared relation weight (1), extra edge types tolerated (1), graph_out not zero at start (1), no residual (1).
## Open (NOTE-DEV-B-20261216-p3-warmstart.md)
- A1.1 step 4: a ridge on x (~330 dims) cannot initialise a final layer that follows a 64-dim R-GAT output. I build reading (a): score = w_ridge . x + v . h with v = 0 at start, behind one flag; LEAD/owner to confirm before any fold plan. Ridge feature scaling is also unspecified (I pass x as built, imputed, unscaled, and say so).
## Next
- R-GAT in plain PyTorch (relation-specific attention, 2 layers, hidden 64, 4 heads, ELU, dropout 0.2, residual, layer norm), edge types passed in with a missing type absent, never faked; head training loop (dates shuffled by seed, 30 epochs, AdamW 1e-3 / 1e-4, clip 1.0, 5 runs x 5 seeds), head manifest chained to the encoder manifest, scripts/prism_head.py --smoke on synthetic data, the A1.6 tests (N14, truncation, no LLM/KG import, determinism, no regime gating import).
