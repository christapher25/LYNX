CLEAR
Task: R20-9
Role: SECURITY
Branch: row20/data-refresh-chain
Head SHA: 972d89f
Result: CLEAR
Date: 2026-11-12

Reviewed git diff main...972d89f (scripts/run_data_refresh.py, tests/test_run_data_refresh.py). No secrets, no new dependencies, no network calls of its own, no eval/exec/pickle/yaml, no personal data in logs. Without --downstream the behaviour is unchanged.

- Process spawning: every child is subprocess.Popen with a fixed argument list and no shell (shell=True and os.system are asserted absent in the tests). The only variable input is the --start date, which argparse already validates and which goes in as an ISO date.
- Safety: per-symbol feature blocks can only be built through _per_symbol_block, which always passes --no-resume --list-orphans-only, so orphans are listed and never deleted. The chain stops at the first non-zero exit and returns that code. The history guard always runs last, is never skipped by the checkpoint, and its failure stops the run with "do not use the rebuilt data". The guard command passes the owner-approved corrections and fills files from docs/agent-team/corrections/ and --skip-db. --downstream cannot be combined with --only.
- Timeouts: each child has a timeout and is killed on expiry (exit 124).
- Checkpoint (data/processed/data_refresh_checkpoint.json): atomic write (tmp plus os.replace), keyed by start date and today, and a malformed or non-matching file is ignored.

Findings
1. LOW scripts/run_data_refresh.py:_run_child - on timeout only the direct child is killed (proc.kill()), not any grandchildren it started. Risk: a leftover process on a 16 GB laptop. Fix (optional): kill the process tree (taskkill /T on Windows).
2. LOW scripts/run_data_refresh.py:_read_checkpoint - the checkpoint is trusted for the same key, so a stale or hand-edited file could skip a rebuild step. The guard still always runs, and --restart-downstream ignores it. LEAD should use --restart-downstream after changing the code or data mid-run.
3. LOW (operational) - the chain rewrites data under the shared data\ (corporate actions, adjusted, universe, feature blocks, flows, breadth). Under COMMON.md it is a LEAD-only job in the main checkout through scripts\run_job.py. The guard step passes no --exempt-dataset, so the one-time breadth exemption from R20-7 is not applied here; LEAD should confirm how that is meant to work before the real run (a breadth-only guard failure would stop the chain).
