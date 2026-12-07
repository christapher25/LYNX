CLEAR
Task: R21-2
Role: SECURITY
Branch: row21/reparse-proposal
Head SHA: 23597ce
Result: CLEAR
Date: 2026-11-12

Supersedes the review of 1882509. 23597ce is a merge of main (91790e9) only. The R21-2 files (scripts/propose_corp_action_reparse.py and its tests) are unchanged since 1882509. The run_data_refresh.py content the merge brought in is byte-identical to the R20-9 972d89f version, already CLEAR. git diff main...23597ce is now empty, so this branch has nothing left that main lacks. The reviews of 1882509 (R21-2) and 972d89f (R20-9) apply in full: read-only except the two files under --out-dir, no secrets, no new dependencies, no network, no personal data, fixed-list subprocess calls with no shell.

Findings (unchanged)
1. LOW scripts/propose_corp_action_reparse.py (--out-dir) - unrestricted output directory. Optional: refuse an --out-dir inside data\.
