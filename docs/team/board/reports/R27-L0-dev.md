Task: R27-L0
Role: DEV-B
Branch: r27/labeling-guide (from main eeb7969; main unmoved, no rebase needed)
Head SHA: 13e6d1f2d2e645fb457cea03cd8a66e163bbe2d8
Result: READY
Date: 2026-12-10

Built: docs/llm/LABELING_GUIDE.md; tools/labeling/{__init__,label,sample,agreement}.py; config.LABELING_DIR (env LYNX_LABELING_DIR, default data/labeling); one .gitignore line (/data/labeling/); tests/test_R27-L0_labeling.py.

Commands and results:
- python -m pytest tests/test_R27-L0_labeling.py -q -p no:cacheprovider: 32 passed. Before the code existed the file failed at collection (no tools.labeling).
- tests/invariants (pre-commit, both commits): 889 passed.
- All 22 quoted examples in the guide checked against data/raw/announcements (exact text, ticker, date; all 20 spans are substrings): 0 bad. The first run found one wrong date spelling, fixed.
- Smoke on a copy of the Nov/Dec 2026 chunks in the scratchpad: sample.py wrote 60 items; label.py took 2 labels and quit cleanly. Nothing written under data/.

Mutation proofs (each applied, test failed, restored with git checkout; tree clean after):
- span need not be verbatim: test_source_span_must_be_an_exact_substring (4 failures)
- output allowed under data/raw: test_the_label_file_cannot_go_into_data_raw
- non-atomic save: test_atomic_save_keeps_the_old_file_when_the_write_dies
- no resume: test_resume_after_an_interrupt
- sample depends on file order: test_the_sample_is_deterministic_with_the_seed
- seed ignored: the same test

Long job for LEAD (main checkout, not during a data job): python tools/labeling/sample.py
 reads all 295 announcement files (1.7 M rows; expect 1-2 GB RAM, a few minutes). Passing check: "wrote 500 items (50 marked double)". I did not run it on the full archive.

For the OWNER (marked "(proposed)" in the guide): what counts as results_beat without expectations in the text; polarity rules; magnitude and horizon anchors; kappa 0.6 relabel threshold.

Differences from the brief / for reviewers:
- v6 has the 18-type list (L741-746), so no category survey was needed to propose one.
- guidance_down has one example only, from 2013; the type is rare.
- confidence and related (v6 L754, L758) are not collected from hand labellers.
- Added agreement.py (kappa) for the inter-labeller check.
- LYNX_LABELING_DIR is not in .env.example (not an allowed path).
- Sample strata: category with case/spacing ignored, categories under 2000 distinct texts pooled, square-root allocation.
- Label CSVs opened in a spreadsheet could treat a leading = + - @ as a formula; the guide says not to.

## Round 2 (security INFO via LEAD)
- One guide line only (docs/llm/LABELING_GUIDE.md): open the CSVs in the tool or a text editor, never by double-click into a spreadsheet; text is not altered. No code changed since 6b45cd1; pre-commit invariants passed.

## Round 3 (TESTER CHANGES at e387767, via LEAD). Includes tester/R27-L0 (4ce0987), merged.
1. Output guard: refused if, as written or with links followed, it is the input, under the --source folder, under data/raw or any corpus folder it links to (and that checkout's data/raw), or inside any git repository other than under LABELING_DIR. Case ignored on Windows.
2. Warm-up: doubles are drawn from position 21 on, seeded; --double may be at most n - 20.
3. Locked label file: 3 tries, then asks (Enter retries, :q quits). Quitting writes labels_X.unsaved.csv, which the next run takes up; no crash, nothing lost.
4. sample.py writes a .tmp then replaces (existing sample still refused). Guide: (proposed) polarity for dividend and fire under "other"; "contained" span wording; unsaved-file line.
Tests: tester's three strict xfails flipped (markers removed); its LOW pin and my atomic-save test rewritten to the new behaviour (both asserted a crash; both still assert the old file is whole).
Results: test_R27-L0_labeling.py + test_R27-L0_tester.py 107 passed; tests/invariants 889 passed (pre-commit).
Mutation proofs (restored, tree clean): corpus links not followed; no repository rule; no rescue file; doubles in the warm-up; each fails a named test.
Not done: INFO items on the one-line span prompt and two sessions on one output file.
Note: round 2's first commit (702fdb9) preceded LEAD's list; its changes are included.
