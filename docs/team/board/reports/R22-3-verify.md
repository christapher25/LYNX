APPROVED

Task: R22-3
Role: TESTER (verifier checks, lean mode)
Branch: row22/m4-runner (checked detached at ec3d416, Round 1)
Head SHA: ec3d416
Result: APPROVED (one LOW for LEAD; see R22-3-test.md)
Date: 2026-12-09

## Findings
1. LOW: cells and the report compare the 5 stamps with each other and with the committed parameters, but not with the current label code and fingerprints or the current code files. A change between --score and --impact is therefore not refused at --impact. LEAD decides.

## Checks that passed
- M4_PREREG section 4:
  - five runs with seeds 5r..5r+4 (run 0 = M3's);
  - each run through the whole gate, with its own ungated top 10;
  - c2–c5 on the mean over the runs, and c3 per year over the runs that published;
  - a run with zero trades fails c2 and c5;
  - the seed spread (5 values, min, max, sample std, passes alone) and the worst-year mean, reported and not judged;
  - no run dropped, replaced or added: fewer than 5 gives INCOMPLETE, more is an error, mixed stamps are refused.
- Criterion 5's interval uses the same weeks for all 5 runs; dropped draws are counted.
- Sections 5–6: the report additions from LEAD's Round 1 item 3 are present. They were compared with logs/m3_report_datafix.md by DEV-A, and I checked that the sections exist in the code:
  - the comparator table;
  - per-year results per run;
  - publication by year;
  - FDP in up and down weeks;
  - the gates applied.
  The report opens with section 1, and outputs go under data/processed/m4 only.
- Brief items 1–5:
  - new files only;
  - M3 and shared code unchanged;
  - fixed constants are not command-line options;
  - the stages refuse placeholders before reading data;
  - mechanics output is separate and labelled.
- Tuning: the panel is built over all candidates, so check_inputs applies to the whole panel; the tuner gets exactly the 37 inputs and only rows before fold 0's test start.
- Tests first: bcaf4ab and 3ec2e2d. Allowed paths only. No secrets.
