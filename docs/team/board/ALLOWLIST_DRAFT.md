# Permission allowlist: DRAFT for the owner's review (NOT applied)

Written by LEAD on 2026-12-16 (continuous mode, item 4). Nothing here is in any settings file.

**How to apply, if approved:** add the `allow` entries to `C:\Users\chris\PycharmProjects\LYNX-team\bin\tab-settings.json`, which every tab is launched with, under `"permissions": {"allow": [...]}`. Restart the tabs at the next natural restart.

The repository's `.claude/hooks/guard_shell.py` keeps blocking shell access to jobs.json, git hooks and Claude settings whatever this list says.

## Rules used to choose the entries

- The entries are tests, read-only inspection, merging INTO a local branch, and starting or querying jobs that are already on the owner's `scripts/jobs.json` allowlist.
- Excluded:
  - anything that deletes;
  - anything that rewrites or discards history or working-tree changes (rebase, reset, `checkout --`, restore, `clean`, `stash drop`, `branch -D`, `commit --amend`, `push`);
  - anything that reads or writes `.env`, keys or credentials;
  - package installs;
  - network fetches.
- Prefix rules (`:*`) are used only where every continuation of the prefix is safe. Where a prefix could continue into something unsafe, the entry is exact instead.

## Proposed `allow` entries

```json
[
  "Bash(.venv/Scripts/python.exe -m pytest:*)",
  "Bash(python -m pytest:*)",
  "PowerShell(.venv\\Scripts\\python.exe -m pytest:*)",

  "Bash(.venv/Scripts/python.exe -m scripts.ci_equivalent:*)",
  "Bash(.venv/Scripts/python.exe -m scripts.run_job status:*)",
  "Bash(.venv/Scripts/python.exe -m scripts.run_job list:*)",
  "Bash(.venv/Scripts/python.exe -m scripts.run_job wait:*)",
  "Bash(.venv/Scripts/python.exe -m scripts.run_job start:*)",

  "Bash(git status:*)",
  "Bash(git log:*)",
  "Bash(git diff:*)",
  "Bash(git show:*)",
  "Bash(git rev-parse:*)",
  "Bash(git ls-files:*)",
  "Bash(git worktree list:*)",
  "Bash(git branch --show-current)",
  "Bash(git branch -a:*)",
  "Bash(git branch --list:*)",
  "Bash(git merge-base:*)",
  "Bash(git -C:* status:*)",
  "Bash(git -C:* log:*)",
  "Bash(git -C:* diff:*)",

  "Bash(git merge main)",
  "Bash(git merge --no-edit main)",
  "Bash(git merge --no-ff tester/:*)",
  "Bash(git merge --ff-only lead/merge-:*)",
  "Bash(git checkout -b lead/merge-:*)",
  "Bash(git checkout -q -b lead/merge-:*)"
]
```

## Notes, one per entry group

1. **pytest:** runs tests only. The suites write only to temporary folders. The real-data tests read `data/` but never write it, and that is enforced by existing invariants.
2. **ci_equivalent:**
   - Clones into a temporary folder outside the repository and removes only that folder.
   - It does install packages, but into its own throwaway venv, from the committed `requirements/base.txt`; the shared environment is untouched.
3. **run_job:**
   - `start` runs only names that are in `scripts/jobs.json`. The owner commits that file, so the owner's commit is the approval for each job.
   - `status`, `list` and `wait` only read state.
   - **Owner decision:** if you prefer, drop `start` and keep it prompting. It is the only entry that launches long work.
4. **Read-only git:** `status`, `log`, `diff`, `show`, `rev-parse`, `ls-files`, `worktree list`, `merge-base`, and branch listing (not `branch -D` or `-d`).
5. **Merging into a local branch:**
   - Three of these are local merges that never rewrite history: `merge main` into a role branch (your no-rebase rule), `merge --no-ff tester/...` on a LEAD merge branch, and `merge --ff-only lead/merge-...` into main.
   - `checkout -b lead/merge-...` only creates a new branch.
   - A failed merge leaves a conflict for a human or LEAD to resolve. It deletes nothing.
6. **Deliberately left prompting:**
   - `git commit`, because commits stay visible decisions;
   - `git checkout <existing branch>`, which can carry or clash with uncommitted work;
   - `git branch -D` and `git worktree remove`, which delete;
   - any `pip`, `curl` or `Invoke-WebRequest`;
   - `Start-Process`, `schtasks` and `Stop-Process`.

## Not in this list, and why

- `git push`: never (the owner pushes).
- `git rebase`, `git reset`, `git clean`, `git checkout --`, `git restore`, `git stash drop`, `git commit --amend`: these rewrite or discard.
- `rm`, `Remove-Item`, `del`: these delete.
- Anything touching `.env`, `keys/`, `*.pem` or the master key: secrets.

## APPROVED 2026-12-16 12:40, written as `bin/tab-settings.proposed.json`

- Written for the owner to copy over `bin/tab-settings.json`; it applies at the next tab restart.
- The existing `env` block is kept unchanged.
- **One change from the draft:** the three `git -C:* status/log/diff:*` entries are left out. Claude Code accepts the `:*` prefix wildcard only at the end of a rule, so they would not have matched. That leaves 25 entries.
