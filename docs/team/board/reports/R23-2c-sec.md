Task: R23-2c
Role: TESTER (security pass)
Branch: tester/R23-2c
Head SHA: 20310cc
Date: 2026-12-16
Result: CLEAR

CLEAR at 20310cc for merge after R23-2b, with the hardening items below (details in R23-2c-test.md).
- No password anywhere; user verification required on registration and sign-in; origin and RP ID checked by the library; challenges single-use (consumed before the signature check), purpose- and user-bound, 5-minute TTL, stored as SHA-256 only.
- Tokens stored as SHA-256 only; access <= 15 minutes enforced by Settings; refresh rotates and reuse revokes the session (tested, including concurrency); session row read on every request (no cache), logout and revoke_all take effect on the next request.
- Failures: one generic empty 401 for every sign-in refusal, byte-identical across causes (no oracle for unknown credential vs bad signature); reasons go to the log only, with no token or secret in them; IDOR answers an identical 404.
- Fail closed: no sign-in service without RP ID, origin and name configured (503); a build failure logs the exception type only and stays unavailable; sign-in routes are the rate limiter's strict class and fail closed when Redis is down.
- Data: device labels encrypted under the user's own key; account deletion removes sessions and credentials; listing never exposes keys or counters.
- LOW: Settings does not validate refresh_ttl_s, accepts blank values and an http origin (pinned). INFO: no absolute session ceiling; no step-up for adding a passkey; CORS GET-only; IPv6 /64 rotation (R23-2b) loosens the cap on unauthenticated challenge writes.
- Dependencies: webauthn==3.0.1, cbor2==6.3.0, pyOpenSSL==26.5.1, pyasn1 0.6.5, pyasn1_modules 0.4.2 pinned in serve.txt and lockfile; I did not re-run pip-audit (no network); LEAD to confirm pyasn1 and pyasn1_modules were in the audit (DEV's note).
