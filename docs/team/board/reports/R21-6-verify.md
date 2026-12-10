APPROVED

Task: R21-6
Role: TESTER (verifier checks, lean mode)
Branch: row21/followups (checked detached at f7f7e54)
Head SHA: f7f7e54
Result: APPROVED
Date: 2026-12-08

## Findings
None.

## Checks that passed
a. Every behaviour maps to the brief:
   - Item 1 (data/ingest_corporate_actions.py run_refresh):
     - "recovered" = symbols a retry round returned `ok` for.
     - "vanished" = symbols a retry skipped (file gone), with a WARNING, named in the summary line and returned as `vanished`.
     - The exit code is unchanged (1 iff still failing).
     - The REQUEST_DELAY comment is back under REQUEST_DELAY.
   - Item 2 (scripts/apply_corp_action_reparse.py):
     - `_plain_stem` refuses `.`, `..`, `/`, `\`, `:` (drive or colon), and any name that Windows or POSIX path parsing would change. The refusal is `Refused`, so exit 2 and nothing written.
     - In `_check_written`, a stored null-typed column must come back floating for numeric FIELDS and string or large_string for action_type/parse_confidence, otherwise SymbolFailed and the original is kept.
   - Item 3 (scripts/run_paper_log.py main):
     - For stages all, models and decide, and for --check, the check runs after run_outcomes and before the placeholder check, ensure_model and run_decide, so before candidates_for_dates.
     - It refuses through `_refuse` (exit 3, the same REFUSED line and runs.jsonl event as today's refusals) when the newest adjusted DATE over T's universe symbols is before T.
     - A recorded T is still a NOOP with exit 0.
     - A missing universe snapshot is left to the existing input_problems refusal (stated by the dev).
   Nothing invented.
b. Nothing missing:
   - Every tests-first case is present: stale gives exit 3, one refused line, no model, no decision; prices reaching T change nothing; a recorded T with stale prices is a NOOP; --check writes nothing. There are tests for each of items 1 and 2.
   - Mutations (a)-(d) shown by the dev. TESTER killed 6 more; the 7th mutant is equivalent.
   - TESTER removed its two xfail markers on tester/R21-6.
c. No pre-registered value or rule changed: no file under vanta/ changed (`git diff --stat main...f7f7e54`: the three allowed scripts and their three dev test files). No decision row, model, score, gate, label or refit rule changed. The new code only refuses earlier and more clearly.
d. Data rules: the stale check reads only DATE columns of the adjusted files and the universe snapshot of T's year, so there is no lookahead. It compares the newest DATE with T and refuses when it is before T. Nothing is filled in.
e. Conventions:
   - Paths come from config (UNIVERSE_DIR, ADJUSTED_PRICES_DIR).
   - Logging is Loguru; refusals go through the existing `_refuse`.
   - No new dependency.
   - Allowed paths only.
   - Staged by explicit path; no __pycache__ or .env in the commits.
   - The paper log was never run (OWNER.md item E) and data\processed\paper_log was not touched; both the dev and TESTER used tmp_path harnesses.
f. Tests read:
   - The paper-log tests assert the exact refusal text, the event, and that ensure_model, load_model and candidates were never called.
   - The reparse tests assert exit 2 and that nothing was written.
   - The ingester tests assert the summary dict and line.
g. Hand check on real data, read-only:
   - The newest adjusted DATE over the 2026 universe is 2026-11-09. Every weekly T from 2026-11-13 on is therefore refused by the new check, consistent with the "No objects to concatenate" crashes on 11-16, 11-23, 11-30 and 12-07.
   - The R21-3 dry run under the stricter type rule still applies 288 of 288 symbols.
- At f7f7e54: invariants 825 passed (pre-commit hook on the tester commit); task files 222 passed.
