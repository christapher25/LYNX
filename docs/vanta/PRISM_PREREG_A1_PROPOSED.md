# PRISM_PREREG amendment A1 (PROPOSED): supervised head, R-GAT, seeds, evaluation against B1, kill rules

Status: **PROPOSED by LEAD on 2026-12-15. NOT APPROVED.** Drafted on the owner's order so that DEV-B is not blocked after P2. On approval it is appended to `PRISM_PREREG.md` as section 8, "Amendment A1", and committed **before** any run that reads a label (PRISM_PREREG §4 and §7). Until then it binds nothing. Points marked **(O-n)** are LEAD's proposals; approving A1 approves them.

Sources:
- v6 §8.2 (R-GAT), §9.2 (VN-ListNet: warm start, then ListNet), §9.3 (gate);
- `PRISM_PREREG.md` §1-4 (the frozen encoder, folds, evaluation, existing kill rules);
- `M4_PREREG.md` (B1, the bar), `docs/kg/KG_DESIGN.md` (edge data, PROPOSED).

## A1.1 What sits between the encoder and the gate

```
250-day window -> frozen fold encoder (PRISM_PREREG §1) -> z (256)   ┐
M4's 37 inputs for the same (symbol, T), published-by rule           ┼-> node features x (293)
                                                                     ┘
x on the decision date's candidate graph -> 2-layer R-GAT -> h (64) -> linear -> score
training: (1) warm start: ridge on x -> label; (2) ListNet on the R-GAT, initialised from the ridge
```

1. **Encoder.** The fold's checkpoint, **frozen** (O-1): no fine-tuning of the encoder, so N14 lineage stays simple.
   - z is the mean of the 50 output tokens, with no mask.
   - The window is the 250 sessions ending at T, normalised as in PRISM_PREREG §1.2.
   - A symbol with no complete window has no z, so it is not a candidate (same as B1's history requirement).
2. **Node features.** x = [z, M4's 37 inputs].
   - Missing inputs stay NaN plus their flags, as in M4.
   - For the network, NaN goes to the training-fold median **with a missing flag appended** (O-2). The median is computed on the training fold only. That is a stated, flagged imputation, not a silent zero-fill.
3. **Labels.** **Exactly M4's labels** (hold-to-horizon net executable labels, impact floor costs, the same candidates and folds) (O-3).
   - v6 §9.1 describes ATR stop and target labels, but the bar is B1 on M4's labels. A different label would make the comparison meaningless.
   - **Gain** for ListNet = y / (ATR%_20 × √h), winsorised at the 2nd and 98th percentiles of the training fold only (v6 §9.2).
4. **Warm start** (v6 §9.2 step 1): ridge regression of the gain on x, alpha 10 (fixed, no search). Its coefficients initialise the final linear layer, and the R-GAT layers start at identity-like initialisation (residual connections).
5. **Fine-tune** (v6 §9.2 step 2): ListNet (Plackett-Luce top-1) cross-entropy between softmax(scores) and softmax(gain) within each decision date's candidate list, temperature 1.
6. **Regime soft gating** (v6 §9.2 step 4) is **not** included (O-4). It is reported as a later ablation, so that A1 stays the smallest model that tests the encoder and the graph. The forward HMM rule in CLAUDE.md applies if it is added.

## A1.2 R-GAT

- Nodes: the decision date's candidates. Edges are rebuilt **monthly from trailing data only**, valid on T if valid_from ≤ T ≤ valid_to (KG_DESIGN §2).
- **Four edge types** (owner), with no other edge types:

| Edge | Source | Status on 2026-12-15 |
|---|---|---|
| same_sector | KG_DESIGN §3 (announcement INDUSTRY history, GAP-1) | buildable from data on disk once KG step 1 is merged |
| same_promoter_group | verified rows of `PROMOTER_GROUPS_TEMPLATE.csv` | needs the team to fill and verify the CSV |
| corr_knn | top 8 by 120-session return correlation, excluding same-sector pairs, from adjusted closes up to the month's first session | buildable now (prices only) |
| index_comembership | dated Nifty-family constituents | **GAP-2: no historical constituent data on disk** |

- **(O-5) A missing edge type is run as absent, never faked.** If index_comembership is still unavailable when P3 starts, the R-GAT runs with the other three types and the report says so. Adding it later is a new amendment, and it is never used on folds already scored.
- **Fixed architecture:** 2 layers (v6), hidden size 64, 4 attention heads, one relation-specific weight per edge type (R-GAT), ELU, dropout 0.2, residual connections, layer norm. No search over any of these.
- **Training:** AdamW lr 1e-3, weight decay 1e-4, 30 epochs over the fold's decision dates (shuffled by date), no early stopping (the last epoch is used), gradient clip 1.0.

## A1.3 Seeds and runs

- Encoder seed 0 per fold, as frozen.
- **The head mirrors B1** (O-6): **five runs per horizon, each the mean of 5 models with seeds 5r to 5r+4** (25 fits per fold and horizon). The seed drives initialisation, dropout and date order.
- **Time estimate (not measured):** about 3 to 10 min per fit on the laptop GPU, so about 1.5 to 4 h per fold and horizon. P3's smoke run measures it, and P3's job plan sets the schedule.

## A1.4 Evaluation against B1

Unchanged from PRISM_PREREG §4, restated for the head:
- the same candidates, labels, costs, impact floor, folds, arms (a), (b) and (c) and the ungated top 10;
- h = 20 and h = 60 judged, h = 5 reported;
- gate q = 0.30, tau 26 weeks, ESS floor 200, cap 10, 52-week window; five runs; M4's five criteria.

On the historical folds (2016-2025), under the heading "heavily reused period, not confirmatory":
- per-year net return per published signal, FDR, publish rate and worst-year FDR, for PRISM and B1 side by side;
- rank IC per fold.

**Ablations reported (not judged):**
- A14: the same head and R-GAT with z removed, i.e. no pretraining;
- G0: z plus inputs with no graph (an MLP of the same width);
- G-k: each edge type removed in turn;
- A18 rank IC: this head on the from-scratch encoders of folds 2017, 2021 and 2025, which completes D4's second clause.

**Forward:** PRISM's own log (D5) needs its own plan and approval, as already frozen.

## A1.5 Kill rules

PRISM_PREREG §4 rules 1 to 4 stand unchanged. A1 adds:

5. **Validation futility (before any test year is scored):** if the seed-mean rank IC of the head on the **validation years** of the 2016-2025 folds, averaged across folds, is at or below 0 at both h = 20 and h = 60, the test years are not scored and PRISM stops. Validation years are the folds' own; no test data is read.
6. **The graph is not a kill.** If G0 matches or beats the R-GAT, that is reported as "the graph adds nothing", and the R-GAT stays as registered. Changing it after seeing that result is forbidden by §7.
7. **A14 is not a kill on its own.** If the model without pretraining matches PRISM, pretraining contributes nothing, and that is reported. Rule 2 (historical futility against B1) is what can kill.

## A1.6 Invariant tests the head adds (written before P3 code)

- N14 for the head: the head of fold k trains only on decision dates whose labels matured before fold k's test start minus the embargo.
- Edges at T use only data up to T. Truncation: scores at T are identical with future rows appended.
- Winsorisation and median imputation use training-fold statistics only (test: changing a test-fold value changes nothing in the fitted constants).
- A candidate with no full encoder window is absent, never zero-filled.
- Scores are identical whether or not the LLM or KG exist (no LLM in the decision path). Event features enter only through a later amendment.
