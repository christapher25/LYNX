# Purge schedule (DRAFT, 2026-12-22)

No task is scheduled and nothing is purged by this document. It says what should run once there is a server.

## What is deleted, and when
| Data | Deleted | By |
|---|---|---|
| Account with a deletion request | 30 days after the request | the purge command |
| Orphaned data key of a deleted account | next run | the purge command |
| Payment references and consent records of deleted accounts | after `ACCOUNTING_RETENTION_YEARS` | the purge command |
| Log files (`*.log`, `*.log.N`) in the given folder | older than 90 days | the purge command |
| Server journal (the API writes its log there, not to files) | older than 90 days | journald `MaxRetentionSec=90day` |
| Rate-limit counters (hold the visitor's address) | about 61 seconds | Redis expiry. Turn Redis snapshots off (`--save ""`) so they are not written to disk |
| Database backups | older than 30 days | the backup job |

## What the access logs hold
Method, path and status. No visitor address, no query string, no token. uvicorn's own access log is off (api/server.py, api/main.py).
The reverse proxy must not be given a `log` directive with full addresses; if it ever is, this document changes first.

## The daily run (to be created by the owner, not before)
Once a day at a quiet hour, as the API's user, with the API's environment:

    python -m api.privacy.userstore purge --log-dir /var/log/lynx

- The folder must exist (a link, or anything inside data/, is refused).
- In production it refuses to run while `ACCOUNTING_RETENTION_YEARS` is unset. **Owner: decide the years with an accountant.**
- Exit 0: done, one line of counts. Exit 1: error. Exit 2: refused. Alert on 1 and 2, and if no successful run for two days.
- Restoring a backup brings deleted accounts back until the purge or the deletion is repeated: after any restore, re-apply deletions recorded
  since that backup before opening the service. **Not built: there is no command for this.**

## Open
Deletion through the API (ACCOUNT-1) removes an account at once, so the 30-day step only concerns requests made another way.
