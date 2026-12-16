# BOARD (LEAD edits this file; everyone reads it)

main = 2b6e73b (R23-2a merged 2b6e73b: unified scrubber on for API and jobs; R27-L0 merged 267b19c: labeling guide and tool; sample drawn data/labeling/items.csv; R26b merged eeb7969: CA scan deadline; owner job list d2b71cd pushed: data_refresh_daily, weekly step limit 4 h; R26 merged b75cdb7: daily data update; R23-1b merged bc49dfd: user store; R24-5 merged 57ac3f9: rehearsal clock view; owner job list c6a5fce pushed; R24-4 merged 68e3134; R23-0c merged 75c25d9; R23-1c merged 271f400; FORWARD_PREREG amendment 1 562095f; R25-4 merged 97b90b3; owner job list d69ff5e pushed, GitHub CI green; R25-6 merged 816b9cc; R23-0b merged; R23-1a merged 887a637, R25-2 merged 036dca6; R25-5 merged; R25-3 merged; R24-3 merged; R24-2 merged 46365b0; R25-1 merged: CI fix; R23-0a merged 0ef3c36; security standard merged b1a0fcc; PyYAML added to base.txt 615c11e; CI-equivalent on 615c11e PASSES 867/8 skipped). CI fix merged; owner may push. MERGE RULE now also needs the CI-equivalent run (clean clone, base.txt-only 3.12 venv, no data, no .env) to pass. Lean mode: LEAD, DEV-A, TESTER. STOPPED FOR THE WEEK (owner, 2026-12-10 23:40). NO JOB RUNNING. Weekly catch-up 20261210_145102: ingesters ok (to 12-09); full CA scan timed out at 2 h, so downstream not run; step limit raised to 4 h (uncommitted, owner). Rehearsal 20261210_100422 PASSED (13/13 steps exit 0). RULE: no merge to main while a forward-log job runs. ALL: no heavy process (full invariants, big builds) without asking LEAD; RAM is tight. Do not read or write data/ in the main checkout.
>>> TESTER: STOPPED for the week. Restart: review R23-2b when DEV-A sends READY; then R27-P1.
>>> DEV-A: STOPPED for the week. Restart: finish R23-2b (WIP row23/rate-limits 32fb10a; Redis integration tests not run), READY to LEAD, then R23-2c passkeys (py_webauthn approved). ALL: stage files by explicit path, never git add -A or git add . (.env is NOT ignored in the worktrees).
>>> DEV-B: STOPPED for the week. Restart: R27-P1 (PRISM data pipeline + leakage tests, no training; P0 approved and merged 1d4f7d2). R26c (incremental daily rebuild) goes to whichever developer is free first.

| ID | Lane | Title | Status | Branch | Head SHA | Merged at |
|---|---|---|---|---|---|---|
| R20-1 | DEV-A | Corporate-actions refresh mode, tests, audit script | merged | row20/corp-actions-refresh | e781c8f | cafdf68 |
| R20-2 | DEV-A | History guard: empty-column tolerance, expected changes; refresh keeps schema; NSE rate limiter | merged | row20/guard-and-schema | 8cbe2db | 5b403b7 |
| R20-3 | DEV-B | Owner-approved correction script (AASTHA bonus + 112 dividends); applied by LEAD | merged | row20/precutoff-correction | 41cb950 | 606d73d |
| R20-4 | DEV-B | Unexplained-moves report | merged | row20/unexplained-moves-report | f6deaac | 07cf8cc |
| R20-5 | DEV-B | run_data_refresh follow-ups | merged | row20/refresh-wrapper-followups | 162bccd | a10686b |
| R20-6 | DEV-B | Paper-log backfill wrapper (NOT run) | merged | row20/paper-log-backfill | abaeab5 | dd403e5 |
| R20-7 | DEV-A | History guard: late fills + one-time dataset exemption | merged | row20/guard-late-fills | c40d643 | 3d02c5b |
| R20-8 | DEV-B | Breadth comparison report | merged | row20/breadth-compare | d80327c | 28448dd |
| R20-9 | DEV-B | data_refresh --downstream chain | merged | row20/data-refresh-chain | 972d89f | 91790e9 |
| R20-10 | DEV-B | data_refresh: announcements range start / overlap refusal | merged | row20/refresh-announcements-range | 398e3c5 | 21962b7 |
| R21-1 | DEV-B | Parser fix (splits without a factor; non-equity bonus); no stored data changed | merged | row21/parser-fix | 2c9edf7 | 28448dd |
| R21-2 | DEV-A | Proposed-changes list (read-only); official list run by LEAD | merged | row21/reparse-proposal | 23597ce | ead0771 |
| R21-3 | DEV-A | Row 21 apply step: build the approved file (297) and apply only parser-derived fields | merged | row21/apply-reparse | f04da58 | 5de695a |
| R20-12 | DEV-A | Corporate-actions refresh retries failed symbols (do right after R21-3 goes to review, before R21-4) | merged | row20/refresh-retry-failed | 92526cb | 3322505 |
| R21-4 | DEV-A | History guard --expected-reparse | merged | row21/guard-reparse | 483f315 | 2abbf74 |
| R21-5 | DEV-A | M3 data-corrected re-run tooling + affected M1-M3 trade count | merged | row21/m3-datafix-rerun | 8e92af0 | 17e3f27 |
| R20-11 | DEV-A | NSDL FPI ingest as a data_refresh step (owner decision B) + R20-10 follow-up warnings | all reviews passed; merge on hold (OWNER item C) | row20/refresh-nsdl-step | fdc817f | - |
| APP-1 | DEV-A | FastAPI read-only signal snapshot (queue row 22a) | merged | app/api-snapshot-r2 | b98e9b3 | 3f7418f |
| R21-6 | DEV-A | Small follow-ups: R20-12 and R21-3 LOW findings; paper log refuses stale adjusted prices | merged | row21/followups | f7f7e54 | 726286c |
| APP-2 | DEV-A | Next.js website, first slice (queue row 22b) | merged | app/web | e8acd7d | c421f1e |
| APP-3 | DEV-A | Mobile app, first slice (queue row 22c) | merged | app/mobile | 4203340 | 257e9f5 |
| R20-13 | DEV-A | Future-dated actions not applied; narrow guard rule for factor-derived columns | merged | row20/future-actions-guard-rule | 4fe1a08 | 7da9414 |
| R21-7 | DEV-A | M3 diagnostic without raw fut_oi (NOT PRE-REGISTERED) | merged | row21/m3-no-futoi | 92bbf22 | 2a177b2 |
| R20-15 | DEV-A | History guard counts only new actions (B < ex_date <= L) | merged | row20/guard-new-actions | 9eb20c6 | 09ac253 |
| R20-16 | DEV-A | Guard recomputes ADJ_* for new actions; timezone B or L fails cleanly | merged | row20/guard-adj-recompute | 25372bc | 6f72632 |
| R24-1 | DEV-A | Forward paper log, build only (not run) | merged | row24/forward-log | f5a682a | 889cc52 |
| R23-0a | DEV-A | Root .gitignore; compose on 127.0.0.1, no default passwords | merged | row23/dev-safety | 2c8bac4 | 0ef3c36 |
| R23-0 | LEAD | Security standard (owner-approved with changes) | merged | row23/security-standard | 7ab0ff6 | b1a0fcc |
| R25-1 | DEV-A | CI red: platform-independent M1 v4 fit; CI-equivalent runner | merged (0 of 3488 M1 v4 decisions flip) | row25/ci-fix | 072e524 | 22db431 |
| R24-2 | DEV-A | Forward-log rehearsal driver (fixed clock, separate folder) | merged; job entry added (owner commits) | row24/rehearsal | 73ebb10 | 46365b0 |
| R24-3 | DEV-A | Rehearsal: probe across whole panel, NaN-equal, interrupted-step row, header (before the real run) | merged | row24/rehearsal-2 | 79014a0 | 95ca8a7 |
| R23-1a | DEV-A | Personal-data crypto, key custody, field register, log scrubber | merged (scrubber not installed until R23-1c) | row23/data-crypto | ea18f9b | 887a637 |
| R25-2 | DEV-A | Audit decision path for CPU-dependent floating point | merged | row25/fp-audit | 47c7f9b | 036dca6 |
| R25-3 | DEV-A | ci_equivalent skip check: dedupe ids, final summary line only, show allowance-list size vs base (TESTER R25-1 LOW + 2 INFO) | merged | row25/ci-skips | 43e5bab | 21884d2 |
| R25-4 | DEV-A | Kish ESS exact (equal weights on the strict floor); merge needs OWNER item T | MERGED (prereg amendment 562095f) | row25/ess-exact | ceab5cd | 97b90b3 |
| R25-5 | DEV-A | ci_equivalent: floor on passed/collected, --base (first parent on merges), MAY-SKIP loosening diff, summary-line parse | merged | row25/ci-floor | 1e70671 | 1ac657a |
| R23-1c | DEV-A | Scrubber edge cases at the cap (long local part, fragment at cut, traceback tail); before R23-2 installs it | MERGED (scrubber not installed until R23-2) | row23/scrub-edges | 0a06b98 | 271f400 |
| R23-0c | DEV-A | Compose Redis port follows REDIS_HOST_PORT (LEAD LOW) | MERGED | row23/redis-port | 97affc6 | 75c25d9 |
| R24-4 | DEV-A | Rehearsal refuses up front when the model year cannot work (failed run 20261210_051537) | MERGED | row24/rehearsal-year | cd8dfbe | 68e3134 |
| R25-6 | DEV-A | ci_equivalent: effective minimum max(commit, base); flags with reasons to lower it or add/loosen skips | merged | row25/ci-min | 93eaabf | 816b9cc |
| R23-0b | DEV-A | R23-0a follow-ups: port validation, .gitignore patterns, .env.example notes | merged | row23/dev-safety-2 | f1d9b78 | ff78fd9 |

Unmerged and kept: four SUPERSEDED tester branches (tester/R20-1, R20-5, R20-6, R21-2).
| R23-1b | DEV-A | User store (SQLAlchemy 2.1.10), consent, export, deletion with crypto-shred, purge job, DATA-8 generic 500 | merged (residuals to R23-2) | row23/user-store | bb0b680 | bc49dfd |
| R24-5 | DEV-A | Rehearsal clock view: hide prices after the step clock (decide refused in run 20261210_083750) | merged | row24/rehearsal-clock | 3940227 | 57ac3f9 |
| R26 | DEV-A | Daily data update (owner 2026-12-10): ingesters for the day, CA for announced symbols, downstream for new dates, guard; OWNER.md failure notice; lock; resume | merged | row26/daily-refresh | 47199e8 | b75cdb7 |
| R26b | DEV-A | Sub-division spellings; CA scan: 60 s total deadline per request, 3 attempts, progress every 100, stall watchdog, own log | merged | row26b/ca-scan-deadline | 44cdadb | eeb7969 |
| R23-2a | DEV-A | Unified scrubber in api/privacy/scrubber.py, switched on for every sink (API and job children); carried scrubber residuals | merged | row23/scrubber-on | 6e709e4 | 2b6e73b |
| R23-2b | DEV-A | Rate limits (APP-3), Redis-backed; pin redis | in progress | row23/rate-limits | - | - |
| R23-2c | DEV-A | Passkey sign-in (AUTH-1/3/4/7) + R23-1b residuals | waits for OWNER AA (WebAuthn package) | - | - | - |
| R27-P0 | DEV-B | PRISM pre-registration docs/vanta/PRISM_PREREG.md; then STOP for owner | merged (owner APPROVED, D1-D6 as proposed) | r27/prism-prereg | 347ae1a | 1d4f7d2 |
| R27-L0 | DEV-B | Labeling guide (~18 event types, polarity, magnitude, horizon, verbatim source_span) + local CSV tool | merged | r27/labeling-guide | 13e6d1f | 267b19c |
| R26c | (first free: DEV-A after R23-2b, or DEV-B after R27-P1) | Incremental daily rebuild: new date per block, full history only for CA-changed symbols; equivalence tests; target under 15 min (owner 2026-12-10) | queued | row26c/incremental-rebuild | - | - |
