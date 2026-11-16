APPROVED
Task: R20-7
Role: VERIFIER
Branch: row20/guard-late-fills
Head SHA: c40d643
Result: APPROVED
Date: 2026-11-12

No BLOCKING findings. git diff main...c40d643 = exactly the 3 allowed paths (scripts/history_guard.py, tests/test_history_guard.py, docs/agent-team/corrections/2026-11-12_guard_expected_fills.json); the docs file content is exactly the brief's. Tests re-run in LYNX_V1-verify: 78 passed in 11 s. I also re-ran the read-only dry check on the real snapshot and data (nothing written; Sources with out_dir = LYNX_V1\logs\history_guard, skip_db, only features_circuits): WITH the fills file: 0 failures, kinds {owner-approved late fill: 1343}, 1343 allowed; WITHOUT the fills file: 1343 failures. This matches the brief's expected numbers and the dev's.

## Findings
1. MINOR (brief (e)2, safe direction): the mask sets the admitted columns to their missing values on ALL rows of the listed dates. A symbol that had a real band on one listed date (unchanged) and a late fill on the other would fail even though only one date legitimately changed (the unit differs, the mask overwrites the real value, the digest then mismatches). Over-strict, never over-permissive; the real data shows 0 such units. No action unless a future run reports one.
2. MINOR (brief (f)6/7): --exempt-dataset is a plain CLI flag, so nothing in the guard ties the exemption to the single breadth rebuild; LEAD must pass it only for that one run and the job line should not keep it. Same class as R20-2 finding 2 (trusted input). Optional fix: log the flag value and the run id in the job record.
3. MINOR (brief (e)1): two fill entries for the same dataset: the second silently replaces the first in `fills_by_ds` (verify). The effect is stricter, not looser (the first entry's columns/dates are dropped), and the committed file has one entry. Fix (optional): reject duplicate datasets in load_fills.
4. INFO: an exempt dataset still goes through the earlier "in the index but cannot be enumerated now" check, so a missing breadth directory fails even when exempt. That is stricter than the brief and sensible.

## Gate checks (empty and missing inputs tried, after the R20-8 lesson)
- Missing/NaT dates in a unit: the mask uses `to_datetime(...).dt.normalize().isin(dates)`, so a NaT row is never masked and remains a difference -> the unit fails (does not fail open).
- Empty `dates`, empty `missing_values`, non-null/bool/number missing values, non-string dataset, non features_ dataset, wrong history_cutoff, unknown or unverified dataset: all rejected (load_fills / verify), CLI exit 1 with nothing verified (T7).
- Empty fills list: accepted and inert (no unit gets tolerance).
- Unit with old or new None (rows added/removed, unit missing) fails as before; added/removed rows fail even on listed dates (T5).
- A unit that does not differ is not touched or counted. Non-listed datasets and corporate_actions / adjusted / universe keep their rules (T6, T10).

## Checks that passed
- (e)2: ALLOWED only if, after masking the admitted columns on the admitted dates, the unit equals the snapshot in every respect (rows, keys, column set, every column digest), else it fails and names the columns still differing "after masking"; dtype kept via `frame.loc[mask, col] = value` (T8 bool and float64 fixture), a value that cannot be set leaves the unit failing.
- (e)3: old non-missing value changed on a listed date fails (T2); a third date fails (T3); an unlisted column (hit_upper_circuit) fails (T4); a column not admitted cannot be masked.
- (e)5: Report.kinds has "owner-approved late fill"; the final counts line prints it; "exempt datasets=N" printed.
- (f): exempt names must start with features_ and be in the index, else FAIL / exit 1 (T9); an exempt dataset is not compared, one WARNING "EXEMPT <name>: not verified in this run (owner-approved one-time exemption)" per dataset; nothing is exempt by default (no config or env var read).
- Mutation proofs M1-M5 each map to a test I read (T2, T3, T4, T6, T9); the dev disclosed and fixed two inert-mutant cases (T6 fixture, the exempt-name test), which is the right handling.
- Conventions: Loguru, paths via Sources/config, no deletion, no new dependency. No pre-registered value touched; no snapshot or digest changed. Not re-run: tests/invariants (author's pre-commit; TESTER).
