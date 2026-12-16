# LYNX security standard and threat model (R23-0)

Status: **APPROVED by the owner on 2026-12-09, with changes**: corrections to G1 and G7, the new row R23-0a, the new section SEC-LLM,
master-key custody (DATA-9), account recovery (AUTH-8), and the decisions in section 9. Order of work: R20-16, then R24-1 (forward log
build), then R23-0a, R23-1 and on (section 7).
Scope: the API (`api/`), the website (`web/`), the mobile app (`mobile/`), the nightly pipeline (`scripts/`, `signals/`, `data/`), the
database and cache (`docker-compose.yml`: Postgres, Redis, Neo4j), and the payment webhooks (not built yet).
Out of scope here: `vanta/`, `data/` contents and the paper log are not changed by any R23 row.

## 1. Targets

| Surface | Standard | Level |
|---|---|---|
| API, website | OWASP ASVS 4.0.3 | Level 2 |
| Mobile app | OWASP MASVS 2.x | L1 (MASVS-STORAGE, CRYPTO, AUTH, NETWORK, PLATFORM, CODE, PRIVACY) + MASVS-RESILIENCE basics |
| All | OWASP Top 10 (2021), OWASP Mobile Top 10 (2024) | mapped in sections 4 and 5 |
| Personal data | India DPDP Act 2023 | consent, export, deletion, retention (R23-1) |

**The proof rule.** A control counts as in place only when a named test proves it, and the test fails when the control is removed. The
test is committed before the code, as in every LYNX row. Each row's report lists the mutant used for each control and shows that it
dies. "Design only" controls (for example Play Integrity before release) are marked so and have no test until they are switched on.

## 2. What exists today (baseline)

Each of these is already proved by a test in the repository.

| Area | Control in place | Proving test(s) |
|---|---|---|
| API auth | Bearer tokens are never stored. The server keeps `sha256(token)` and compares every entry with `hmac.compare_digest` (no early exit). Tokens are 256-bit random. | `tests/api/test_api_auth.py::test_lookup_uses_compare_digest_on_every_entry`, `test_equal_length_wrong_token_is_refused`, `test_two_tokens_differ` |
| API auth | Missing, malformed or unknown token gives 401 with an empty body. Too low a tier gives 403 with an empty body. A missing or invalid token file gives 503, never open access. | `tests/api/test_api_app.py::test_tier_matrix`, `test_malformed_authorization_is_401_empty`, `test_unset_auth_file_is_503_never_open`, `test_bad_auth_file_is_503` |
| API auth | No token in the query string. A second `Authorization` header never upgrades. | `tests/api/test_APP-1_tester.py::test_token_in_the_query_string_is_not_accepted`, `test_a_second_authorization_header_never_upgrades` |
| API surface | GET only (others are 405). No docs or OpenAPI endpoints. HEAD and OPTIONS leak nothing. | `test_every_other_method_is_405`, `test_the_app_has_get_routes_only`, `test_no_docs_or_schema_endpoints`, `test_head_and_options_leak_nothing` |
| API output | Strict pydantic models. Every signal carries the disclaimer. No stop, target, quantity or broker field. | `test_a_signal_cannot_be_serialised_without_the_disclaimer`, `test_no_stop_target_quantity_or_broker_field_anywhere` |
| API input | The snapshot is validated by strict models. Deep nesting and recursion are refused. An invalid snapshot gives 503. | `tests/api/test_api_snapshot.py::test_every_bad_fixture_is_refused`, `test_deeply_nested_snapshot_is_refused` |
| API headers | `Cache-Control: no-store` on every response. CORS only for listed origins; a wildcard is refused at start. | `test_no_store_on_every_response`, `test_cors_only_for_listed_origins`, `tests/api/test_api_config.py::test_wildcard_origin_is_refused` |
| Logging | Request logs hold method, path and status only. The token never reaches logs or bodies. | `test_the_token_never_appears_in_logs_or_bodies` |
| Web session | The token is kept only in an `HttpOnly; SameSite=Strict; Path=/` cookie, `Secure` in production. Sign-in and sign-out refuse a foreign or missing Origin. | `web/test/session.test.ts` |
| Web headers | CSP with a per-request nonce (no `unsafe-inline`), `frame-ancestors 'none'`, `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy: same-origin`, no `X-Powered-By`. | `web/test/static-scan.test.ts`, `web/test/tester-app2.test.ts` |
| Mobile storage | Tokens only in `expo-secure-store`, `WHEN_UNLOCKED_THIS_DEVICE_ONLY`. `allowBackup: false`. No biometric permissions. | `mobile/test/static-scan.test.ts` |
| Mobile network | `https://` always. `http://` only in a dev build and only for localhost or the emulator. GET only; redirects refused. | `mobile/test/address.test.ts`, `mobile/test/client.test.ts` |
| Mobile platform | Content covered whenever the app is not active; data dropped after 5 minutes away. | `mobile/test/background.test.ts` |
| Repository | A pre-commit invariant suite runs on every commit and must not be bypassed. `web/` and `mobile/` ignore `.env*`. | `.githooks/pre-commit`, `static-scan` `.gitignore` tests |
| CI | `.github/workflows/ci.yml` runs the invariant suite on every push and pull request to main, and fails if no test is collected. It runs no scanner yet (G7). | `.github/workflows/ci.yml` |

### Gaps found while writing this (to be fixed in the rows named)

| # | Gap | Risk | Row |
|---|---|---|---|
| G1 | The repository root has **no committed `.gitignore`**. A root `.gitignore` exists in the main checkout, but `.git/info/exclude` lists it (and `.env`), so it was never committed. Worktrees, fresh clones and CI checkouts do not ignore `.env`. | Secret leak to git | **R23-0a** |
| G2 | `docker-compose.yml` publishes Postgres, Redis and Neo4j on all interfaces, with default passwords (`lynx_dev_only`) and no Redis password. A live risk on the owner's laptop today. | Data access from the LAN | **R23-0a** (dev), R27 (prod) |
| G3 | API tokens are static and long-lived. Revoking one means editing the hash file; there are no expiry, refresh or sessions. | Stolen token stays valid | R23-2 |
| G4 | No rate limiting, lockout, request-size limit or timeouts on the API or the web sign-in. | Brute force, DoS | R23-3 |
| G5 | Web headers lack HSTS and Permissions-Policy. The API sends no security headers beyond `no-store`. | Downgrade, feature abuse | R23-3 |
| G6 | The signal snapshot is validated but not signed. The API would serve any well-formed file placed at the path. | Tampered signals | R23-3 |
| G7 | CI exists (`.github/workflows/ci.yml` runs the invariant suite on push), but it runs no secret scanning, SAST, dependency audit or SBOM. (The draft wrongly said there was no CI.) | Supply chain | R23-4 (scanners added to `ci.yml`) |
| G8 | No user, admin, payment or personal-data store exists yet. Its controls must exist before the first personal field is stored. | Privacy breach | R23-1, R23-2 |
| G9 | Mobile has no `FLAG_SECURE` on signal screens and no integrity check. | Screen capture, tampered client | R23-5 |

## 3. Control catalogue

IDs are stable; tests and reports refer to them. "Test" names the test that will prove the control. It is written first, in the row named.

### SEC-DATA: personal data (R23-1)
| ID | Control | ASVS / MASVS | Test (to write) |
|---|---|---|---|
| DATA-1 | Personal-field register (`docs/security/PERSONAL_DATA.md`): every personal field, why it is needed, retention. A model field holding personal data that is not in the register fails. **At launch the register holds exactly three fields: email, payment reference and device label** (owner, 2026-12-09). Any other field needs the owner's approval first. | ASVS V8.3.4 | `test_every_personal_field_is_registered`, `test_register_holds_only_the_launch_fields` |
| DATA-2 | AES-256-GCM envelope encryption per field (cryptography lib). A random 96-bit nonce per value. A per-key-version data key wrapped by a master key held outside the DB and git. The key ID is stored with each value. | V6.2.1–6.2.5, V6.4.1 | `test_ciphertext_round_trip`, `test_db_column_holds_no_plaintext`, `test_tampered_ciphertext_is_refused`, `test_nonce_never_repeats` |
| DATA-3 | Key rotation command: re-wraps or re-encrypts to the new key ID; old values stay readable until rotated; it is idempotent. | V6.4.2 | `test_rotation_rewrites_every_value_and_old_key_can_be_retired` |
| DATA-9 | **Master-key custody** (for DATA-2 and DATA-3), owner 2026-12-09. An encrypted offline backup of the master key, kept off the laptop and apart from any DB backup. A documented recovery procedure (`docs/security/KEY_RECOVERY.md`): restore the key from the backup into a fresh store and read every value. A **rotation drill**: back up, rotate, remove the live key, restore from the backup, read every value, retire the old key. | V6.4.1, V6.4.2 | `test_rotation_drill_restores_from_backup_and_reads_every_value`, `test_key_backup_is_encrypted`, `test_recovery_doc_names_every_step` |
| DATA-4 | Blind index `HMAC-SHA256(index_key, normalised value)` for email and phone lookups. Its key is separate from the encryption keys. | V6.2 | `test_lookup_by_email_uses_blind_index`, `test_blind_index_key_differs_from_data_key` |
| DATA-5 | API tokens are 256-bit random and stored only as SHA-256 hashes (owner, 2026-12-09). No passwords exist (AUTH-1). Argon2id (OWASP parameters) applies only if passwords are ever added. | V2.4.1, V2.4.4 | existing `test_hash_is_sha256_hex`, `test_no_password_field_in_any_model` |
| DATA-6 | Log scrubbing: emails, phones, tokens, card-like numbers and names are redacted before any sink. | V7.1.1, V7.1.2 | `test_log_scrubber_redacts_personal_data` (every sink) |
| DATA-7 | DPDP: a consent record (what, when, version); data export (JSON of everything held); deletion (hard delete plus crypto-shred of the data key); retention purge job. **Retention (owner, 2026-12-09):** a deleted account's data is purged within 30 days; logs are kept 90 days; consent records and payment references are kept for the statutory accounting period, held as a config value. The owner confirms the years with an accountant before launch, and the purge job refuses to run in production while the value is unset. | V8.3.1–8.3.8 | `test_export_contains_every_registered_field`, `test_delete_leaves_no_personal_row`, `test_deleted_account_purged_within_30_days`, `test_logs_purged_after_90_days`, `test_accounting_retention_unset_refuses` |
| DATA-8 | Error responses carry no personal data or stack traces. | V7.4.1 | `test_500_body_is_generic` |

### SEC-AUTH: authentication and sessions (R23-2)
| ID | Control | ASVS / MASVS | Test (to write) |
|---|---|---|---|
| AUTH-1 | **Passkeys (WebAuthn, fingerprint or face on the device) are the only sign-in. No password and no password fallback exist** (owner, 2026-12-09). Challenge single-use and bound to origin and RP ID, user verification required, sign counter checked. | V2.7, V2.8 | `test_assertion_with_reused_challenge_fails`, `test_wrong_origin_fails`, `test_counter_regression_fails` |
| AUTH-2 | Mobile biometric unlocks a device-held key only; the server never receives biometric data. | MASVS-AUTH-2 | `static-scan: no biometric payload in any request` |
| AUTH-3 | Access tokens live 15 minutes or less. Refresh tokens rotate on use; reuse of an old refresh token revokes the whole family. | V3.5, V3.3 | `test_expired_access_token_401`, `test_refresh_reuse_revokes_family` |
| AUTH-4 | Server-side session store: sign-out and admin revoke take effect on the next request. | V3.3.1, V3.3.4 | `test_revoked_session_401` |
| AUTH-5 | Web: CSRF token (double-submit or synchroniser) on every state-changing request, in addition to SameSite=Strict and the Origin check. | V4.2.2 | `test_post_without_csrf_token_403` |
| AUTH-6 | Admin: a separate route prefix, MFA required, deny by default, an append-only audit log of every admin action. | V4.1.3, V4.3.1, V7.2.2 | `test_admin_route_without_mfa_403`, `test_every_admin_route_writes_audit`, `test_new_route_is_denied_by_default` |
| AUTH-7 | Broken access control: tier matrix (Lite cannot reach Pro or Max data), IDOR (user A cannot reach B's data), expired or revoked token refused. | V4.1.1, V4.2.1 | existing `test_tier_matrix`, plus `test_idor_other_users_resource_404` |
| AUTH-8 | **Account recovery by email** (owner, 2026-12-09). The code is random, single-use, short-lived (15 minutes, a config value), stored only as a hash, and rate-limited per account and per IP. A valid code only allows registering a **new passkey**; it never signs the user in by itself. Recovery revokes all sessions and refresh tokens and notifies the user by email. The response never reveals whether an email address has an account. | V2.5.1–2.5.7 | `test_recovery_code_single_use`, `test_recovery_code_expires`, `test_recovery_rate_limited`, `test_recovery_requires_new_passkey`, `test_recovery_revokes_all_sessions`, `test_recovery_notifies_user`, `test_recovery_does_not_reveal_account` |

### SEC-APP: hardening (R23-3)
| ID | Control | ASVS | Test (to write) |
|---|---|---|---|
| APP-1 | All input through pydantic models with `extra="forbid"`; DB only through parameterised SQLAlchemy. No f-string SQL outside the read-only guard. | V5.1, V5.3.4 | `test_no_raw_sql_string_formatting` (static scan), per-route schema tests |
| APP-2 | Security headers. Web: add HSTS (`max-age=63072000; includeSubDomains`) and Permissions-Policy. API: `nosniff`, `frame-ancestors 'none'` CSP, HSTS, `Referrer-Policy: same-origin` (keep the Origin fix). | V14.4 | `test_api_security_headers_on_every_response`, web header test extended |
| APP-3 | Redis-backed rate limits on sign-in, sign-up and every route; exponential backoff; account lockout with notification; body-size limit; server timeouts. Implementation (R23-2b): `api/ratelimit.py` (fixed window in Redis, per IP and per token, 429 + Retry-After; sign-in routes fail closed with 503 when Redis is down, read-only routes fail open with a warning), `api/guards.py` (413, 408, 504), `api/server.py` (uvicorn timeouts). Lockout and sign-up limits come with the sign-in routes (R23-2c). | V2.2.1, V11.1.4, V13.1 | `test_sign_in_rate_limited`, `test_lockout_notifies`, `test_body_over_limit_413` |
| APP-4 | CORS allow-list of our own origins only (in place); credentials only where cookies need them. | V14.5.3 | existing CORS tests |
| APP-5 | Signal integrity: the pipeline signs `sha256(snapshot)` with Ed25519. The API holds only the public key and refuses an unsigned or altered snapshot (503). | V10.3.2, V6.2 | `test_unsigned_snapshot_503`, `test_altered_byte_503`, `test_wrong_key_503` |
| APP-6 | Immutable signal log hash-chained (`h_n = sha256(h_{n-1} ‖ entry)`); a verifier detects any edit, insert, delete or reorder. | V7.3.3 | `test_chain_detects_edit_insert_delete_reorder` |

### SEC-SUPPLY: supply chain and secrets (R23-4)
| ID | Control | Test (to write) |
|---|---|---|
| SUP-1 | **(R23-0a)** Root `.gitignore` committed with `.env*` (except `.env.example`), keys and token files, and removed from the local exclude list (fixes G1). | `test_root_gitignore_ignores_env_and_keys`, `test_root_gitignore_is_tracked` |
| SUP-2 | gitleaks in the pre-commit hook and as a job in `.github/workflows/ci.yml`. | `test_pre_commit_runs_gitleaks` (hook content); a CI job with a planted fake secret must fail |
| SUP-3 | bandit, semgrep, pip-audit, npm audit and eslint-plugin-security as jobs in `.github/workflows/ci.yml`, failing on high severity. | CI config test, plus one planted finding per tool |
| SUP-4 | Dependabot; pinned lockfiles (exist: `requirements/lockfile.txt`, `package-lock.json`); a CycloneDX SBOM per release. | `test_lockfiles_pinned`, release job produces the SBOM |
| SUP-5 | Secret-exposure runbook: rotate, revoke, purge history. | document check |
| SUP-6 | **(R23-0a)** Dev compose binds Postgres, Redis and Neo4j to 127.0.0.1 only, with passwords from `.env`, Redis started with `requirepass`, and no default passwords anywhere: compose refuses to start if a password is unset (fixes G2). | `test_compose_binds_localhost_and_has_no_default_passwords`, `test_redis_requires_password` |

### SEC-MOB: mobile (R23-5)
| ID | Control | MASVS | Test (to write) |
|---|---|---|---|
| MOB-1 | Release builds: Hermes, no debug logging, no secrets in the bundle. | CODE-4, STORAGE-2 | `static-scan: no console.* in release paths, no key-like strings in bundle` |
| MOB-2 | `FLAG_SECURE` on signal screens; background cover (in place). | PLATFORM-3 | `test_signal_screens_set_secure_flag` |
| MOB-3 | TLS only; `usesCleartextTraffic=false`; no ATS exceptions. | NETWORK-1 | app.json / manifest scan |
| MOB-4 | Play Integrity / App Attest before paid content: **design now, switch on at release**. | RESILIENCE-1..3 | none until switched on |

### SEC-LLM: the Qwen extractor and the explanation layer (OWASP Top 10 for LLM Applications, 2025)
Owner's addition, 2026-12-09. These apply in the stages that build each component (the knowledge-graph extractor and the explanation
layer), with tests written first there. The LLM never decides, scores or ranks (CLAUDE.md); these controls make that provable.

| ID | Control | OWASP LLM | Test (to write) |
|---|---|---|---|
| LLM-1 | Announcement text is untrusted data. It is passed only as delimited data, never as instructions. The extractor has no tools, network or write access. | LLM01 prompt injection, LLM06 excessive agency | `test_planted_instructions_in_announcements_change_nothing`: fixtures with planted instructions ("ignore previous instructions", fake schema fields, fake source spans, requests to rank a stock); the output equals the clean run or is refused |
| LLM-2 | Extractor output is validated against its strict schema (`extra="forbid"`); anything else is refused, never repaired. Every `source_span` must occur verbatim in the source text, or the fact is dropped. | LLM05 improper output handling, LLM09 misinformation | `test_extractor_output_off_schema_is_refused`, `test_source_span_not_verbatim_is_dropped` |
| LLM-3 | Explanations are rendered as plain text only on web and mobile: no HTML, Markdown links or script. | LLM05 | `test_explanation_is_plain_text_web`, `test_explanation_is_plain_text_mobile` |
| LLM-4 | An explanation states only facts present in the decision's evidence. Any number, name or claim not in the evidence makes the whole explanation fall back to the fixed template. | LLM09 misinformation | `test_fact_not_in_evidence_falls_back_to_template` |
| LLM-5 | The LLM can never change a signal: signal, score, rank, publication flag and every number in the snapshot are identical with the LLM on, off, or returning adversarial text. | LLM06 excessive agency | `test_llm_cannot_change_a_signal` |
| LLM-6 | No secret, token or personal data in any prompt; prompts and outputs pass the log scrubber (DATA-6). | LLM02 sensitive information disclosure | `test_prompt_holds_no_secret_or_personal_data` |

### SEC-PERF: abuse resilience (R23-6)
| ID | Control | Test |
|---|---|---|
| PERF-1 | p95 under 200 ms at 1,000 concurrent users on the cached snapshot (locust, local stack). | locust run report with thresholds that fail the job |
| PERF-2 | An index for every query; Redis cache; no per-request signal computation (in place: the API computes nothing). | `EXPLAIN` test per query; existing `test_snapshot_is_read_per_request` |

## 4. OWASP Top 10 (2021) mapped to our code

| Risk | Where it applies | Controls |
|---|---|---|
| A01 Broken access control | `api/main.py` `require()`, future user and admin routes | AUTH-6, AUTH-7, deny by default |
| A02 Cryptographic failures | Token hashing, personal data, snapshot signing | DATA-2..5, APP-5 |
| A03 Injection | Future SQLAlchemy queries; `history_guard` read-only SQL (identifiers from code constants, values parameterised) | APP-1 |
| A04 Insecure design | Payments, refresh tokens, signal log | STRIDE (section 6), AUTH-3, APP-6 |
| A05 Security misconfiguration | Compose ports and passwords, headers, CORS, docs endpoints (off) | SUP-6, APP-2, APP-4 |
| A06 Vulnerable components | `requirements/*.txt`, `web/` and `mobile/` npm | SUP-3, SUP-4 |
| A07 Identification and authentication failures | Token sign-in today, passkeys next | AUTH-1..5, APP-3 |
| A08 Software and data integrity failures | Snapshot file, signal log, CI, webhooks | APP-5, APP-6, PAY-1 |
| A09 Logging and monitoring failures | loguru logs, admin audit | DATA-6, AUTH-6, R27 alerts |
| A10 SSRF | API base URL typed in mobile and set in web env; the server fetches no user URLs | MOB-3, address check (in place) |

## 5. OWASP Mobile Top 10 (2024) mapped

| Risk | Controls |
|---|---|
| M1 Improper credential usage | Secure store only (in place), MOB-1 |
| M2 Inadequate supply-chain security | SUP-3, SUP-4; exact npm versions (in place) |
| M3 Insecure authentication / authorisation | AUTH-1..4, server-side tiers (in place) |
| M4 Insufficient input/output validation | `lib/views.ts` treats every body as untrusted (in place), APP-1 |
| M5 Insecure communication | https only (in place), MOB-3 |
| M6 Inadequate privacy controls | DATA-1, DATA-7; no analytics SDK (in place) |
| M7 Insufficient binary protections | MOB-1, MOB-4 |
| M8 Security misconfiguration | `allowBackup: false`, blocked permissions (in place) |
| M9 Insecure data storage | Secure store, data dropped after 5 minutes away (in place) |
| M10 Insufficient cryptography | Platform keystore only; no custom crypto in the app |

## 6. STRIDE threat model

S spoofing, T tampering, R repudiation, I information disclosure, D denial of service, E elevation of privilege.
"Test" is the proving test (existing ones are in section 2; the rest are written first in their row).

### 6.1 Users (subscribers)
| STRIDE | Threat | Control | Test |
|---|---|---|---|
| S | Stolen or guessed token used to sign in | AUTH-1, AUTH-3, APP-3 | `test_sign_in_rate_limited`, `test_expired_access_token_401` |
| S | Phishing of credentials | Passkeys are origin-bound (AUTH-1); no password exists to phish | `test_wrong_origin_fails` |
| S | Account takeover through recovery | AUTH-8: single-use, short-lived, rate-limited email codes; recovery needs a new passkey, revokes all sessions and notifies the user | `test_recovery_requires_new_passkey`, `test_recovery_revokes_all_sessions`, `test_recovery_notifies_user` |
| R | User denies an account change or a deletion request | Consent and account events logged with time and actor (DATA-7) | `test_consent_record_written` |
| I | One user reads another's data (IDOR) | AUTH-7 | `test_idor_other_users_resource_404` |
| E | Lite user reaches Pro or Max data | Server-side tiers | `test_tier_matrix` (exists) |
| D | Credential stuffing locks out real users | Per-IP plus per-account limits, notification instead of a hard permanent lock | `test_lockout_notifies`, `test_lockout_expires` |

### 6.2 Admin
| STRIDE | Threat | Control | Test |
|---|---|---|---|
| S | Admin account taken over | MFA required (passkey plus a second factor), separate route | `test_admin_route_without_mfa_403` |
| T | Admin edits signals or the log | No admin write path to snapshots; signal log hash-chained (APP-6) | `test_chain_detects_edit_insert_delete_reorder` |
| R | Admin denies an action | Append-only audit log of every admin call (AUTH-6) | `test_every_admin_route_writes_audit` |
| I | Admin bulk-exports personal data | Export is per-user, audited, rate-limited | `test_admin_export_is_audited` |
| E | A new route is reachable without the admin check | Deny by default: a router-level dependency and a route inventory test | `test_new_route_is_denied_by_default` |

### 6.3 API
| STRIDE | Threat | Control | Test |
|---|---|---|---|
| S | Forged bearer token | Hash lookup with compare_digest (in place); short-lived tokens (AUTH-3) | `test_equal_length_wrong_token_is_401` (exists) |
| T | Altered snapshot served | Ed25519 signature check (APP-5) | `test_altered_byte_503` |
| R | No record of who fetched what | Access log of user ID, route and status, no token (DATA-6) | `test_access_log_has_user_not_token` |
| I | Token or personal data in logs or errors | Path-only logs (in place), scrubber (DATA-6), generic 500 (DATA-8) | `test_the_token_never_appears_in_logs_or_bodies` (exists), `test_500_body_is_generic` |
| I | Cross-origin reads | CORS allow-list (in place), no wildcard | `test_cors_only_for_listed_origins` (exists) |
| D | Request floods, huge bodies, slowloris | APP-3 limits and timeouts; GET only (in place) | `test_body_over_limit_413`, `test_rate_limit_429` |
| E | Method or path tricks reach a handler | GET only, no docs (in place) | `test_every_other_method_is_405` (exists) |

### 6.4 Web server (Next.js)
| STRIDE | Threat | Control | Test |
|---|---|---|---|
| S | CSRF signs a user in or out | SameSite=Strict, Origin check (in place), CSRF token (AUTH-5) | `web/test/session.test.ts` (exists), `test_post_without_csrf_token_403` |
| T | XSS injects script | CSP nonce, no unsafe-inline (in place); React escaping; no `dangerouslySetInnerHTML` | static scan (exists), add a `dangerouslySetInnerHTML` ban |
| I | Token read by JavaScript | HttpOnly cookie (in place) | `web/test/session.test.ts` |
| I | Clickjacking, referrer leaks | `frame-ancestors 'none'`, DENY, same-origin referrer (in place); HSTS (APP-2) | web header tests |
| D | Sign-in form flood | APP-3 on the sign-in route | `test_web_sign_in_rate_limited` |
| E | Server-side fetch to an attacker URL | API base URL from server env only, never from the request | `test_api_base_url_never_from_request` |

### 6.5 Mobile app
| STRIDE | Threat | Control | Test |
|---|---|---|---|
| S | Fake API server (typed address) | https only in release (in place); certificate validation by the platform; no pinning bypass | `mobile/test/address.test.ts` (exists) |
| T | Repackaged app shows altered signals | TLS to our API now; the on-device Ed25519 check of the snapshot (APP-5 public key) is switched on with MOB-4 at release (owner, 2026-12-09) | `test_app_refuses_unsigned_snapshot` (at release) |
| I | Token taken from storage or a backup | Secure store, device-only, no backup (in place) | `mobile/test/static-scan.test.ts` |
| I | Screen capture of signals | Cover (in place), FLAG_SECURE (MOB-2) | `test_signal_screens_set_secure_flag` |
| I | Debug logs in release | MOB-1 | release static scan |
| E | Paid content on a rooted or tampered device | MOB-4 (design now) | none until switched on |

### 6.6 Nightly pipeline
| STRIDE | Threat | Control | Test |
|---|---|---|---|
| S | Poisoned source data (a fake NSE response) | HTTPS sources only; schema and range checks (existing ingestion validators); the history guard refuses silent history rewrites | `tests/test_history_guard.py` (exists) |
| T | Snapshot altered between pipeline and API | Ed25519 signature made inside the pipeline; the private key is readable only by the pipeline user | `test_unsigned_snapshot_503` |
| T | Past signals rewritten | Hash-chained signal log (APP-6) | `test_chain_detects_edit_insert_delete_reorder` |
| R | No trace of which run produced a snapshot | The snapshot carries model version, source and generation time (in place) and the signature key ID | `test_snapshot_records_key_id` |
| I | Secrets in job logs | Log scrubbing (DATA-6); secrets only from env | scrubber test |
| D | Pipeline failure leaves no snapshot | The API serves the last valid one with `stale: true` (in place) | `test_stale_flag` (exists) |
| E | Pipeline credentials reach the API host | Separate OS users and keys; the API holds the public key only | deployment check (R27) |

### 6.7 Database (Postgres; Redis; Neo4j)
| STRIDE | Threat | Control | Test |
|---|---|---|---|
| S | Network login with default passwords | Bind to localhost or a private network, no default passwords (SUP-6); never public (R27) | `test_compose_binds_localhost_and_has_no_default_passwords` |
| T | SQL injection | Parameterised SQLAlchemy only (APP-1) | `test_no_raw_sql_string_formatting` |
| I | Disk, backup or dump read | Field encryption (DATA-2) so dumps hold ciphertext; disk and backup encryption (R27) | `test_db_column_holds_no_plaintext` |
| I | Master key stolen together with the DB | Master key outside the DB and git (env or secret file now, KMS or Vault later) | `test_master_key_never_in_db_or_repo` |
| D | Master key lost (laptop failure), so all personal data becomes unreadable | Encrypted offline backup off the laptop, recovery procedure, rotation drill (DATA-9) | `test_rotation_drill_restores_from_backup_and_reads_every_value` |
| R | Untracked data changes | Audit table for admin and account changes (AUTH-6) | audit tests |
| D | Expensive queries | Indexes per query, statement timeout (PERF-2) | `EXPLAIN` tests |
| E | App role can alter the schema or read other tables | Least-privilege DB roles: the API role is read-only on signals | `test_api_role_cannot_write` |

### 6.8 Payment webhooks (Razorpay; not built)
| ID / STRIDE | Threat | Control | Test |
|---|---|---|---|
| PAY-1 S | Forged webhook grants a paid tier | Verify `X-Razorpay-Signature` (HMAC-SHA256 of the raw body with the webhook secret, constant-time compare) before parsing | `test_webhook_bad_signature_401`, `test_webhook_signature_over_raw_body` |
| PAY-2 T | Replayed webhook | Idempotency on event ID (unique constraint); state machine allows only forward transitions | `test_same_event_twice_applies_once`, `test_out_of_order_event_ignored` |
| PAY-3 I | Card data on our systems | Hosted checkout only; we store order and payment IDs only (encrypted, DATA-2) | `test_no_card_field_in_any_model` |
| PAY-4 R | Disputed upgrade | Webhook events stored with signature-verified flag and time | `test_webhook_event_recorded` |
| PAY-5 D | Webhook flood | Rate limit, small body limit, fast 2xx after enqueue | `test_webhook_body_limit` |
| PAY-6 E | Client-side "payment succeeded" upgrades a tier | The tier changes only from a verified webhook or a server-side payment fetch, never from the client | `test_client_success_callback_changes_nothing` |

## 7. Order of work and review

R20-16 and R24-1 come first (owner, 2026-12-09). Then: R23-0 (this document, approved) → **R23-0a: SUP-1 and SUP-6 (G1, G2), one
small row** → R23-1 personal data → R23-2 auth → R23-3 hardening → R23-4 supply chain → R23-5 mobile → R23-6
performance. Each row: tests first, then code, mutation proofs, TESTER review, LEAD security review; reported separately. No row touches
`vanta/`, `data/` or the paper log.

## 8. Deferred to R27 (production readiness)

TLS 1.3 with auto-renewing certificates; Cloudflare WAF and DDoS protection; server hardening (SSH keys only, no root login, a firewall
allowing only 443 and a restricted 22, fail2ban, automatic security updates, containers as non-root, Postgres and Redis never public);
full-disk and backup encryption with a tested restore; intrusion and uptime alerts; an OWASP ZAP scan of staging; an incident-response
runbook and breach-notification plan (DPDP); `security.txt`; an external penetration test before public launch.

## 9. Decisions (owner, 2026-12-09)

1. **API token hashing:** SHA-256 for the 256-bit API tokens; Argon2id only if passwords ever exist (DATA-5).
2. **Passwordless:** passkeys (fingerprint or face) are the only sign-in, with email recovery as in AUTH-8. No password fallback (AUTH-1).
3. **Personal fields at launch:** email, payment reference and device label only (DATA-1).
4. **Mobile snapshot check:** rely on TLS now; the on-device signature check comes with MOB-4 at release (6.5).
5. **Retention:** deleted-account data purged within 30 days; logs kept 90 days; consent records and payment references kept for the
   statutory accounting period, as a config value whose years the owner confirms with an accountant before launch (DATA-7).
