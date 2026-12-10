# R24-1 security review (LEAD)

Head SHA: ade93dd (round 3: tests first bb7abe3; round 2: tests first 48566e2, be80629; round 1: 06a8c90, d1e12b8; base 24445e5)
Result: CLEAR at f5a682a (round 4: tests first 0701412, code f5a682a).

## Round 4 (f5a682a)
- **Future sessions come from a committed holiday file per year** (`docs/vanta/nse_holidays_<year>.json`, path in config.py). Only dates after the newest bhavcopy file are predicted. A missing, malformed, mismatched or "TO FILL" file refuses with nothing written, so no MISSED block.
- **The 2027 file is a template** ("TO FILL", empty lists). No holidays were invented.
- **A predicted day can never stand in for data.** decide still refuses when the last price date is before T (stale) or after T, so T itself must have its real file.
- `_settle()` runs first in every writing command. go-live is capped at 60 days ahead.
- Go-time: LEAD fills the 2027 file from NSE's official circular and shows the owner the source. A 2028 file is needed before late December 2027.

Earlier result: CLEAR at ade93dd.

## Rounds 2 and 3 (be80629, ade93dd)
- Round 2 fixes TESTER's five findings. decide only accepts a calendar session that is the last of its week and on or after a recorded go-live. There is no guessed next session. Writes go pending, then chain, then files, and leftovers are moved to abandoned/ (never deleted). Calibration index lines are hash-chained and anchored in decision blocks. A flip-back revision is listed. `go-live` is in WRITING, so CodeGuard applies.
- LEAD finding on round 2 (fixed in round 3): go-live accepted a past date, which would have allowed MISSED blocks before the real start. `record_go_live` now refuses a date before the log clock's IST date, and a non-session inside the calendar, writing nothing. A date beyond the calendar's end is allowed; decide re-checks T. Accepted.
- Operational: run `go-live --date D` on or before D.

## Round 1 (d1e12b8): LOW-1 fixed
- `CodeGuard.check()` returns HEAD, or refuses when the commit is unknown or `git status --porcelain --untracked-files=no -- vanta scripts config.py` shows a staged or unstaged change. GIT_* variables are dropped from the environment, so the hook cannot redirect it.
- Every writing CLI command (decide, mature, recheck, calibrate, mature-calibration, fit-models) checks before anything is read, built or written. Each block carries the proven commit. Read-only commands skip it.
- No CLI flag disables the guard. `guard=None` exists only as a function argument for tests, and a test pins that the CLI default is the real guard.
- Accepted behaviour: with dirty code even a MISSED block is not written. The week is still recorded as MISSED by the next clean run, so nothing can be filled late.
- 15 tests on temp git repos; the mutants (drop the dirty check; tolerate an unknown commit) are killed.

## Original review (24445e5)

## Scope
`vanta/forward_log.py` (new, 741 lines), `scripts/run_forward_log.py` (new, 256 lines), `config.py` (+2 lines: FORWARD_LOG_DIR, FORWARD_LOG_HEAD_FILE), and the two test files. M4, data/ and the old paper log are untouched (diff --stat checked).

## Checked
- **No network, shell or code loading.** The only subprocess is `["git", "rev-parse", "HEAD"]`, with a list argument, no shell, and a timeout of 20 s. There is no pickle, joblib, eval or exec. Models load through `CatBoostRegressor.load_model`, and only after `ModelStore.verify` has checked every file's SHA-256 against the manifest (decide checks the model hash at line 561 before any load).
- **No deletion of evidence.** The only removal is `shutil.rmtree` of the `<year>.partial` folder that the same failed fit created. A leftover `.partial` from an interrupted fit is refused, never removed silently. The chain and the files are append-only, with no delete, rewrite or fill-late method (tests).
- **Deadline.** The clock is `datetime.now(IST)`, injectable for tests, and the deadline is computed in IST (tested with a UTC clock). A late decision writes MISSED and raises.
- **Paths** come from config.py only. The provider's caches go to `forward_log/work`, never `data/processed/m4`.
- **The head file** is written by `write-head` and committed by the owner. `verify-chain --head` refuses a head that names no block.
- No secrets, no personal data, and nothing the app reads.

## LOW-1: the code commit is not proven
`_git_commit()` returns "unknown" on any failure, and the block is still written. A decision can also be made with uncommitted changes to the code. Plan section 5 says each block carries the code commit, and a code change that alters scores needs the owner's approval and closes the log. Both are unenforceable if the block can say "unknown" or name a commit that is not the code that ran.
Fix: `decide`, `mature`, `calibrate` and `fit-models` refuse (write nothing) when the commit is unknown, or when `git status --porcelain` shows changes to tracked files under `vanta/`, `scripts/` or `config.py`. Tests first: an unknown commit is refused; a dirty tracked file under vanta/ is refused; an untracked file elsewhere is allowed. Mutant: drop the dirty check.

## Notes for the go (not findings; from DEV-A's own "NOT verified" list, agreed)
A mechanics rehearsal on real data is required before the owner's go. It must cover M4Provider and m4_training on the real calendar, `inputs_fresh` per block, `next_session` around a holiday, and that `outcomes` gives M4's rows. LEAD measures RAM on the first real `fit-models`.
