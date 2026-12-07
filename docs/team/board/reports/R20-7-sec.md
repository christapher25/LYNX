CLEAR
Task: R20-7
Role: SECURITY
Branch: row20/guard-late-fills
Head SHA: c40d643
Result: CLEAR
Date: 2026-11-12

Reviewed git diff main...c40d643 (scripts/history_guard.py, tests/test_history_guard.py, docs/agent-team/corrections/2026-11-12_guard_expected_fills.json). No secrets, no new dependencies, no network, no subprocess, no eval/pickle/yaml, no personal data. This change loosens an integrity control, so I checked that it stays within the owner's decision (tasks\R20-7.md, OWNER.md item "circuits: A"):
- Late fills are narrow. Only features_* datasets are accepted. A unit is excused only if resetting the listed columns, on the listed dates only, to the listed missing values reproduces the snapshot unit in every respect (rows, keys, column set, every column digest). A change to a non-missing old value, to an unlisted column or to another date still fails. A malformed file, an unknown or unverified dataset, or a cutoff that differs from the snapshot all fail with exit 1.
- The shipped fills JSON names only features_circuits, 2026-09-28 and 2026-09-29, and the four band columns, which matches the owner decision.
- --exempt-dataset accepts only features_* names that are in the snapshot index. It is logged as an EXEMPT warning and counted ("exempt datasets=N").
- Nothing is exempt by default, and both options are opt-in command-line flags.

Findings
1. LOW scripts/history_guard.py (--exempt-dataset) - an exempted dataset is skipped entirely and the run can still exit 0, so the guard cannot tell a one-time owner exemption from a mistaken or repeated flag. Fix (optional): LEAD uses it once for breadth only, and the run log (EXEMPT line plus exempt datasets=1) goes into the lead's decision entry. A hard-coded allow-list of one dataset would be stricter.
2. LOW scripts/history_guard.py (--expected-fills) - as with --expected-changes (R20-2 finding 1), the guard trusts whatever fills file it is given. LEAD should always pass docs/agent-team/corrections/2026-11-12_guard_expected_fills.json.
