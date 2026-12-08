# M4 pre-registration (Stage 13M: M3 repeated with working inputs)

Written 2026-12-08 and committed BEFORE any M4 training, tuning or run. Authority: the owner's decisions of 2026-12-08 (J, then the approval of M4 with macd_delta and obv_trend dropped and the scale test below). This final version replaces the draft committed the same day (3de1d5d), on which nothing was run. From this commit on, nothing below may be added to, removed or changed. If something proves impossible to run as written, the run stops and the owner decides; the file is not edited to fit the result.

`docs/vanta/M3_PREREG.md` and all M3 reports stay unchanged. Every rule not restated here is the M3_PREREG.md rule.

## 1. Status of the evidence

The 2016-onward judged window was seen in M1, M1b, M2, M3, the data-corrected M3 re-run and the no-fut_oi diagnostic. M4 is a re-test on the same window, and it was designed after those results were seen. A pass is weaker evidence than a pass on unseen data. No fresh test of the M4 model exists: the paper log's models use the old inputs, and the paper log is disabled.

## 2. What differs from M3 (only this)

1. **Inputs.** In M3 all 4 delivery inputs and all 7 F&O open-interest and option inputs were empty for every row. M4 uses `scripts/m4_inputs.py` (R22-1): each block's latest row released by the 19:00 IST run of the decision date, from that block's own publication rule, with no blanket shift. Delivery and F&O open interest therefore normally come from the previous session. A missing value inside that row stays missing. A row more than 5 sessions old counts as missing.
2. **Only scale-free inputs.** 37 inputs, listed in section 3. A later split or bonus rescales a stock's whole past price and volume history, so an input that depends on that scale carries a trace of the future. fut_oi (the level), macd_delta and obv_trend are dropped. adx_14 and bb_position are replaced by tie-safe forms.
3. **Five seeds per cell,** judged on the seed mean (section 4).
4. **Data.** The data on disk after row 21 (297 approved corrections applied, 44 held), with the FII flows catch-up of 2026-12-08, capped at 2026-09-30 for the calendar, price bars and last decision date (the same cap as the data-corrected M3 re-run).

The same: hold-to-horizon net labels, costs and impact floor, candidates and gates, folds and embargo, the three arms (a), (b), (c), horizons 20 and 60 JUDGED and 5 REPORTED, NOT JUDGED, floor run judged and zero run reported, q = 0.30, tau, ESS floor, cap, calibration window, the judged-window rule and the ungated comparator.

Tuning follows the M3 protocol: once per horizon, on fold 0's inner split only, same grid and selection rule, tuning seed 0, on the M4 inputs. The chosen values are committed before the first out-of-sample run and not changed afterwards.

## 3. The 37 inputs (final)

- Candidate (3): mom, liquidity_rank, univ_rank
- Delivery (4): delivery_pct, delivery_pct_chg_5d, delivery_pct_chg_20d, delivery_qty_ratio_20d
- F&O (6): fut_oi_chg_1d, fut_oi_chg_5d, fut_oi_ratio_20d, fut_roll_next_share, fut_days_to_expiry, opt_pcr_oi
- F&O ban (3): fno_in_ban, fno_ban_new_entry, fno_ban_days_20d
- Pledging (4): pledged_pct_of_promoter, pledged_pct_chg, pledge_rising, pledging_age_days
- Circuits (5): price_band_pct, is_no_band, band_is_inferred, hit_upper_circuit, hit_lower_circuit
- FII flows (3): fpi_equity_net_cr, fpi_equity_net_5d_cr, fpi_equity_net_20d_cr
- Breadth (2): universe_pct_above_200dma, universe_n_evaluable
- Indicators (7): rsi_14, bb_position_tiesafe, atr_normalized, adx_14_tiesafe, volume_ratio, dist_from_52w_high, dist_from_52w_low

**Scale test** (`tests/test_R22-2_m4_scale.py`): multiplying a stock's whole adjusted price history by a constant, and its volume by the inverse, leaves every input unchanged. Results:

- macd_delta (rupees) and obv_trend (shares) fail and are dropped.
- adx_14 fails: when the high rises exactly as much as the low falls, floating-point rounding decides which side counts (up to 11.5 points on real data). adx_14_tiesafe is the same formula with such days treated as ties.
- bb_position fails on a price that is flat for 20 sessions: rounding decides whether it is missing. bb_position_tiesafe is the same formula, always missing on a flat window.
- Two rounding effects remain and are accepted. On the real history of all 577 candidate stocks (7.3 million rows over three scales), bb_position_tiesafe moves by at most 0.000004, and 5 stock-days change sides of the 200-day average used for breadth.

Input check before this file was committed (no labels read, nothing trained): on every 20th decision date (44 dates, 8,378 candidate rows) all 37 inputs have values. Delivery is filled for 41% of rows and F&O open interest for about 76%. Five inputs are constant in that sample and so carry no information: fno_in_ban, fno_ban_new_entry, band_is_inferred, hit_upper_circuit, hit_lower_circuit. They stay, as in M3.

The run stops if any input is empty over the whole panel. Delivery data starts on 2019-09-30, so with 4 training years and 1 validation year it can first affect the 2021 test year.

## 4. Seeds and the five GO criteria

Cells: each arm at h = 20 and h = 60, floor run. Each cell is run 5 times, for seeds r = 0, 1, 2, 3, 4. Run r uses the M3 score unchanged (B1 = the mean of 5 CatBoost models) with model seeds 5r to 5r + 4, so r = 0 uses M3's own seeds. Each run goes through the whole gate separately. The comparator is the ungated top 10 of the same run's score.

A cell is GO only if all five hold:

1. All invariants N1-N13 pass.
2. The mean over the 5 runs of the realised FDR over the judged window is <= 0.35.
3. For every calendar year, the mean over the runs of that year's realised FDR is <= 0.5. A run with no filled published trade in a year is left out of that year's mean; a year in which no run published is not judged.
4. The mean over the 5 runs of the share of weeks with a published signal is >= 20%.
5. The mean over the 5 runs of (net return per published signal minus the ungated top 10's) is >= 0, reported with a 95% weekly block-bootstrap interval. Each bootstrap draw uses the same weeks for all 5 runs.

If any run of a cell has no filled published trade over the whole judged window, its FDR and net return are undefined and the cell fails criteria 2 and 5.

**Seed spread, reported, not judged:** for criteria 2 to 5, all 5 values, their minimum, maximum and standard deviation, and how many of the 5 runs would pass alone; also the mean of the runs' own worst years (stricter than criterion 3). No run may be dropped, replaced or added.

No multiplicity correction across arms and horizons.

## 5. Reported, NOT judged

Everything in M3_PREREG.md section 7, per seed and as the seed mean; the share of non-missing values per input and per fold; the age in sessions of the delivery and F&O rows used; a table of M3 original, M3 data-corrected and M4 per cell. The M3 figures are single runs, so the table says that differences within the M4 seed spread are not evidence of a real change.

## 6. Reporting

`logs/m4_report.md`, opening with section 1. Outputs go to `data/processed/m4/` only. Then STOP; the GO/NO-GO is the owner's. The paper log is not changed, enabled or backfilled by anything in M4.
