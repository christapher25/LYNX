CLEAR
Task: R20-4
Role: SECURITY
Branch: row20/unexplained-moves-report
Head SHA: f6deaac
Result: CLEAR
Date: 2026-11-10

Reviewed git diff main...f6deaac (scripts/report_unexplained_moves.py, tests/test_report_unexplained_moves.py). No secrets, no new dependencies, no network calls, no shell/eval/pickle/yaml, no personal data. Read-only on data\; writes only the Markdown report and CSV to the --out path (default under LOG_DIR). No trade execution, no LLM, no signal publication.

Findings
1. LOW scripts/report_unexplained_moves.py:44,69 - symbol names parsed from the refresh logs (\S+) are used as parquet file names without a check, so a crafted log line such as "../x: NEW action ..." could point the read outside the actions dir. Input is a local operator-supplied log, so the risk is minimal and the script only reads. Fix: require the symbol to match ^[A-Z0-9&-]+$ when parsing.
2. LOW scripts/report_unexplained_moves.py:222 - --out is unrestricted; an operator could point it at a tracked or data\ path. Fix (optional): refuse an --out inside data\.
