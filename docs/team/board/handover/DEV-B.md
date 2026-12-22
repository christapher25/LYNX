# Handover: DEV-B (2026-12-16, stopped on the owner's pause of all agent work)

Loop stopped (cron job ca952368 deleted; CronList shows no jobs). Worktree C:\Users\chris\PycharmProjects\LYNX_V1-devB is clean (no uncommitted tracked files; the linked data/ is the main checkout's), on branch n1/constituents. Nothing is pushed or merged by me. No network fetch, job or GPU run was started after LEAD's stop order.

## Done and merged
| Task | State |
|---|---|
| R27-P2 (pretraining loop, round 4) | MERGED (P2 merge 4e793aa, main 77fe21b) |
| K2 / K2b (edge builders) | TESTER APPROVED K2b at 7827afc; see below, check whether LEAD merged it |

## Branches I own (head SHA at stop)
| Branch | Head | State |
|---|---|---|
| n1/constituents | 072d632 | N1 round 2 + niftyindices host (see below). With TESTER (tester/N1-r1 at 06c4904) |
| kg/k2-edge-type | 7827afc | K2 edge_type follow-up + K2b. TESTER APPROVED at 7827afc. Not merged as far as I know |
| r27/prism-p3 | 72bcff8 | P3 code complete on synthetic data; NOT READY (see below). Main 77fe21b (P2) is merged in |
| r27/prism-p2 | fde6809 | merged; no further work |
| K2c | not started | blocked on K1 merging |

## N1 (n1/constituents 072d632)
- Round 1 (06c4904): the owner's superseding rules (constituents/supersede.py: superseded_by, conflicts listed and not applied, chains, date amendments), plus TESTER's three LOW findings (null ISIN, blank list ISIN, unknown index heading).
- Round 2 (141ac0c): TESTER's re-review at 06c4904 (reports\N1-test.md, CHANGES REQUIRED): F6 (a withheld conflicted add made a later removal crash the verifier: now dependents of a conflicted change are withheld and listed), F4 (reference cycle is a conflict), F5 (an earlier notice naming a later one is a conflict). Four new tests in tests/invariants/test_n1_supersede.py pass. NOT DONE: mutation proofs for F4-F6 and the "Round 2" section in reports\N1-dev.md (the report still ends at round 1, head 06c4904).
- 072d632: www.niftyindices.com added to the per-host certificate table (owner AL, relayed by LEAD 12:40: exact string "National Stock Exchange of India Ltd.", that host only, exact match). Tests in test_n1_fetch.py. This is a table entry only: NO document has been fetched from niftyindices. OWNER.md still shows AL as an open question: LEAD should record the decision there.
- tester/N1-r1's tests/test_N1_tester.py has strict xfails that now pass (F4-F6) and pins niftyindices as refused: TESTER must update on re-issue.
- Open for LEAD: collapse agreeing duplicate notices or keep them as conflicts (currently conflicts); supersession per company or per (index, ISIN, action) (currently the latter); circular numbers matched by suffix (a number in two departments would match both).
- NOT BUILT: discovery and parsing of the regular reconstitution documents on niftyindices.com. The parser only knows the F&O circular layout (FAOP...). That is a new slice and needs a look at real document layouts before writing.
- Full crawl is LEAD's: `scripts/n1_build.py --from 2015-01-01 --to <today> --allow-long` via run_job into a NEW folder, then `scripts/verify_n1.py --dir <folder>`. pypdf==7.4.0 must be pinned in requirements/base.txt (LEAD's file). New skip: tests/invariants/test_n1_parse.py::test_pdf_text_needs_pypdf_and_text.

## R27-P3 (r27/prism-p3 72bcff8): code complete on synthetic data, not READY
Done: slice A prism/head_features.py (z, imputer, winsor, gain, build_x), B1 prism/head_train.py (ridge alpha 10, ListNet), B2 prism/rgat.py (plain PyTorch R-GAT, HeadModel), C (train_model/train_run, write_head_manifest, matured_dates), D scripts/prism_head.py (--smoke, synthetic only), A1.6 tests (tests/invariants/test_prism_head_*.py, test_prism_rgat.py). 45 tests pass; mutants killed for every slice. All torch tests collect without torch and skip by name; node ids are listed in tests/invariants/ci_expected_skips.txt.
Still to do (all approved by LEAD/owner, NOT yet acted on):
1. Warm start (reading (a)) is APPROVED (PRISM_PREREG A1.7 C2/C3, LEAD commits it): ridge features are STANDARDISED with mean and std from the TRAINING FOLD ONLY (missing flags stay 0/1, unstandardised, the same constants at inference). prism/head_train.py fit_ridge currently takes features as given; add a fit_scaler (training fold only) and apply the same constants in training the ridge, in HeadModel scoring and at inference. Tests to add: step-0 scores equal the ridge scores (exists for unscaled x; redo with the scaler), and the standardisation constants do not change when a test-fold value changes. "Shuffled by date" = epoch order of decision dates, one date per step: already how train_model works.
2. CI-equivalent on the merged head: `python -m scripts.ci_equivalent <sha> --python C:/Users/chris/AppData/Local/Programs/Python/Python312/python.exe --allow-new-skips "torch is not installed in the CI venv (requirements/base.txt only): the P3 torch test files skip by name"`. The run on 72bcff8 was killed by the system for low memory (not a failure); it needs 3+ GB free; re-run when asked/free.
3. Write the P3 report round (reports\R27-P3-dev.md currently says PLANNING at e6970a8; it lacks slices C, D, A1.6 and the merge) and set Result READY.
4. No fold plan until LEAD says so. GPU: smoke only, never while fold 2015 pretraining runs (it was running from 12:35 on 16 Dec, LEAD will report it finished).

## Exact next step on restart
1. Read BOARD.md and reports\N1-test.md / R27-P3 notes for anything new from LEAD, TESTER and the owner.
2. N1: mutation proofs for F4-F6 (restore after each; tree clean), write the Round 2 section in reports\N1-dev.md (head 072d632 or later), Result READY.
3. P3: the standardisation change above with its two tests, commit, then CI-equivalent and the report.
4. Then K2c if K1 has merged; niftyindices document discovery for N1 only when LEAD says the pause is over for network work.

## Blockers and open questions
- Blocked: K2c on K1 merge. niftyindices fetches wait for restart and LEAD's go (decision approved, not acted on).
- Questions are in the N1 section (duplicates, per-company supersession, department in circular references).

## Notes for whoever continues
- Standing rules: stage by explicit path, never git add -A; never write under data\ (junction); commit before mutation proofs; pre-commit hook takes ~3 min so commit with run_in_background and do not poll; never edit shared files beyond a brief; never merge or push.
- A command containing `rm -rf` and one with `git rebase main` were denied earlier; use fresh output folder names instead.
- constituents/fetch.py sometimes shows a phantom "modified" flag from CRLF only (git diff is empty); `git checkout -- <file>` or `git update-index --refresh` clears it.
- The merge aaf3409 on n1/constituents is an accidental, harmless merge of main d10551f labelled "into kg/k2-edge-type" (disclosed in the N1 and K2b reports).
