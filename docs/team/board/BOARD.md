# BOARD (LEAD edits this file; everyone reads it)

TEAM STOPPED 2026-11-16 18:05 on the owner's STOP FOR TODAY. All loops stopped. NO JOB RUNNING. Handover: docs\team\HANDOVER.md (top section).
main: d894e5c + the handover commit. Nothing merged today: R20-12, R21-3, R21-4 lack the verify report; R21-5 lacks test, verify and sec.
On restart (lean mode): TESTER writes reports\<ID>-verify.md for R20-12 (92526cb), R21-3 (f04da58), R21-4 (483f315), then test + verify for R21-5 (7ebdc52). DEV-A: R20-11, then APP-1.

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
| R21-3 | DEV-A | Row 21 apply step: build the approved file (297) and apply only parser-derived fields | review (test APPROVED, sec CLEAR, verify missing) | row21/apply-reparse | f04da58 | - |
| R20-12 | DEV-A | Corporate-actions refresh retries failed symbols (do right after R21-3 goes to review, before R21-4) | review (test APPROVED, sec CLEAR, verify missing) | row20/refresh-retry-failed | 92526cb | - |
| R21-4 | DEV-A | History guard --expected-reparse | review (test APPROVED, sec CLEAR, verify missing) | row21/guard-reparse | 483f315 | - |
| R21-5 | DEV-A | M3 data-corrected re-run tooling + affected M1-M3 trade count | review (dev READY; needs test + verify from TESTER, sec from LEAD) | row21/m3-datafix-rerun | 7ebdc52 | - |
| R20-11 | DEV-A | NSDL FPI ingest as a data_refresh step (owner decision B) + R20-10 follow-up warnings | assigned (next for DEV-A) | row20/refresh-nsdl-step | - | - |
| APP-1 | DEV-A | FastAPI read-only signal snapshot (queue row 22a) | assigned (after R20-11) | app/api-snapshot | - | - |

Unmerged and kept: four SUPERSEDED tester branches (tester/R20-1, R20-5, R20-6, R21-2).
