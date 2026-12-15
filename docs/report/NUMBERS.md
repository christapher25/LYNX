# Numbers for the capstone report and IEEE paper

Compiled by LEAD on 2026-12-15 from files on disk. **No new runs.** Each number cites its source.
- The reports under `logs/` are git-ignored, so each is identified by its path and the first 16 hex digits of its SHA-256 as read on 2026-12-15. A code commit is given where the report or the decision log records one.
- Repository head when compiled: **main 8663f5e** (34 commits ahead of origin d2b71cd).
- Signals only. Realised FDR is an empirical number, not a guarantee; q = 0.30 is an engineering target.

| Source | SHA-256 (16) | Code commit recorded |
|---|---|---|
| `logs/stage7_longonly.md` | f1c76c4ed5223c25 | not stated in the report |
| `logs/m1_report.md` | a78ec6817802d900 | 93145a2 |
| `logs/m1b_report.md` | db5c342ef2313781 | 535cbff |
| `logs/m2_report.md` | ff7b56903e1ae5af | not stated in the report (decision log) |
| `logs/m3_report.md` | 525692cf10985d96 | not stated in the report (decision log) |
| `logs/m3_report_datafix.md` | 97d5177f3b5fa37c | tooling R21-5 merged 17e3f27 |
| `logs/m4_report.md` | e9b30b52593383a4 | runner R22-3 (ec3d416 round 1), M4_PREREG frozen; B1 tuned values 50ad7fe |

## 1. Data sizes

| Item | Value | Source |
|---|---|---|
| Equity bhavcopy | 7,982 daily files, 1994-11-03 to 2026-12-09; 5,522 EQ symbols, 10,171,333 EQ rows | `docs/vanta/PRISM_PREREG.md` §2 (counted 2026-12-10) |
| Adjusted prices | 3,132 symbols (2,989 with ≥ 250 rows), 7,941,176 rows, 1994-11-03 to 2026-12-07 | PRISM_PREREG §2 |
| Point-in-time universe | top 700 by trailing 252-day turnover, one file per year 1996-2026 | `data/build_universe.py`; `data/processed/universe/` |
| F&O bhavcopy | 6,517 daily files (30 weekend sessions), 2000-06-12 onward, 183.6 M+ contract rows; OI identity 99.69-100% by era | CLAUDE.md Stage 10 (2026-09-30) |
| Delivery, circuits, pledging feature blocks | 6,978,660 rows each, row-aligned with prices (2026-09-30) | CLAUDE.md Stage 10 |
| Corporate announcements | 1,676,668 (2003-01 to 2026-12-12); 1,626,272 resolved to a ticker; 829,436 for universe stocks | `docs/llm/LLM_PREREG.md` §7 (counted 2026-12-15) |
| US corpus for pretraining (local only, never redistributed) | 803 tickers, 3,909,283 rows, 2004-01-02 to 2026-05-29 | PRISM_PREREG §2 |
| Index series for pretraining | 37 named indices, 103,315 rows | PRISM_PREREG §2 |
| Processed data current to | 2026-12-10 (raw to 2026-12-11) | `data/processed/data_refresh_state.json` |

## 2. Stage 7 baseline, corrected (12-1 momentum)

The published figure of **4.69%** net annualised long-short spread over "7,749 rebalances" was found to be about 21 overlapping copies of roughly 370 months, using a later year's universe on earlier months (`logs/stage7_longonly.md` §1). The clean series, with each month traded on its own year's universe, has **252 monthly rebalances, 2005-01 to 2025-12**:

| Series | Net ann. return | Vol | Sharpe | Max DD | 95% CI (Newey-West) |
|---|---|---|---|---|---|
| Long-short decile, net | 10.58% | 28.03% | 0.38 | -82.2% | [-1.84%, 23.01%] |
| Long-only top decile, net (cost on turnover) | 19.46% | 29.14% | 0.67 | -78.0% | [5.83%, 33.08%] |
| Equal-weight universe, net | 11.63% | 29.87% | 0.39 | -73.8% | [-2.04%, 25.31%] |
| Long-only minus EW universe | 7.82% | 14.59% | 0.54 | -58.1% | [1.17%, 14.47%] |
| Nifty 50 price index (2012-02 on, 167 months) | 12.39% | 15.49% | 0.80 | -29.3% | [4.87%, 19.91%] |

- Turnover: 28.3% monthly one-way.
- Long-leg round-trip cost 0.272%.
- 371 of 15,626 selections dropped for a missing price (NaN, never zero-filled).
- Caveat: Stage 7 trades at the signal close, so returns are mildly optimistic.

## 3. Gate milestones (VANTA, Stage 13M)

Common to every milestone:
- loser means net return ≤ 0 after costs;
- the criteria are c2 FDR ≤ 0.35, c3 no year above 0.5, c4 publication in at least 20% of weeks, and c5 net return per signal at least the ungated top 10's;
- the floor-impact run is the judged one, and in practice only the 0.05% per side tier binds because of the liquidity cliff.

### M1: momentum top 10, OOS 2013 onward (`logs/m1_report.md`), NO-GO
| h | arm | FDR | c3 | pub rate | net diff vs ungated (95% CI) |
|---|---|---|---|---|---|
| 5 | age gate | 0.523 | FAIL | 54.3% | +0.10 pp [-0.19, +0.38] |
| 5 | age × regime | 0.526 | FAIL | 53.3% | +0.09 pp [-0.21, +0.38] |
| 20 | age gate | 0.483 | FAIL | 56.4% | +0.11 pp [-0.24, +0.44] |
| 20 | age × regime | 0.479 | FAIL | 56.0% | +0.17 pp [-0.16, +0.50] |

Ungated top 10: FDR 0.529 (h = 5) and 0.487 (h = 20); net -0.35% and -0.28% per signal.

### M1b: corrected candidates and percentile score, same window (`logs/m1b_report.md`), NO-GO
| h | arm | FDR (trades) | worst years | pub rate | net diff (95% CI) |
|---|---|---|---|---|---|
| 5 | age | 0.470 (115) | 2021 1.00 | 7.9% | +0.53 pp [-0.36, +1.46] |
| 5 | age × regime | 0.422 (90) | 2021 1.00 | 6.1% | +0.69 pp [-0.25, +1.67] |
| 20 | age | 0.502 (207) | 2018 1.00 | 13.2% | -0.18 pp [-1.02, +0.67] |
| 20 | age × regime | 0.502 (245) | 2018, 2021 1.00 | 12.0% | -0.14 pp [-1.04, +0.72] |

### M2: B1 (CatBoost) score, judged weeks 2016 onward, 522 weeks (`logs/m2_report.md`), NO-GO on every cell
| h | arm | FDR | worst yr | pub rate | net/signal | diff vs ungated (95% CI) |
|---|---|---|---|---|---|---|
| 5 | a | 0.478 | 1.000 | 7.3% | +0.06% | +0.35 pp (-0.66, +1.35) |
| 5 | b | 0.451 | 1.000 | 9.6% | +0.03% | +0.32 pp (-0.45, +1.06) |
| 5 | c | 0.459 | 1.000 | 5.7% | +0.19% | +0.47 pp (-0.64, +1.65) |
| 20 | a | 0.444 | 0.750 | 18.6% | +0.07% | +0.51 pp (-0.44, +1.39) |
| 20 | b | 0.468 | 0.750 | 20.5% | -0.34% | +0.09 pp (-0.84, +0.93) |
| 20 | c | 0.442 | 0.750 | 17.6% | +0.01% | +0.44 pp (-0.49, +1.27) |

Ungated top 10 (floor): FDR 0.523 and net -0.28% (h = 5); FDR 0.494 and net -0.44% (h = 20).

### M3: B1 on hold-to-horizon labels, judged h = 20 and 60 (`logs/m3_report.md`), NO-GO
| h | arm | FDR | worst yr | pub rate | net/signal | diff vs ungated (95% CI) |
|---|---|---|---|---|---|---|
| 20 | a | 0.600 | 1.000 | 4.4% | -1.49% | -1.79 pp (-7.20, +0.34) |
| 20 | b | 0.545 | 1.000 | 5.2% | +0.01% | -0.28 pp (-4.13, +2.46) |
| 20 | c | 0.591 | 1.000 | 4.2% | -1.07% | -1.37 pp (-6.15, +0.70) |
| 60 | a | **0.334** | 0.667 | 28.4% | +10.69% | +6.64 pp (+1.87, +11.48) |
| 60 | b | 0.359 | 0.750 | 28.7% | +9.45% | +5.40 pp (+1.06, +10.09) |
| 60 | c | **0.335** | 0.654 | 27.8% | +10.73% | +6.67 pp (+1.81, +11.56) |

h = 60 arms a and c pass c2, c4 and c5 but fail c3 (a year above 0.5). Ungated top 10: h = 20 net +0.30%, FDR 0.499; h = 60 net +4.06%, FDR 0.451.

### M3 data-corrected re-run (row 21 parser fix applied; `logs/m3_report_datafix.md`), NO-GO
| h | arm | FDR | worst yr | pub rate | net/signal | diff vs ungated (95% CI) |
|---|---|---|---|---|---|---|
| 20 | a | 0.504 | 0.857 | 10.9% | +0.70% | +0.34 pp (-2.35, +3.07) |
| 20 | b | 0.487 | 0.875 | 13.2% | +0.66% | +0.29 pp (-1.99, +2.80) |
| 20 | c | 0.504 | 0.857 | 10.9% | +0.70% | +0.34 pp (-2.35, +3.07) |
| 60 | a | 0.356 | 0.824 | 27.8% | +10.47% | +6.46 pp (+1.27, +11.61) |
| 60 | b | 0.363 | 0.759 | 29.3% | +10.07% | +6.06 pp (+1.55, +10.91) |
| 60 | c | 0.357 | 0.824 | 27.2% | +10.49% | +6.48 pp (+1.22, +11.72) |

With corrected data, h = 60 no longer passes c2 (0.356 > 0.35). Ungated: h = 20 +0.37% (FDR 0.489); h = 60 +4.01% (FDR 0.466).

### M4: 37 scale-free inputs, mean of 5 runs (`logs/m4_report.md`), NO-GO
| h | arm | mean FDR | worst year's mean | mean pub | net/signal mean (min..max of runs) | mean diff (95% CI) |
|---|---|---|---|---|---|---|
| 20 | a | 0.479 | 0.899 | 15.2% | +1.56% (0.25..2.13) | +0.91 pp (-1.46, +3.11) |
| 20 | b | 0.471 | 0.830 | 17.9% | +1.59% (1.10..1.89) | +0.94 pp (-1.45, +3.16) |
| 20 | c | 0.479 | 0.899 | 15.2% | +1.56% (0.25..2.13) | +0.91 pp (-1.46, +3.11) |
| 60 | a | 0.389 | 1.000 | 28.2% | +8.50% (8.06..8.80) | +4.35 pp (+0.01, +8.60) |
| 60 | b | 0.386 | 1.000 | 30.1% | +8.44% (7.99..9.11) | +4.30 pp (+0.43, +8.49) |
| 60 | c | 0.384 | 1.000 | 27.2% | +8.87% (8.44..9.28) | +4.73 pp (+0.04, +8.87) |

Ungated top 10 (floor): h = 20 +0.65%, FDR 0.492; h = 60 +4.14%, FDR 0.461. The window is 522 judged weeks from 2016-01-01, data end 2026-09-30. h = 5 is reported, not judged, and would be NO-GO.

**Through-line for the paper:** no milestone met the pre-registered criteria.
- At h = 60, the gate's published signals beat the ungated top 10 on net return in M3, M3-corrected and M4, with confidence intervals above 0.
- FDR stays near 0.36 to 0.39, above the 0.35 limit, and some calendar years exceed 0.5.
- The forward paper log (FORWARD_PREREG) is the only fresh test.

## 4. Forward log trial run
- Rehearsal 20261210_100422: 13 of 13 steps exit 0; determinism max |diff| 0.0 between two fits.
- Timings: fit 82 s, 5-week calibration 742 s, decide about 3.5 min, peak working set 1.6 GB.
- Gated arms published nothing in 4 weeks (min p 0.0077 vs a BH bar of about 0.0017); ungated published 10 per run.
- Source: `data/processed/forward_log_rehearsal/20261210T100423/rehearsal_report.md`, and `docs/team/HANDOVER.md` (12-10).

## 5. Tests (main 8663f5e, 2026-12-15)
| Item | Value | Source |
|---|---|---|
| Invariant tests | 889 collected; **888 passed, 1 skipped** (pre-commit runs of 08e01dd and d7094de, 2026-12-15) | pre-commit hook output |
| All tests | 7,472 collected | `pytest tests --collect-only` |
| GitHub CI on d69ff5e | green, 880 passed, 7 skipped (run 48428155179) | OWNER.md item S |
| CI-equivalent on 615c11e | 867 passed, 8 skipped | BOARD.md |
| Invariant count over time | 637 (M1) → 719 (M1b) → 825 (M2, Nov) → 888 (Dec) | the reports above |

## 6. Security controls in place (merged on main; `docs/security/SECURITY_STANDARD.md`, owner-approved 2026-12-09)
| Control | Row | Merged |
|---|---|---|
| Root .gitignore; compose on 127.0.0.1 with required passwords; Redis requirepass | R23-0a, 0b, 0c | 0ef3c36, ff78fd9, 75c25d9 |
| Database passwords rotated; ports 5433/6379/7474/7687 on 127.0.0.1 only (17/17 checks PASS) | owner item R | 2026-12-10 |
| Personal-data crypto (per-user keys, crypto-shred), key custody, field register | R23-1a, R23-1b | 887a637, bc49dfd |
| One log scrubber for the API and every job child, fail-closed | R23-1c, R23-2a | 271f400, 2b6e73b |
| Read-only API: tiers, 401/403 empty bodies, 503 on missing auth or snapshot, no-store, CORS allowlist, mandatory disclaimer | APP-1 | 3f7418f |
| Network deadline (60 s per request) on the NSE scan | R26b | eeb7969 |
| CI-equivalent check with a skip allowance and a floor | R25-1, 3, 5, 6 | 22db431, 21884d2, 1ac657a, 816b9cc |
| Not yet merged | rate limits (R23-2b), passkeys (R23-2c), CA circuit breaker with a redirect allowlist (R26d) | in progress |
