CLEAR

Task: APP-1
Role: LEAD (security review, lean mode)
Branch: app/api-snapshot-r2
Head SHA: b98e9b3
Result: CLEAR
Date: 2026-12-08

Reviewed: all of api/, config.py, the lockfile and the import invariant over main...b98e9b3. GET only; tiers checked on the server; 401/403 with an empty body, decided before the snapshot is read; unset or invalid auth = 503, never open; token hashes only, compare_digest over all entries; no token, header or query in logs; no wildcard CORS; docs endpoints off; no decision code, outbound call, order, quantity or broker field; disclaimer enforced by the response models. No .env, data, key or bytecode file in the branch.
1. LOW (before any deployment, not now): no request rate limit; run behind TLS only.
2. LOW (for APP-1b): a future decision_date is accepted and shows as not stale; the exporter must refuse it.
