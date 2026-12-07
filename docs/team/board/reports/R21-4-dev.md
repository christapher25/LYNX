Task: R21-4
Role: DEV-A
Branch: row21/guard-reparse
Head SHA: 483f315
Result: READY
Date: 2026-11-16

## What changed (scripts/history_guard.py; without --expected-reparse nothing changes)
- `verify --expected-reparse PATH`: `load_reparse` validates the R21-3 approved file (needs history_cutoff, a non-empty `approved` list, each entry with symbol / ex_date YYYY-MM-DD / raw_subject / old / new, and old and new listing the same fields including adjustment_factor; values must be null, a string or a number; no duplicate (symbol, ex_date, raw_subject); symbol must be a plain file name, so no `../`). A malformed file, or a history_cutoff different from the snapshot's, is a FAIL with nothing verified.
- S = symbols with an approved entry dated <= the cutoff. If EVERY such entry still holds its `old` values, there is one note, logged once as a WARNING ("reparse list given but not applied ... history compared strictly"), and nothing new is admitted.
- Rule 1, corporate_actions:SYM for SYM in S: take the current history rows, put `old` back on each approved row (it must match exactly one row by ex_date + raw_subject and hold `new` in every listed field). Then remove the --expected-changes rows if SYM is also in that list. The result must equal the snapshot unit through the existing compare (rows, keys, column set, every digest, existing empty-column type tolerance) -> ALLOWED `owner-approved reparse`. A row that still holds `old` fails as "approved change not applied: SYM date 'subject'". A row holding neither fails naming the entry and the fields. A failure in the post-restore compare is suffixed "(after restoring the owner-approved reparse rows)".
- Rule 2, adjusted:SYM, SYM in S: only `adjusted_columns()` may differ -> `owner-approved reparse`.
- Rule 3, features_delivery / features_fno, SYM in S: only `FACTOR_DERIVED_COLUMNS[dataset]` may differ -> `owner-approved reparse (derived)`. Inside a late-filled dataset (--expected-fills), the same admission applies in both of the late-fill compares, and the late-fill ALLOWED line names it.
- Rule 4, universe:<year>: only AVG_TURNOVER may differ (rows, keys, SYMBOL, RANK, FIRST_DATE, delisted status unchanged) -> derived. Only while an applied list is given.
- Everything else unchanged (strict). The summary line gains `owner-approved reparse=N reparse (derived)=M`. Exit codes unchanged.

## The two constants and the block lines they come from
- `features_delivery: {delivery_qty_ratio_20d}`, from features/blocks/delivery.py:145 `adjusted_qty = (df["deliv_qty"] * df["volume_adj_factor"]).where(usable)` -> :151-152 `delivery_qty_ratio_20d`. delivery_pct and its changes do not use the factor.
- `features_fno: {fut_oi, fut_oi_chg_1d, fut_oi_chg_5d, fut_oi_ratio_20d}`, from features/blocks/fno.py:164 `oi = (df["fut_oi_raw"] * df["volume_adj_factor"]).where(usable)` -> :166-172. Roll share, days to expiry, PCR and ban columns do not use the factor.
- The factor only enters the `usable` masks as `> 0`. A re-parse changes a factor from one positive value to another, so the is_missing_* flags cannot move.
- Pinned by `test_r21_4_factor_derived_constants_match_the_blocks`, which runs `compute_delivery_features` / `compute_fno_features` twice (flat factor vs a 0.5 step before an ex-date) and asserts that the moving columns equal the constant exactly.

## Commands and results
- `python -m pytest tests/test_history_guard.py -q` -> 107 passed (29 new R21-4 tests; all earlier guard tests unchanged and green).
- `python -m pytest tests/invariants -q -k "guard or history"` -> 6 passed. Pre-commit full invariant suite on 483f315: passed.
- Tests first: the new tests failed before the code (28 failed; the fixture sanity test passes by design).
- Branch contains main d894e5c (rebase was a no-op).

## Real-data run (2026-11-16 16:12-16:16, after BOARD showed NO JOB RUNNING; read-only)
At 483f315, against the main checkout's snapshot (logs\history_guard in LYNX_V1, read-only; the guard writes nothing on verify), with the not-yet-applied data:
`verify --skip-db --expected-changes docs/agent-team/corrections/2026-11-10_precutoff_corporate_actions.json --expected-fills docs/agent-team/corrections/2026-11-12_guard_expected_fills.json`
- without `--expected-reparse`: exit 0, "history guard passed (1476 allowed)"; ALLOWED counts: new-action adjusted=5, empty-column type=14, owner-approved=114, late fill=1343, owner-approved reparse=0, reparse (derived)=0; 0 FAIL lines.
- with `--expected-reparse <R21-3 dry-run approved file>`: exit 0, the same "passed (1476 allowed)" and the identical counts, 0 FAIL lines, plus exactly one WARNING: "reparse list given but not applied: all 295 approved row(s) dated <= the cutoff still hold their old values; history compared strictly" (297 approved - 2 dated after the cutoff = 295).
Run via a small runner that calls `hg.main(argv, sources=default_sources(skip_db=True) with out_dir = C:\Users\chris\PycharmProjects\LYNX_V1\logs\history_guard)`, because the worktree's own logs\ has no snapshot.

## Tests added (tests/test_history_guard.py, R21-4 section)
Admitted: the full applied list passes with 4 `owner-approved reparse` (corporate_actions x2, adjusted x2) and 5 derived (delivery x2, fno x2, universe:2026); not applied -> note + strict; CLI counts line; CLI warning logged once.
These fail, as the brief requires: an approved symbol with one extra changed row; an approved row holding a third value (names the entry); an approved row not stored; a non-approved symbol's adjusted change; an approved symbol's unadjusted CLOSE change; a delivery column outside the constant; a non-approved symbol's factor-derived delivery/fno change; a universe RANK change; a universe AVG_TURNOVER change while the list is not applied; the list applied for half the symbols ("approved change not applied"); features_flows stays strict; wrong cutoff; 9 malformed files (exit 1, nothing verified).
Together: --expected-changes + --expected-fills + --expected-reparse, with AAA in expected-changes and the re-parse list (one ALLOWED line naming both), and features_delivery late-filled and carrying AAA/BBB's derived change. It passes, and fails without the re-parse file.
Constant pin test (above). Post-cutoff entry test (below).

## Mutation proofs (applied, run, restored with git checkout; tree clean after)
- (a) rule 1 does not check current == new -> test_r21_4_approved_row_holding_a_third_value_fails_naming_the_entry, test_r21_4_list_applied_for_half_the_symbols_fails
- (b) rule 2 admits every column -> test_r21_4_approved_symbol_unadjusted_close_change_fails
- (c) rule 3 admits every symbol -> test_r21_4_derived_feature_change_of_a_non_approved_symbol_fails (+3)
- (d) rule 4 ignores RANK -> test_r21_4_universe_rank_change_fails
- (e1) restore of `old` skipped (fails closed) -> test_r21_4_applied_list_passes_with_the_right_kinds (+2)
- (e2) post-restore compare skipped for approved symbols (any change admitted) -> test_r21_4_approved_symbol_with_one_extra_changed_row_fails

## Differences from the brief / points for LEAD
1. **Entries dated after the cutoff: NOT fully covered by existing rules.** corporate_actions needs no rule (the row is not compared), and adjusted is admitted by the existing "new action after the cutoff" rule once the row has a factor (tested). But the factor-derived FEATURE columns (delivery_qty_ratio_20d, fut_oi*) of such a symbol change in history rows, and no rule admits them. They fail, labelled with NEW_ACTION_LABEL. Pinned by `test_r21_4_entry_dated_after_the_cutoff`. Per the brief I did not widen a rule. This also applies to any ordinary new post-cutoff split/bonus (existing behaviour, not row-21-specific). For this list it does not bite: the 2 real entries dated after 2026-09-29 are JSWDULUX 2026-10-22 (gain, 0.1) and KMEW 2026-11-06 (gain, 0.2), and neither symbol has a features/delivery or features/fno file (checked read-only in the main checkout). It remains a general gap for future post-cutoff splits; LEAD/owner may want a rule later.
2. **A `lose` entry dated after the cutoff** would change adjusted history without a factor-bearing new action, so no existing rule admits it either. The real list has none (both post-cutoff entries are gains).
3. **Indicators (Postgres)**: signals/indicators.py builds from ADJ_CLOSE/ADJ_VOLUME, so S symbols' indicator history will change after a re-adjust + indicator rebuild. The brief keeps it strict, and the planned real run uses --skip-db. Flagging so the post-apply verify plan accounts for it.
4. circuits and pledging read only the DATE spine of the adjusted file, so they are unaffected (strict is right). Breadth: out of scope (LEAD's exemption).
5. The combined corporate_actions ALLOWED line (expected-changes + reparse on one symbol) counts one `owner-approved` and one `owner-approved reparse`.
6. A late-filled unit that also carries derived changes is one ALLOWED line (late fill, naming the derived columns) and counts one late fill plus one derived.
