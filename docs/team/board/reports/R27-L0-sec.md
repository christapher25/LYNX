# R27-L0 security review (LEAD)

Head SHA: 6b45cd1 (r27/labeling-guide)
Result: **CLEAR** (1 INFO)

- Output folder: config.LABELING_DIR = LYNX_LABELING_DIR from .env, else data/labeling/. The branch adds `/data/labeling/` to .gitignore, so labels (with teammates' notes and labeller ids) cannot be committed.
- sample.py reads data/raw/announcements read-only, is deterministic with its seed, and refuses to overwrite an existing sample.
- label.py: no eval, exec or subprocess; csv module only; atomic save (tmp + os.replace); validates against fixed vocabularies; source_span must be an exact substring; no network, no LLM.
- The data job (sample.py on the full archive) is LEAD's, in the main checkout, not during a data job.
- INFO: CSV formula injection. An announcement text beginning with = + - @ could execute as a formula if a teammate opens items.csv or labels.csv in Excel. Teammates label in the tool. Add one guide line: "open the CSVs only in the tool or a text editor, or import as text, never by double-clicking into Excel". Not changing the text, since source_span must match it exactly.
- Owner items marked "(proposed)" in the guide (event types not fixed by v6, scales, kappa 0.6 rule) go to the owner.

## Correction (LEAD): TESTER found the junction bypass of the data/raw guard
My CLEAR did not consider that worktree corpus folders are junctions into the main checkout, so a resolved-path comparison against the worktree's RAW_DATA_DIR misses them. Round 2: allow writes only under the resolved LABELING_DIR, or outside the repository.
