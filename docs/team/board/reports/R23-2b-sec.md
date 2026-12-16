Task: R23-2b
Role: TESTER (security pass, lean)
Branch: tester/R23-2b
Head SHA: 0dd3447
Date: 2026-12-16
Result: CLEAR

CLEAR at 0dd3447 for merge, with two LOW hardening items (details in R23-2b-test.md findings 1-2).
- Secrets: the token reaches Redis only as a 32-hex sha256 prefix (test and mutant); Redis URL/password never in errors (type name only) or logs; the 413/429 paths log no headers.
- Fail-safe: sign-in class fails CLOSED (503) on any store error, including unexpected exceptions; read-only fails open with one WARNING a minute; circuit bounds the cost of a dead Redis.
- Bypass attempts: percent-encoded and dot-segment sign-in paths are still counted strict; lookalike paths are not over-limited; header oddities do not crash.
- Request guards: body, chunk and Content-Length limits hold, slow body 408, handler 504; localhost-only bind, server timeouts set.
- Dependency: redis==8.2.0 pinned in serve.txt and lockfile; DEV's pip-audit clean (not re-run, no network).
- LOW: IPv6 /64 rotation and IPv4-mapped duplicates weaken per-IP and sign-in caps (xfail pinned). INFO: no trusted-proxy setting yet; sync Redis call in async middleware.
