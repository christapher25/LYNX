CLEAR
Task: R21-1
Role: SECURITY
Branch: row21/parser-fix
Head SHA: 2c9edf7
Result: CLEAR
Date: 2026-11-12

Supersedes the review of 7430cd6. 2c9edf7 is a merge of main only. git diff main...2c9edf7 still touches just data/corporate_action_parser.py and tests/test_corporate_action_parser.py, and both are unchanged since 7430cd6. The history_guard.py content the merge brought in is the R20-7 c40d643 code, already CLEAR. The review of 7430cd6 applies in full: regex parsing of untrusted NSE text only, no nested quantifiers (no catastrophic backtracking), fails closed (a non-equity bonus or a split with equal, zero or missing face values gets low confidence and no factor), no secrets, no new dependencies, no network, no file or process access, no personal data.

Findings
1. LOW data/corporate_action_parser.py:_NON_EQUITY_BONUS - a keyword match is the only signal, so a genuine equity bonus whose subject contains one of those words would lose its factor. This fails safe; it is a data-quality question for VERIFIER (carried over).
