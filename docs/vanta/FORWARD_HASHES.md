# Forward log: frozen files, built before go-live (FORWARD_PREREG section 8, item 5)

| File | Built (Central) | Job run | sha256 |
|---|---|---|---|
| 2027 models, manifest of 50 files (`forward_log/models/2027/manifest.json`) | 28 Dec 2026, 13:16 | 20261228_232617 | fdd1980a774368bffed9fdf96eec7eabb7e5c115707302acdf9eb44d41272120 |
| Calibration scores (`forward_log/calibration/scores.parquet`), 100,850 rows, 52 weeks 2026-01-02 to 2026-12-24 | 29 Dec 2026, 14:23 | 20261229_230312 | 99e30a49d35918ae512d0481f707f3ae2ca8613aa0dc30c44758bea2424ee3bc |

Code: main at d3315ed. The models are never refitted and the calibration is never rebuilt. Calibration outcomes are added as they become known, in separate files, and never revised.
