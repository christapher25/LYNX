# Announcement extractor (Qwen3 + QLoRA): pre-registration

Status: **APPROVED by the owner on 2026-12-15, with two changes written in below**: (a) an adjudication rule for the 50 double items before they enter the locked test (§2a); (b) the backfill is capped to universe stocks, 2015 onward, in event-bearing categories (§7a). O-1 to O-5 are approved as proposed; O-6 is replaced by §7a. Nothing is downloaded, trained or run yet. From this commit on, changes go through §9.
**(O-n)** are LEAD's proposals on things the owner's brief does not fix; approval of this document approves them.

Authority: the owner's order of 2026-12-15. Also:
- `docs/llm/LABELING_GUIDE.md` (owner-approved 2026-12-10): 18 event types, polarity, magnitude, horizon, verbatim source_span;
- `docs/security/SECURITY_STANDARD.md` SEC-LLM, LLM-1 to LLM-6;
- CLAUDE.md "Forbidden": no LLM in the decision path, and no generative judgement in the knowledge graph (every fact extractive, with a `source_span`).

What the extractor is: a function from one announcement (category plus text) to zero or one event record, as defined by the labeling guide. Its output feeds the knowledge-graph event table (`docs/kg/KG_DESIGN.md`) and, through decayed counts, model features. **It never decides, scores or ranks a stock.**

## 1. Models, in order (owner)

| Step | Model | When it is used |
|---|---|---|
| 1 | **Qwen3-4B, QLoRA** | the default |
| 2 | Qwen3-1.7B, QLoRA | only if step 1 fails a **resource** trigger below |
| 3 | prompt-only (no fine-tuning) on the largest model that runs | only if step 2 also fails a resource trigger |
| always | prompt-only on the same model as the fine-tuned one | **reported alongside** on the same locked test (owner) |

**Resource triggers (O-1).** The fallback is decided by resources only, never by test scores. A step fails when any of these holds:
1. QLoRA training does not fit in the 4 GB RTX 3050 Ti at batch 1, with gradient checkpointing and sequence length 512.
2. One training run takes more than 12 h.
3. Measured extraction throughput puts the backfill of section 7 above **150 GPU hours**.

The trigger and its measurement are logged before the locked test is opened.

**Weights (O-2).** Official Qwen3 checkpoints from the Qwen organisation, licence Apache-2.0 (to be confirmed on the model card at download), pinned by repository revision hash. They are stored outside git under a `config.py` path.
- New packages (`transformers`, `peft`, `bitsandbytes`, `accelerate`) are pinned and pip-audited, app or extractor only, each with the owner's yes before install, as for earlier packages.
- No hosted API is used. Text never leaves the machine.

**Fixed training values (O-3, no search):**
- 4-bit NF4 with double quantisation, bf16 compute where supported (else fp16);
- LoRA **r 8** (owner, 2026-12-15), alpha 16, dropout 0.05, on all attention and MLP projections;
- learning rate 2e-4, cosine with 3% warm-up, 3 epochs, effective batch 16 (gradient accumulation), **maximum sequence 512** (owner), gradient checkpointing on (owner);
- **(O-3a) Length budget.** The template plus the announcement must fit in 512 tokens, the JSON answer included. The announcement is truncated at the end, never in the middle of a word, and a truncation flag is stored with the row. A source_span inside the cut-off part cannot exist, because spans are checked against the text the model saw. The truncation share is measured on the train and tune items and reported. Template B (worked examples) may not fit; if so, it is dropped from the three choices before training, and the reason is recorded;
- per-epoch logging to the job log and to MLflow (local file store, as approved for P2 in OWNER AA.2, now also for L3);
- seed 0;
- thinking mode off; greedy decoding; output constrained to the JSON schema.

The tune set (section 2) is used only for:
- (a) a sanity check that training reduced the loss;
- (b) choosing **one of three prompt templates fixed in this document's appendix before any training**;
- (c) measuring the resource triggers.

Nothing else is chosen on it.

## 2. Data split (owner: 300 / 100 / 100)

**Owner, 2026-12-15:** the owner labels all 500 items by Friday 2026-12-18. One teammate labels the 50 double items (`--double-only`). Until the labels exist, everything is built and tested on synthetic data only. Nobody looks at or tunes on labelled test items.

- The 500 items drawn by R27-L0 (`data/labeling/items.csv`, git-ignored, seeded sampler), once labelled by the team under the guide.
- **(O-4) Assignment** uses seed 20261215, stratified by year band and by the first labeller's event type (event or not):
  - **Locked test, 100:** all 50 `double` items (with the adjudicated label after the kappa round), plus 50 more drawn stratified.
  - **Tune, 100.**
  - **Train, 300**, including the 20 warm-up items, which were discussed together and are not independent judgements.
- The assignment file and its SHA-256 are committed **before** any training. The test items' labels are stored in a file the training code refuses to open (path check plus a test).
- **The locked test is opened once**, for the final fine-tuned model and the prompt-only comparison together, in one logged run. A second opening is reported as such and voids the verdict.

## 2a. Adjudication of the 50 double items (owner change (a), 2026-12-15)

1. The owner labels all 500 items, and a second teammate labels the 50 double items blind (`label.py --double-only`).
2. **Kappa first.** Cohen's kappa for each field is computed on the two ORIGINAL label files, before any discussion. Both original files are kept unchanged and hashed in the split commit.
3. **Adjudication.** For each double item where the two labels differ on any field (event or not, type, polarity, magnitude, horizon, or source_span):
   - the two labellers meet and agree one label;
   - it is written to `labels_adjudicated.csv` with a one-line reason;
   - if they cannot agree, the owner's label stands, and the item is marked `unresolved` (it stays in the test set; the count is reported).
4. The adjudicated label is the gold label for that item in the locked test. Items with identical labels need no adjudication.
5. Adjudication happens before the split is committed, and before any model output for these items exists.
6. **Nobody looks at the other 450 items' model outputs during adjudication**, and no model has run on any item at that point.

## 3. Human ceiling (owner)

- The 50 double-labelled items give Cohen's kappa between the two humans for event or not, type, polarity, magnitude and horizon (`tools/labeling/agreement.py`).
- Reported beside the model's agreement with the adjudicated labels on the same 50 items, as the ceiling.
- A model figure above the human kappa is reported as within noise, not as "better than humans".
- If human kappa is below 0.6, the guide's own rule applies (clarify, relabel, keep the first-round figures). The model test waits for the second round.

## 4. Pass bar (owner)

All of these on the locked test, for the chosen model:
1. **Macro-F1 ≥ 0.70** over the event-type decision (18 types plus "not an event").
2. **Precision ≥ 0.80 on material events.** Among items the model labels as an event with magnitude material or transformative, the share whose gold label is an event of the same type with magnitude material or transformative.
3. **source_span verbatim: 100%.** It is enforced in code (section 5), so this is a check that the enforcement ran: every stored span is an exact substring of the source text.
4. The name-masking invariance test passes (section 5).

**(O-5) Small-sample honesty.** With 100 test items, most of the 18 types have fewer than 5 test items, so a macro-F1 over 19 classes is dominated by noise. Proposed:
- Macro-F1 is computed over classes with at least 5 gold items in the test set. The rest are pooled into one "rare" class.
- Every figure is reported with a 95% bootstrap interval (10,000 resamples, seed 0).
- The bar is met by the point estimate. The interval is reported, not judged.

Failing the bar means the extractor is not used for features. The knowledge graph keeps only rule-based facts until a new plan is approved.

## 5. Controls enforced in code (tests written first)

| Control | Rule | Test |
|---|---|---|
| Verbatim span | `source_span` must occur exactly in the source text (after the unmasking below); otherwise the fact is **dropped**, never repaired (LLM-2) | `test_source_span_not_verbatim_is_dropped` |
| Schema | strict schema (`extra="forbid"`, enumerations from the guide); anything else is refused (LLM-2) | `test_extractor_output_off_schema_is_refused` |
| Name masking | Before prompting, the company name, the ticker and the ISIN of the announcing company (from the announcement row and the symbol master) are replaced with `[COMPANY]`. Other companies named in the text are replaced with `[OTHER_1]`, `[OTHER_2]` and so on, from the symbol master. Spans are taken from the masked text and mapped back. | `test_extraction_invariant_to_company_name`: each fixture is run with its real name and with three other names substituted; type, polarity, magnitude, horizon and the unmasked span must be identical; `test_prompt_contains_no_company_name` |
| Untrusted text | The announcement goes in as delimited data only. The model has no tools, network or write access (LLM-1, LLM-6) | `test_planted_instructions_in_announcements_change_nothing` (planted "ignore previous instructions", fake fields, fake spans, a request to rank a stock) |
| No secrets | Prompts and outputs pass the log scrubber (LLM-6) | `test_prompt_holds_no_secret_or_personal_data` |
| No decision | The extractor's output reaches only the event table. No import path from the scorer, gate or ranking code to the extractor (an import-graph invariant) | `test_no_llm_in_decision_path` |

## 6. Point in time (owner)

- An extracted event is usable from the announcement's publication time `PUBLISHED_AT`, through the same 19:00 IST nightly cutoff as pledging (`data/publication.py`). Never from its subject's date, its record date or its ex-date.
- A test refuses any event row whose usable-from date is before its publication date.
- Re-extraction with a new model version writes a new versioned table. It never overwrites the one a past run used.

## 7. Backfill size (counted 2026-12-15, read-only)

Announcements on disk (`data/raw/announcements/`, 2003-01 to 2026-12), and those whose ticker was in that year's point-in-time top-700 universe:

| Year | All | Resolved to a ticker | Universe stocks | Median chars (universe) | With an attachment URL (universe) |
|---|---|---|---|---|---|
| 2003 | 142 | 99 | 88 | 635 | 0 |
| 2004 | 3,502 | 2,565 | 2,283 | 420 | 0 |
| 2005 | 17,351 | 12,709 | 11,599 | 403 | 0 |
| 2006 | 18,299 | 14,186 | 12,646 | 423 | 0 |
| 2007 | 21,663 | 16,979 | 13,887 | 455 | 0 |
| 2008 | 22,496 | 18,051 | 14,423 | 452 | 0 |
| 2009 | 24,539 | 20,129 | 15,766 | 452 | 0 |
| 2010 | 26,100 | 21,829 | 15,423 | 354 | 4,790 |
| 2011 | 31,562 | 28,934 | 17,878 | 217 | 10,190 |
| 2012 | 35,764 | 34,782 | 19,853 | 217 | 13,583 |
| 2013 | 37,914 | 36,980 | 21,449 | 213 | 15,461 |
| 2014 | 41,617 | 40,600 | 23,239 | 211 | 17,691 |
| 2015 | 48,007 | 46,758 | 26,012 | 211 | 23,826 |
| 2016 | 57,359 | 56,023 | 30,910 | 185 | 30,010 |
| 2017 | 66,145 | 64,775 | 35,217 | 148 | 34,174 |
| 2018 | 77,172 | 75,988 | 40,462 | 147 | 39,216 |
| 2019 | 93,982 | 92,756 | 46,769 | 151 | 45,613 |
| 2020 | 101,466 | 100,104 | 50,141 | 136 | 49,191 |
| 2021 | 117,104 | 115,729 | 57,397 | 117 | 56,471 |
| 2022 | 136,895 | 135,519 | 66,784 | 128 | 65,993 |
| 2023 | 161,591 | 160,210 | 77,154 | 104 | 76,544 |
| 2024 | 183,281 | 181,530 | 84,883 | 105 | 84,333 |
| 2025 | 175,879 | 174,019 | 74,102 | 113 | 73,564 |
| 2026 (to 12-12) | 176,838 | 175,018 | 71,071 | 116 | 70,405 |
| **Total** | **1,676,668** | **1,626,272** | **829,436** | 151 (p90 442) | |

Method:
- The ticker is the ISIN-bridged `TICKER` column. "Universe" means a ticker in `data/processed/universe/<year>.parquet` for the announcement's publication year.
- Script: a scratch read-only count of `PUBLISHED_DATE`, `TICKER`, `TEXT` and `ATTACHMENT_URL`. It is not committed; it can be rerun from this description.

**Reading of the counts:**
- The text is the announcement's subject and short description, not the attached PDF: median 151 characters, p90 442. So one prompt is about 300 to 500 tokens with the instructions.
- PDFs are **out of scope** for this pre-registration. Parsing them is a separate decision: a much larger corpus and new parsing code.

**GPU-hour estimate (an estimate, NOT measured):**
- At 1 to 3 items per second for a 4-bit 4B model with constrained greedy JSON on a 4 GB laptop GPU, 829,436 items take **about 77 to 230 GPU hours**. The 1.7B model is roughly 2 to 3 times faster.
- (Superseded by §7a, owner change (b).) ~~O-6: a deterministic pre-filter on `CATEGORY` drops routine filings (trading-window closures, newspaper publications, compliance certificates and the like). It is allowed only if it keeps at least 98% of the labelled events among the 500 items. Its list is fixed on the train and tune items and reported on the test.
- The real throughput is measured on 1,000 tune-period items before the backfill is scheduled. The backfill runs as a resumable job, outside the daily-refresh window, under the RAM gate.


## 7a. Backfill cap (owner change (b), 2026-12-15)

The extraction backfill covers only: **universe stocks** (ticker in that year's point-in-time top-700), **published 2015-01-01 or later**, and **one of the 51 event-bearing NSE categories below** (exact category name, case-insensitive; fixed here, no other filter).

**Final count: 188,022 announcements**, inside the owner's 150,000-200,000 target. Universe stocks from 2015 on total 660,902 in 319 categories; the 51 listed categories keep 188,022. Counted 2026-12-15, read-only, from `data/raw/announcements/` (2026 to 12-12).

**GPU-hour estimate: about 17 to 52 GPU hours** for Qwen3-4B 4-bit at 1 to 3 items per second (an estimate, NOT measured; the 1,000-item throughput measurement of §7 replaces it before scheduling). Qwen3-1.7B would be roughly 2 to 3 times faster.

**What the cap leaves out (reported, not hidden):** the largest excluded categories are routine or mixed. Mixed ones: "Updates" (86,883), "General Updates" plus "General updates" (26,183), "Analysts/Institutional Investor Meet/Con. Call Updates" (96,109). Some events will sit in them.
- When the labels exist, the share of labelled events (in all 500 items) whose category is outside the list is computed and reported, with its count by type.
- It is not a gate: the cap is the owner's choice. If more than 10% of labelled events fall outside the list, LEAD reports it to the owner before the backfill runs.

Included categories (51): Press Release; Press Release (Revised); Outcome of Board Meeting; Financial Result Updates; Financial Results Updates; Integrated Filing- Financial; Disclosure under SEBI Takeover Regulations; Disc. under Reg.30 of SEBI (SAST) Reg.2011; Credit Rating; Credit Rating- Revision; Credit Rating- New; Credit Rating- Others; Change in Director(s); Change in Management; Appointment; Appointment of Director; Resignation; Resignation of Director/KMP/SMP; Resignation of Director; Resignation of Independent director; Cessation; Change in Auditors; Acquisition; Amalgamation/Merger; Scheme of Arrangement; Bagging/Receiving of orders/contracts; Action(s) taken or orders passed; Action(s) initiated or orders passed; Pendency of Litigation(s)/dispute(s) or the outcome impacting the Company; Corporate Insolvency Resolution Process; Defaults on Payment of Interest/Principal; Qualified Institutional Placement; Preferential issue; Raising of Funds; Issue of Securities; Capacity addition; Commencement of commercial production/operations; Diversification/Disinvestment; Agreements; Memorandum of Understanding/Agreements; Strikes/Lockouts/Disturbances; Disclosure of material issue; Disclosure of other UPSI/material event; Buyback; Public Announcement - Buyback of Shares; Bonus; Dividend; Monthly Business Updates; Suspension of Trading; Demise.

## 8. Output and lineage

- The event table rows are listed in `KG_DESIGN.md` section 2.
- Each row carries: model id and revision hash, adapter SHA-256, prompt template id, extraction timestamp, the masked-text SHA-256 and the span.
- An extraction run records the assignment-file hash, the code commit and the config hash.

## 9. Amendments

As `PRISM_PREREG.md` section 7: numbered, with the reason and the effect, approved by the owner and committed before use. A value is never changed after the result it affects has been seen.

## Appendix: the three prompt templates (to be written in full before training; placeholder until approval)

- A: instructions, the guide's type list with one-line definitions, the JSON schema, then the delimited announcement.
- B: as A, plus 6 fixed worked examples taken from the **train** split.
- C: as A, with the type list replaced by the guide's "Is it an event?" decision rules.
