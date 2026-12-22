# P-ENROL: first-passkey enrolment with a single-use enrolment code (product row 3b)

Status: QUEUED for DEV-A after R26c. Branch `app/passkey-enrol` from main, after R23-2c merges.

Authority:
- SECURITY_STANDARD AUTH-1 (passkeys are the only sign-in), AUTH-3, AUTH-4 and APP-3 (rate limits);
- R23-2c (merged): `/register/*` needs a live session;
- LEAD's decision of 2026-12-16 that the first passkey comes from an enrolment code.

## Scope

1. **Enrolment codes** in the user store:
   - 128-bit or more random, from `secrets`; stored as SHA-256 only;
   - single-use, expiring in 24 h or less (the value comes from config.py);
   - bound to one user id.
2. **Who creates codes:** a CLI for the operator, `scripts/issue_enrolment_code.py --user <id>`. It prints the code once to the terminal, the only place a code is ever shown, and never logs it.
3. **The route:** `POST /enrol/begin` (takes the code) and `/enrol/finish`. They run the R23-2c registration ceremony without a session.
   - A valid code consumes itself and registers the user's FIRST passkey.
   - The route then issues the normal session (AUTH-3, AUTH-4).
   - Rate-limited by R23-2b's limiter, failing closed.
4. **Refusals:** an expired, used, unknown or other-user code gives one uniform error, so the response does not tell an unknown code from a used one.
5. **Not in scope:** email delivery (AUTH-8 needs an email sender, which is an owner decision) and admin UI.

## Tests first

- A code works once and is refused the second time.
- An expired code is refused.
- The code is not in any log line or in the database (hash only).
- A user who already has a passkey cannot use an enrolment code to add one without a session. **Decision:** refused, because adding passkeys needs a session.
- A wrong origin fails during enrolment.
- The route is covered by the limiter.
- The error is uniform across refusals.

Mutation proofs:
- the code not consumed;
- the code stored in plain text;
- the expiry not checked.

## Allowed paths

`api/**`, `scripts/issue_enrolment_code.py`, `config.py` (only the code TTL), and `tests/**`.
No new packages. TESTER writes the -test and the -sec report.
