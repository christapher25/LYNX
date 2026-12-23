# PRISM pretraining: pre-registration (R27-P0)

Status: **APPROVED by the owner on 2026-12-10**, with D1-D6 as proposed in section 0. D6 carries the owner's condition: the Yahoo-sourced US data is for local unlabelled pretraining only, never committed or redistributed, and before any commercial release ablation A4 decides whether it stays. Nothing has been built, trained or downloaded. From this commit on, nothing below may change except by an amendment under section 7.

Authority: the owner's order of 2026-12-10 (brief `R27-P0`). "v6 Lnnn" means line nnn of `docs/LYNX-v6-Final-Architecture-and-Setup-Documentation.txt`. "owner" means the owner's frozen list. "fixed here" means v6 and the owner leave it open, so this document sets it once, with a reason and with no search.

Boundaries (owner): nothing in PRISM touches the `vanta/` results, the M1-M4 reports, `docs/vanta/FORWARD_PREREG.md` or the forward log. CLAUDE.md "Forbidden" applies: no pretraining across a fold boundary, a cutoff for every fold's encoder (N14), no architecture search, no LLM in the decision path.

## 0. Points the owner must decide before P1

Each has a proposed value in the text. Approval of this document approves them.

| # | Point | Proposed | Section |
|---|---|---|---|
| D1 | The encoder used by the 2027 fold: cut off before 2026 (proposed), or before 2027 (the fold rule applied as it stands) | before 2026, so the 2026 calibration weeks are unseen, as they are by B1's models | 3 |
| D2 | NSE symbols with no adjusted-price file (2,390 of 5,522) | left out of the corpus | 2 |
| D3 | Which "about 40" index series | a fixed list of 37 | 2 |
| D4 | The A18 "material loss" threshold, which v6 does not give | held-out loss worse by more than 2%, or (once the head is registered) rank IC lower by more than 0.005; a judgement call | 4 |
| D5 | PRISM's own forward log (the B1 log may not be touched) | a separate log, approved separately | 4 |
| D6 | The US data's source and terms (Yahoo through `yfinance`, mixed adjustment) | use it, unlabelled, local only | 2 |

## 1. Design

### 1.1 Frozen by the owner (v6 agrees)

| Item | Value | Source |
|---|---|---|
| Model | patch transformer: 6 layers, d_model 256, 8 heads | owner; v6 L825-827 ("about 5 million parameters") |
| Patch | 5 trading days | owner; v6 L804-806 |
| Mask | 40% of patches, chosen at random | owner; v6 L805-806 |
| Loss | mean squared error on masked patches only | owner; v6 L806-808 |
| Windows | 250 days, stride 5 | owner; v6 L820 |
| Split | per fold, by time, with an embargo | owner; v6 L833-839 |
| Warm start (WFP) | fold k continues from fold k-1's checkpoint, with a 20% replay of older sequences | owner; v6 L841-861 |
| Lineage test | N14 | owner; v6 L863-865, L1664-1668 |

### 1.2 Fixed here

| Item | Value | Reason |
|---|---|---|
| Input per day | 5 values: log(open/prev close), log(high/prev close), log(low/prev close), log(close/prev close), log(1+volume); plus 1 volume-missing flag | v6 L810-812 names price and volume coupling; returns do not depend on the price scale |
| Missing volume | volume that is missing or 0 sets the flag; the volume entry is held at 0 only where the flag is 1, and is left out of the loss | CLAUDE.md forbids unmarked zero-fill |
| Delivery, F&O, flows | not used in pretraining | the US series have none |
| Normalisation | per window and per step, after the mask is drawn: each of the 5 values has a mean and standard deviation (floor 1e-6) computed from the **unmasked** patches only; they are applied to the whole window, masked targets included, then clipped to [-5, 5]. With no mask (inference), all 50 patches are unmasked. If no unmasked day has volume, the whole window's volume is flagged missing and left out of its loss | statistics over all 50 patches would put the masked patches' level and scale into the visible inputs and make reconstruction easier than intended; it also sees nothing past the window's end; the clip limits bad ticks |
| Window | 250 rows of the 6 values (251 closes) = 50 patches of 5 | owner's 250 and 5 |
| Gap rule | a series is split where two rows are more than 30 calendar days apart | a window should not join two unrelated periods |
| Stride anchor | window ends every 5 rows from the start of each series | owner's stride 5; deterministic |
| Patch embedding | linear, 30 values to 256 | standard for a patch transformer |
| Positional encoding | learned, 50 positions | fixed window length |
| Mask handling | a masked patch's embedding is replaced by one learned mask token; the encoder sees all 50 positions | simplest form; no separate decoder |
| Masked patches | exactly 20 of 50 per window, drawn again at every step | 40% |
| Blocks | pre-norm, GELU, feed-forward width 1024, dropout 0.1 | 4 x d_model gives about 4.77 million parameters, matching v6's "about 5 million" |
| Output head | linear, 256 to 30; used for pretraining only | |
| Optimiser | AdamW, betas (0.9, 0.95), weight decay 0.05, gradient clip 1.0 | common for masked reconstruction |
| Learning rate | first fold: peak 3e-4; later folds: peak 1e-4; linear warm-up over 5% of the steps, then cosine to 0 | a warm start continues and does not restart |
| Optimiser state | reset at each fold; only model weights carry over | one rule that needs no stored optimiser |
| Batch size | 512 windows | fits the memory budget in section 5 |
| Epochs | first fold 10; later folds 5 over (new windows + replay) | v6 L861 sets the step budget "at Stage 21 from the loss curve". The frozen value is a fixed epoch count, so that no budget is chosen after seeing a curve |
| Replay | 20% of the windows eligible at the previous cutoff, drawn uniformly without replacement, once per fold | owner; v6 L858-860 |
| Precision | fp16 mixed precision | owner's brief; 4 GB card |
| Seed | one encoder seed (0) per fold; it drives initialisation, replay, masking and order | budget; downstream seed counts are not set here |
| Early stopping | none; the last epoch is the checkpoint | no validation-based choice inside pretraining |

Where v6 and the owner differ:

- **Hardware.** v6 L777 and L328 place pretraining on a cloud T4. The owner's plan, **frozen here**, is the local RTX 3050 Ti.
- **Later-fold budget.** v6 L861: fixed at Stage 21 from the loss curve. **Frozen here:** 5 epochs.

## 2. Corpus on disk (read-only counts, 2026-12-10)

A "window" is 250 daily rows with a prior close, stride 5. Counts are before any fold cutoff.

| Corpus | Path | Series | Rows | Date span | Windows |
|---|---|---|---|---|---|
| NSE adjusted | `config.ADJUSTED_PRICES_DIR` (`data/processed/adjusted/*.parquet`) | 3,132 (2,989 with 250 rows or more) | 7,941,176 | 1994-11-03 to 2026-12-07 | 1,436,643 |
| US (SignalForge) | `SIGNALFORGE_OHLCV_DIR` (P1 adds it to `config.py` from `.env`) | 803 (802 with 250 or more) | 3,909,283 | 2004-01-02 to 2026-05-29 | 742,200 |
| NSE indices (the 37 below) | `data/raw/indices/*.parquet` | 37 | 103,315 | 2012-02-21 to 2026-12-09 | 16,673 before the last cutoff (section 3) |

The NSE and US window counts in this table ignore the gap rule and the prior-close row, so P1's counts will be slightly lower.

### NSE

- Columns used: `DATE`, `ADJ_OPEN`, `ADJ_HIGH`, `ADJ_LOW`, `ADJ_CLOSE`, `ADJ_VOLUME`. Series `EQ` only (that is what the files hold). The previous close is the previous row's `ADJ_CLOSE`.
- A later split multiplies a whole earlier window by one factor. Log returns and the per-window normalisation remove it, so later corporate actions do not leak into a window.
- Raw bhavcopy (7,982 daily files, 1994-11-03 to 2026-12-09) holds 5,522 `EQ` symbols and 10,171,333 rows. **2,390 of them have no adjusted file** (2,226,299 rows, 348,805 windows): Stage 4 writes a file only for symbols with a corporate-action file. Their actions are unknown to us, so an unadjusted split could sit inside a window. **Proposed (D2): leave them out.**
- v6 L815 expects "about 1,500 tickers"; the disk holds more.

### US (SignalForge) at `C:\Users\chris\PycharmProjects\SFP\data\raw\ohlcv\` (read only, never written)

- Columns: `date, open, high, low, close, volume, adj_close, ticker`; the same set in all 803 files.
- No duplicate dates, no gap over 10 days, no missing or non-positive open, high, low or close. 4,563 rows have zero volume (treated as missing). 105 daily close moves exceed 50% (kept; the clip in 1.2 limits them).
- 560 series start in 2004; 590 start by 2006.
- **Adjustment: not uniform.** `adj_close` is empty in 3,904,464 of 3,909,283 rows; it is filled only in the last days (every file is empty up to 2026-05-19 or 05-20). The fetcher (`SFP\pipeline\fetch_ohlcv.py`) calls Yahoo through `yfinance` with `auto_adjust=False`. The level of old `close` values (AAPL 0.319 on 2004-01-02) shows they are split-adjusted, and suggests dividend adjustment too; this is an inference, not verified. P1 uses `open, high, low, close` and ignores `adj_close`. Returns inside a window are unaffected by a constant scale; an unadjusted break would show as one large move.
- **Provenance and terms:** Yahoo Finance data, collected by the owner's SignalForge project. Yahoo's terms limit use to personal use and no redistribution (from general knowledge; not checked online). The data is used unlabelled (v6 L576), stays on this machine and is never committed or copied into LYNX.
- The tickers come from a 2026 constituent list, so the set has survivor bias. For unlabelled pretraining this is accepted and recorded.
- v6 L576 says "about 800 tickers, 20 years": 803 tickers and 22 years on disk.

### Index series (D3)

v6 L815 says "about 40 index series". The folder holds 236 names as written (231 if case and spacing are ignored; the rule selects the same 37 either way). Rule used once, now frozen as this list: names with at least 2,700 sessions on 2026-12-10, without India VIX, bond, rate, total-return, price-return, inverse, leverage, futures, arbitrage, dividend-point and USD series.

Nifty 50, Nifty 100, Nifty 200, Nifty 500, Nifty Next 50, Nifty Midcap 50, Nifty Midcap Liquid 15, Nifty Alpha 50, Nifty High Beta 50, Nifty Low Volatility 50, Nifty100 Equal Weight, Nifty100 Liquid 15, Nifty50 Value 20, Nifty Dividend Opportunities 50, Nifty Growth Sectors 15, Nifty Shariah 25, Nifty50 Shariah, Nifty500 Shariah, Nifty Auto, Nifty Bank, Nifty CPSE, Nifty Commodities, Nifty Energy, Nifty FMCG, Nifty Financial Services, Nifty IT, Nifty India Consumption, Nifty Infrastructure, Nifty MNC, Nifty Media, Nifty Metal, Nifty PSE, Nifty PSU Bank, Nifty Pharma, Nifty Private Bank, Nifty Realty, Nifty Services Sector.

The list was chosen by present-day history length. This affects only which unlabelled series are used.

### Commands run

Run from the worktree with the main venv python and `-I`. All open files for reading only.

```
# series, rows, span, windows
pq.read_table(f, columns=["DATE"])            for f in data/processed/adjusted/*.parquet
pq.read_table(f, columns=["SYMBOL","SERIES"]) for f in data/raw/bhavcopy/*.parquet   # SERIES == "EQ"
pd.read_csv(f)                                for f in SFP/data/raw/ohlcv/*.csv
pd.read_parquet(f, columns=["INDEX_NAME","DATE","CLOSE","VOLUME"]) for f in data/raw/indices/*.parquet
windows(n) = 0 if n < 250 else (n - 250)//5 + 1                        # the first table
cutoff(Y)  = sessions[sessions.searchsorted(Y-01-01) - 60]             # sessions = bhavcopy file dates
eligible   = sum over series of (sorted_dates[250::5] < cutoff(Y))     # section 3
index list = names with >= 2700 rows not matching VIX|G-?sec|Rate|\bTR\b|\bPR\b|Inverse|Leverage|Futures|Arbitrage|Dividend Points|USD
```

## 3. Folds and leakage rules

**Folds** are M4's (rolling: 4 years train, 1 validate, 1 test): test years 2015 to 2025. 2016 to 2025 are judged; 2015 is scored because it supplies the first calibration window. Then the 2027 fold that the forward period needs.

**Cutoff.** For test year Y, the cutoff is the NSE session 60 sessions before the first session of Y (60 is the longest label horizon; v6 L1234-1236). A window is eligible only if its **last** date is strictly before the cutoff. US and index windows use the same calendar date.

The counts below do not apply the gap rule, so P1's will be slightly lower.

| Test year | Cutoff | NSE | US | Index | Eligible windows | New since previous |
|---|---|---|---|---|---|---|
| 2015 | 2014-09-29 | 639,196 | 300,347 | 160 | 939,703 | all (from scratch) |
| 2016 | 2015-10-05 | 696,625 | 335,563 | 256 | 1,032,444 | 92,741 |
| 2017 | 2016-10-05 | 754,610 | 371,255 | 354 | 1,126,219 | 93,775 |
| 2018 | 2017-10-05 | 813,739 | 407,148 | 1,987 | 1,222,874 | 96,655 |
| 2019 | 2018-10-03 | 872,223 | 443,681 | 3,800 | 1,319,704 | 96,830 |
| 2020 | 2019-10-03 | 932,752 | 480,678 | 5,613 | 1,419,043 | 99,339 |
| 2021 | 2020-10-07 | 993,448 | 518,919 | 7,497 | 1,519,864 | 100,821 |
| 2022 | 2021-10-06 | 1,054,278 | 557,726 | 9,313 | 1,621,317 | 101,453 |
| 2023 | 2022-10-06 | 1,119,883 | 596,691 | 11,161 | 1,727,735 | 106,418 |
| 2024 | 2023-10-04 | 1,189,670 | 636,059 | 12,976 | 1,838,705 | 110,970 |
| 2025 | 2024-10-04 | 1,259,434 | 675,825 | 14,824 | 1,950,083 | 111,378 |
| 2026 cutoff (used for 2027) | 2025-10-06 | 1,335,748 | 715,813 | 16,673 | 2,068,234 | 118,151 |

**The 2027 fold (D1).** The forward log's gate calibrates 2027 on scores for 2026 weeks made by the 2027 models (`FORWARD_PREREG` section 3; approved by the owner, OWNER item P).

- **What B1 saw of 2026.** 2026 is the validation year of B1's 2027 fold (train 2022-2025). `FORWARD_PREREG` section 3 records that B1 uses no early stopping, so no 2026 label or score goes into those models, and their 2026 scores are out of sample.
- **Proposed (recommended):** the 2027 fold uses the checkpoint with the 2026 cutoff (2025-10-06). The encoder then does not train on 2026 either, so PRISM's 2026 calibration scores are out of sample in the same way as B1's. No 2027 checkpoint is trained. N14 holds for 2027.
- **Alternative:** the fold rule applied as it stands, a cutoff 60 sessions before 2027. It is also within N14 and gives the encoder about one more year of prices. But the encoder would have trained on the 2026 weeks it is then calibrated on: calibration scores could look unlike live ones, and PRISM would use 2026 where B1's models do not.
- **Trade-off:** the proposal gives up the most recent year of unlabelled data for a calibration set that is comparable with live weeks.

**Replay** is drawn only from windows eligible at the previous cutoff, so it is older than the current cutoff by construction.

**N14.** Every ancestor of a fold's encoder checkpoint has a data cutoff no later than that checkpoint's cutoff, and that cutoff is at or before the fold's test start minus the embargo. A checkpoint whose lineage contains a later cutoff is rejected (v6 L1664-1668, L1555-1560).

**Lineage record.** Beside each checkpoint, a manifest holds: fold, cutoff date, SHA-256 of the weights file, SHA-256 of the parent's manifest (none for the first), a hash of the input file list with sizes and content hashes, the eligible window count, the maximum window end date actually fed to the model, code commit, config hash and seed. A verifier walks the chain to the root, rechecks every hash and every date, and refuses on any failure. v6 L863-865 records the lineage in MLflow; the same fields are logged there when MLflow is available, and the manifest chain is the record that N14 tests. No new dependency is added without the owner.

## 4. Evaluation

**What this pre-registration covers:** the encoder. The supervised head and anything else between the encoder and the gate (v6 L1056 onward) are **not** fixed here; they need their own committed amendment before any run that reads a label.

**The bar is B1 as in M4** (v6 L1329-1333; the constants below are from `M4_PREREG.md` section 4 and `FORWARD_PREREG.md` section 6): the same candidates, labels, costs, impact floor, folds, arms (a), (b), (c) and ungated top 10; h = 20 and h = 60 judged, h = 5 reported; q = 0.30, tau = 26 weeks, ESS floor 200, cap 10, 52-week window; five runs; and the same five criteria as `M4_PREREG.md` section 4 (as `FORWARD_PREREG.md` section 6 applies them).

**Historical folds** (2016-2025) are run and reported under the heading **"heavily reused period, not confirmatory"**.

**The forward log is the deciding test (owner).** The existing log holds B1 only and may not be touched. **Proposed (D5):** PRISM gets its own log, in its own folder, under the same rules (decision deadline, hash chain, one judgement after 52 matured weeks, no interim results), compared with the B1 log over the same weeks. Building and starting it needs its own plan and the owner's approval. If it starts later than B1's log, only the shared weeks are compared.

**Named ablations (v6 L1395-1400):**

- **A17:** gate calibration on all scored candidates (FCC) against published names only. Reported; FCC stays either way.
- **A18:** warm-started against from-scratch pretraining on three folds. Frozen folds: 2017, 2021, 2025. These test-year data are reused history.
  - **Held-out loss:** windows ending in the test year, loss counted only on masked patches inside the test year, no training. The mask is fixed: 20 of 50 positions per window, drawn once from seed 0 with the series name and window end date, and the same for every encoder and baseline compared.
  - **Downstream rank IC:** needs the supervised head, which this document does not register. It is run only after the head's own amendment is committed. Until then A18 is judged on held-out loss alone.
  - **Proposed threshold (D4):** a material loss is a mean held-out loss of the warm-started encoder more than 2% worse than from-scratch, or, once rank IC is run, a mean rank IC lower by more than 0.005. Both numbers are a judgement call fixed here; no measurement lies behind them. A material loss means v6 L875-878: from-scratch training on the headline folds only, reported with the reduced fold count.

**Also required by v6:** A14 (remove pretraining; tested against B1, L1386).

**What kills PRISM** (any one):

1. **Pretraining learns nothing:** on any A18 fold the warm-started encoder's mean held-out loss (as under A18, same fixed mask and positions) is not below both (a) predicting 0 for every masked value (the mean of the unmasked patches) and (b) predicting each masked patch by the nearest earlier unmasked patch, or by the nearest later one where there is no earlier one. The from-scratch encoders are reported, not judged by this rule, unless A18 moves the headline folds to from-scratch training; then it applies to them.
2. **Historical futility:** at both h = 20 and h = 60, PRISM's seed-mean net return per published signal is below B1's in arm (a) **and** its seed-mean FDR is above 0.35. Historical folds can kill; they can never confirm.
3. **Forward:** at both judged horizons, the PRISM log fails the five criteria, or its net return per published signal is not above B1's over the same weeks.
4. **N14 or any invariant fails** and cannot be fixed without changing a frozen value: the run is void.

A kill is reported as a result. No value in this document is retuned after any of them.

## 5. GPU and time budget: RTX 3050 Ti Laptop, 4 GB

Checked: `nvidia-smi` shows 4,096 MiB (driver 617.42); `torch` 2.14.0+cu126 reports CUDA available. Everything below is an **estimate** that P2's smoke run will measure.

- **Parameters:** about 4.74 M in the 6 blocks (attention 0.26 M and feed-forward 0.53 M per block) plus about 0.03 M for embedding, positions, mask token and head: **about 4.8 M**.
- **GPU memory at batch 512, fp16:** about 2.4 MB of activations per window, so about 1.2 GB; weights, gradients and AdamW state about 0.1 GB; CUDA context and fragmentation about 0.8 GB. **About 2.1 GB**, under the 3.2 GB limit.
- **Work per window:** about 0.49 GFLOP forward, about 1.5 GFLOP with the backward pass.
- **Speed:** at an assumed 1.5 TFLOP/s sustained, about **1,000 windows/s**; a laptop that throttles may give 400/s.

| Work | Windows processed | At 1,000/s | At 400/s |
|---|---|---|---|
| First fold (2015), 10 epochs | 9.4 M (about 16 min per epoch at 1,000/s) | 2.6 h | 6.5 h |
| One later fold, 5 epochs over 0.28-0.51 M windows | 1.4-2.5 M | 23-42 min | 1-1.8 h |
| All 11 later folds | 21.4 M | 6.0 h | 15 h |
| A18 from-scratch (2017, 2021, 2025), 10 epochs | 46 M | 13 h | 32 h |
| **Total** | **about 77 M** | **about 22 h** | **about 53 h** |

**When it may run:** only when `run_job.py status data_refresh` and `status data_refresh_daily` show no running data job, never from 20:30 to 23:00, and never while another data job holds RAM. Long runs follow the project's job rules (the main checkout, LEAD). A checkpoint is written every epoch so a run can stop before the window and resume. If the smoke run shows under 3.2 GB cannot hold batch 512, the batch size is the one value that may be lowered (to 256 or 128, with the same number of epochs), by an amendment.

## 6. Data pipeline outline for P1

- One array per series, `float16`, shape (rows, 6), holding the raw (not yet normalised) daily values, with a parallel date array. About 12 M rows x 6 x 2 bytes is about 150 MB.
- Lazy windowing: an index of (series, start row) pairs; each window is cut and normalised in `float32` when its batch is built. Windows are never all materialised.
- The fold split is applied to the index: a pair is included only if the window's last date is before the cutoff.
- Reads only. Output goes to a new PRISM folder under `config.py`; the US folder comes from `.env` as `SIGNALFORGE_OHLCV_DIR` and is never hard-coded.
- Tests P1 writes first, each shown to fail on a deliberately broken version:
  - a window whose last date is on or after the cutoff is refused (US and NSE);
  - a chain with an ancestor cutoff later than a descendant's, or than the fold's, is rejected (N14);
  - a changed weights file or manifest breaks the chain;
  - normalisation of a window does not change when rows after it change, or when the whole price history is multiplied by a constant;
  - changing only the raw values of masked patches leaves the visible normalised inputs unchanged;
  - missing volume is flagged and left out of the loss;
  - replay contains no window newer than the previous cutoff.

## 7. Not pre-registered, and how things change

Not fixed here: the supervised head and its training; the graph network (R-GAT) and its edges; knowledge-graph, news and delivery inputs; ablations A4 to A8; the PRISM forward log; inference scheduling.

Any change to a frozen value, and any item above before it is used, needs a numbered amendment section appended here, with the reason and the effect on earlier results, approved by the owner and committed **before** use, as `FORWARD_PREREG.md` section 9 does. A value is never changed after the result it affects has been seen.

## 8. Amendment A1 (APPROVED by the owner on 2026-12-15): supervised head, R-GAT, seeds, evaluation against B1, kill rules

Approved with one addition (A1.2a). Committed before any run that reads a label.

Sources:
- v6 §8.2 (R-GAT), §9.2 (VN-ListNet: warm start, then ListNet), §9.3 (gate);
- `PRISM_PREREG.md` §1-4 (the frozen encoder, folds, evaluation, existing kill rules);
- `M4_PREREG.md` (B1, the bar), `docs/kg/KG_DESIGN.md` (edge data, PROPOSED).

### A1.1 What sits between the encoder and the gate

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

### A1.2 R-GAT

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

### A1.2a Declared before any run (owner's addition, 2026-12-15)
**If index_comembership edges are not ready when the R-GAT is first run, it runs with exactly three edge types (same_sector, same_promoter_group, corr_knn) for every fold and horizon of that run.** This is declared here, before any run. The fourth type is added only by a later amendment, and never to folds already scored. If same_promoter_group has no verified rows when the run starts, the same rule applies to it, and the run report states the edge types used.

### A1.3 Seeds and runs

- Encoder seed 0 per fold, as frozen.
- **The head mirrors B1** (O-6): **five runs per horizon, each the mean of 5 models with seeds 5r to 5r+4** (25 fits per fold and horizon). The seed drives initialisation, dropout and date order.
- **Time estimate (not measured):** about 3 to 10 min per fit on the laptop GPU, so about 1.5 to 4 h per fold and horizon. P3's smoke run measures it, and P3's job plan sets the schedule.

### A1.4 Evaluation against B1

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

### A1.5 Kill rules

PRISM_PREREG §4 rules 1 to 4 stand unchanged. A1 adds:

5. **Validation futility (before any test year is scored):** if the seed-mean rank IC of the head on the **validation years** of the 2016-2025 folds, averaged across folds, is at or below 0 at both h = 20 and h = 60, the test years are not scored and PRISM stops. Validation years are the folds' own; no test data is read.
6. **The graph is not a kill.** If G0 matches or beats the R-GAT, that is reported as "the graph adds nothing", and the R-GAT stays as registered. Changing it after seeing that result is forbidden by §7.
7. **A14 is not a kill on its own.** If the model without pretraining matches PRISM, pretraining contributes nothing, and that is reported. Rule 2 (historical futility against B1) is what can kill.

### A1.6 Invariant tests the head adds (written before P3 code)

- N14 for the head: the head of fold k trains only on decision dates whose labels matured before fold k's test start minus the embargo.
- Edges at T use only data up to T. Truncation: scores at T are identical with future rows appended.
- Winsorisation and median imputation use training-fold statistics only (test: changing a test-fold value changes nothing in the fitted constants).
- A candidate with no full encoder window is absent, never zero-filled.
- Scores are identical whether or not the LLM or KG exist (no LLM in the decision path). Event features enter only through a later amendment.

### A1.7 Clarifications (owner decision 2026-12-16 12:40; no frozen value changed)

**C1. NSE window count (section 2 table).**
- The table's NSE figure counted windows without the frozen gap rule (section 1.2: a window may not span a gap over 30 calendar days) and without the prior-close row.
- Recomputed by LEAD on 2026-12-16, on the same files, for all dates:

| Count | NSE windows |
|---|---|
| Table's formula on all rows | 1,438,838 |
| Without the prior-close row | 1,438,256 |
| Series split at gaps over 30 days | 1,220,071 |
| P1's index (`prism/windows.py`) | 1,218,852 |

- The difference is the gap rule: NSE series have suspension and pre-listing gaps; US and index counts match the table exactly.
- **The frozen 30-day gap rule governs; the table's figure was wrong.** Fold counts reported for runs are P1's.

**C2. Warm start of the head (A1.1 step 4).**
- A ridge on x (about 330 dimensions with missing flags) cannot initialise a final linear layer that reads h (64 dimensions).
- **Reading (a), approved:** score_i = w_ridge · x_i + v · h_i.
  - w_ridge is initialised from the ridge (alpha 10) and then trained.
  - v (64 -> 1) is initialised to **zero**, so step-0 scores equal the ridge scores exactly.
  - ListNet then trains both paths. The R-GAT layers keep their identity-like (residual) initialisation.
- **Ridge features** are standardised with means and standard deviations from the **training fold only**. Missing flags are left as 0/1, unstandardised. The same constants apply at inference.
- The G0 (no graph) and A14 (no z) ablations use the same construction with the corresponding path removed.

**C3. "Shuffled by date" (A1.2 training).**
- The epoch order of the fold's decision dates is shuffled by the run seed.
- One decision date (its whole candidate list) is one ListNet gradient step, a batch of one date.

C2 and C3 are committed before any real fold of P3 runs.

### A1.8 Clarification (owner decision D-1, 2026-12-22; no frozen value changed, no real fold has run)

**C4. The graph network's input is standardised too.** C2 named only the ridge features. The R-GAT reads the same features, so it uses the same standardised values.
- One set of training-fold constants, from the training rows whose label is already known, serves both paths. The same constants apply at inference. Missing flags stay 0/1.
- A feature that is constant in the training fold is centred and not scaled.
- The standard deviation is the population one (ddof 0).

### A1.9 Clarifications (owner decisions D-10, D-12, D-13 and D-14, 2026-12-22; no frozen value changed, no real fold has run)

**C5. Direction of corr_knn (D-10, option A; completes A1.2).** Each stock hears from its own top 8: for every pick, information flows from the picked neighbour to the stock that picked it. A stock has at most 8 incoming corr_knn links, and may send to any number.

**C6. End date of an edge (D-10, wording only; corrects A1.2).** An edge is valid on T if valid_from <= T < valid_to. A month's edges end on the first session of the next month, when the new edges start, so every session has exactly one month's edges. An empty valid_to means still open. This replaces "valid_from <= T <= valid_to" in A1.2 for the built edge tables. The hand-filled promoter CSV keeps its own rule (valid_to is the last day of use).

**C7. ATR%_20 in the gain (D-13, option A; completes A1.1 step 3).** ATR%_20 on T is the 20-session ATR divided by the close on T, both on adjusted prices. The ATR is computed as the project's ATR(14) (`signals/indicators.py`), with 20 in place of 14: Wilder's smoothing, alpha 1/20, at least 20 true ranges. Where it is missing or not above 0, the gain is missing.

**C8. An input with no value in a fold's training rows (D-14, option A; completes O-2).** Such an input counts as missing for that whole fold, also when the validation and test years are scored, and its missing flag is set. No median is invented, and a value that appears later in that fold is not used. Per fold, the run report names these inputs.

**C9. Promoter groups (D-12, option B; applies A1.2a).** No promoter groups are filled for the first run. same_promoter_group therefore has no verified row, and index_comembership has no complete source (N1, stopped on 2026-12-22). The R-GAT runs with exactly two edge types, same_sector and corr_knn, for every fold and horizon of that run. The report says so.

**Pretraining on corrected prices (owner, 2026-12-22).** The encoder folds are repeated from fold 2015 on the prices corrected under D-3, D-11 and VERTOZ, with the same frozen settings. The two encoders trained before the correction (fold 2015 run 20261216_123546, fold 2016 run 20261222_190344) are kept and not used for any result. No PRISM result had been seen.
